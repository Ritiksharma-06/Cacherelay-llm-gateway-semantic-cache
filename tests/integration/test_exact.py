"""Exercise the real Lua scripts, including adversarial interleavings."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from time import perf_counter
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from prometheus_client import generate_latest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.schemas import ChatRequest, Message
from app.cache.exact import CacheUnavailable, CoordinationTimeout, ExactCache, GenerationChanged
from app.cache.identity import CacheKey, cache_key
from app.coordination.singleflight import SingleFlight
from app.core.config import Settings
from app.core.errors import GatewayError
from app.core.lifespan import Resources
from app.db.identity import Identity
from app.providers.base import Generation, ProviderUnavailable
from app.providers.fake import FakeProvider
from app.telemetry import Metrics
from benchmarks.server import ExactOnly

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]
REQUEST = ChatRequest(
    model="fake-chat", temperature=0, messages=[Message(role="user", content="private-marker")]
)


@dataclass
class Case:
    identity: Identity
    cache: ExactCache
    key: CacheKey
    provider: FakeProvider
    deadline: float

    async def run(self) -> tuple[Generation, str]:
        return await SingleFlight(self.cache, 1).run(
            self.identity,
            REQUEST,
            self.provider,
            self.deadline,
            lambda _deadline, _check: self.provider.complete(REQUEST),
        )

    def metrics(self) -> str:
        return generate_latest(self.cache.metrics.registry).decode()


@pytest_asyncio.fixture
async def case(migrated: Settings, resources: Resources) -> AsyncIterator[Case]:
    identity = Identity(uuid4(), uuid4(), "admin", frozenset({"fake-chat"}), 1, 1, 1, 1, 1, 1)
    cache = ExactCache(resources.redis, migrated, Metrics())
    fake = FakeProvider()
    deadline = perf_counter() + 5
    epochs = await cache.snapshot(identity.tenant_id, REQUEST.model, deadline)
    key = cache_key(identity, REQUEST, fake, 1, epochs)
    try:
        yield Case(identity, cache, key, fake, deadline)
    finally:
        await resources.redis.delete(*key.epochs, key.entry, key.lease)


async def test_benchmark_control_generates_independently_but_fences_writes(case: Case) -> None:
    flight = ExactOnly(case.cache, 1)
    barrier = asyncio.Barrier(3)
    resume = asyncio.Event()

    async def call() -> tuple[Generation, str]:
        async def generate(deadline: float, check: object) -> Generation:
            await barrier.wait()
            await resume.wait()
            return await case.provider.complete(REQUEST)

        return await flight.run(case.identity, REQUEST, case.provider, case.deadline, generate)

    async with asyncio.timeout(4), asyncio.TaskGroup() as group:
        tasks = [group.create_task(call()) for _ in range(2)]
        await barrier.wait()
        await case.cache.invalidate(case.identity.tenant_id, None, case.deadline)
        resume.set()
    assert all(t.result()[1] == "MISS" for t in tasks)
    assert case.provider.calls == 2
    assert not await case.cache.redis.exists(case.key.lease, case.key.entry)
    assert (await case.run())[1] == "MISS"


async def test_expiration_no_sliding_refresh(case: Case) -> None:
    redis = case.cache.redis
    key = case.key
    first, status = await case.run()
    assert status == "MISS"
    ttl = await redis.pttl(key.entry)
    assert 0 < ttl <= 1000
    raw = await redis.get(key.entry)
    assert isinstance(raw, bytes)
    assert b"private-marker" not in raw
    value = json.loads(raw)
    assert 900 <= value["expires"] - value["created"] <= 1000
    assert await case.run() == (first, "EXACT_HIT")
    assert await redis.pttl(key.entry) <= ttl
    await asyncio.sleep(ttl / 1000 + 0.05)
    assert not await redis.exists(key.entry)
    assert (await case.run())[1] == "MISS"
    assert case.provider.calls == 2


@pytest.mark.parametrize(
    ("original", "malformed"),
    [
        (b'"finish_reason":"stop"', b'"finish_reason":"length","finish_reason":"stop"'),
        (b'"content":', b'"content":"first","content":'),
        (b'"index":0', b'"index":false'),
        (b'"index":0', b'"index":0.0'),
        (b'"version":1', b'"version":2,"version":1'),
    ],
)
async def test_ambiguous_entry_is_replaced(case: Case, original: bytes, malformed: bytes) -> None:
    first, _ = await case.run()
    raw = await case.cache.redis.get(case.key.entry)
    assert isinstance(raw, bytes) and original in raw
    await case.cache.redis.set(case.key.entry, raw.replace(original, malformed, 1), px=900)
    assert await case.run() == (first, "MISS")
    assert 'cacherelay_cache_events_total{event="invalid"}' in case.metrics()
    assert await case.run() == (first, "EXACT_HIT")
    assert case.provider.calls == 2


@pytest.mark.parametrize(
    "damage",
    [
        "json",
        "size",
        "persistent",
        "type",
        "expired",
        "version",
        "fingerprint",
        "generations",
        "provider",
        "model",
        "content",
        "usage",
        "unknown",
        "actual_model",
        "finish_reason",
    ],
)
async def test_reject_and_replace_corruption(case: Case, damage: str) -> None:
    key, redis = case.key, case.cache.redis
    first, _ = await case.run()
    raw = await redis.get(key.entry)
    assert isinstance(raw, bytes)
    data = json.loads(raw)
    record = data["record"]
    output = record["result"]
    if damage == "persistent":
        await redis.persist(key.entry)
    elif damage == "type":
        await redis.delete(key.entry)
        await redis.hset(key.entry, "invalid", "string")
    elif damage == "json":
        await redis.set(key.entry, b"{", px=900)
    elif damage == "size":
        await redis.set(key.entry, b"x" * (case.cache.limit + 1), px=900)
    else:
        match damage:
            case "expired":
                data["expires"] = data["created"]
            case "version":
                record["version"] += 1
            case "generations":
                record["generations"].reverse()
            case "content":
                output["choices"][0]["message"]["content"] = " "
            case "usage":
                output["usage"]["total_tokens"] += 1
            case "unknown":
                output["choices"][0]["message"]["tools"] = []
            case "actual_model":
                output["model"] = "other"
            case "finish_reason":
                output["choices"][0]["finish_reason"] = "length"
            case _:
                record[damage] = "other"
        await redis.set(key.entry, json.dumps(data), px=900)
    assert await case.run() == (first, "MISS")
    assert "invalid" in case.metrics()
    assert await case.run() == (first, "EXACT_HIT")
    assert case.provider.calls == 2


@pytest.mark.parametrize("reason", ["length", "content_filter", "empty", "oversize", "wrong_model"])
async def test_never_publish_incomplete(
    case: Case,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
) -> None:
    result = await case.provider.complete(REQUEST)
    choice = result.choices[0]
    if reason == "empty":
        choice.message.content = ""
    elif reason == "oversize":
        choice.message.content = "€" * 65536
    elif reason == "wrong_model":
        result.model = "fallback"
    elif reason == "length":
        choice.finish_reason = "length"
    else:
        choice.finish_reason = "content_filter"
    complete = AsyncMock(return_value=result)
    monkeypatch.setattr(case.provider, "complete", complete)
    for _ in range(2):
        assert await case.run() == (result, "MISS")
        assert not await case.cache.redis.exists(case.key.entry, case.key.lease)
    assert complete.await_count == 2


async def test_failed_leader_releases(case: Case) -> None:
    case.provider.failure = "unavailable"
    with pytest.raises(ProviderUnavailable):
        await case.run()
    assert not await case.cache.redis.exists(case.key.entry, case.key.lease)
    case.provider.failure = "none"
    assert (await case.run())[1] == "MISS"


async def test_ownership_lost_before_double_check(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    acquire = case.cache.acquire
    original_release = case.cache.release
    successor = await FakeProvider().complete(REQUEST)
    successor.choices[0].message.content = "from successor"

    async def replace_owner(key: CacheKey, token: str, deadline: float) -> bool:
        assert await acquire(key, token, deadline)
        await case.cache.redis.set(key.lease, "successor", px=3000)
        return True

    async def publish_after_release(key: CacheKey, token: str, deadline: float) -> None:
        await original_release(key, token, deadline)
        assert await case.cache.redis.get(key.lease) == b"successor"
        await case.cache.publish(key, "successor", successor, deadline)

    monkeypatch.setattr(case.cache, "acquire", replace_owner)
    monkeypatch.setattr(case.cache, "release", publish_after_release)
    assert await case.run() == (successor, "COALESCED")
    assert case.provider.calls == 0
    assert "lost_before_generation" in case.metrics()
    assert await case.cache.redis.get(case.key.lease) == b"successor"


async def test_leader_rechecks_after_acquisition(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    acquire = case.cache.acquire
    other = FakeProvider()

    async def racing(key: CacheKey, token: str, deadline: float) -> bool:
        assert await acquire(key, "earlier", deadline)
        await case.cache.publish(key, "earlier", await other.complete(REQUEST), deadline)
        await case.cache.release(key, "earlier", deadline)
        return await acquire(key, token, deadline)

    monkeypatch.setattr(case.cache, "acquire", racing)
    assert (await case.run())[1] == "COALESCED"
    assert case.provider.calls == 0
    assert "double_check_hit" in case.metrics()
    assert not await case.cache.redis.exists(case.key.lease)


@pytest.mark.parametrize("change", ["tenant", "model", "lost", "cancel"])
async def test_leader_race(
    case: Case,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    started, resume = asyncio.Event(), asyncio.Event()
    generate = case.provider.complete
    cache, key, deadline = case.cache, case.key, case.deadline

    async def delayed(body: ChatRequest) -> Generation:
        started.set()
        await resume.wait()
        return await generate(body)

    monkeypatch.setattr(case.provider, "complete", delayed)
    async with asyncio.timeout(4):
        task = asyncio.create_task(case.run())
        await started.wait()
        assert 0 < await cache.redis.pttl(key.lease) <= cache.lease_ms
        if change in ("tenant", "model"):
            alias = REQUEST.model if change == "model" else None
            await cache.invalidate(case.identity.tenant_id, alias, deadline)
            with pytest.raises(GenerationChanged):
                await cache.lookup(key, deadline)
            # The new generation can progress independently of the old lease.
            new = await generate(REQUEST)
            new.choices[0].message.content = "fresh"
            monkeypatch.setattr(case.provider, "complete", AsyncMock(return_value=new))
            assert await case.run() == (new, "MISS")
            resume.set()
            assert (await task)[0] != new
            assert await case.run() == (new, "EXACT_HIT")
            assert "stale" in case.metrics()
            assert not await cache.redis.exists(key.lease)
        else:
            # Simulate expiry and a successor owning the same key.
            await cache.redis.set(key.lease, "successor", px=3000)
            if change == "lost":
                resume.set()
                assert (await task)[1] == "MISS"
                assert "lost" in case.metrics()
            else:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            assert await cache.redis.get(key.lease) == b"successor"
        assert not await cache.redis.exists(key.entry)


@pytest.fixture
def following(case: Case, monkeypatch: pytest.MonkeyPatch) -> asyncio.Event:
    observed = asyncio.Event()
    lookup = case.cache.lookup

    async def observe(
        key: CacheKey, deadline: float, *, owner: str | None = None
    ) -> tuple[Generation | None, int]:
        result, lease_ms = await lookup(key, deadline, owner=owner)
        if lease_ms > 0:
            observed.set()
        return result, lease_ms

    monkeypatch.setattr(case.cache, "lookup", observe)
    return observed


async def test_cancelled_owner_follower_takes_over(
    case: Case, following: asyncio.Event, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()
    generate = case.provider.complete

    async def hang(body: ChatRequest) -> Generation:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    monkeypatch.setattr(case.provider, "complete", hang)
    async with asyncio.timeout(3):
        leader = asyncio.create_task(case.run())
        await started.wait()
        following.clear()
        monkeypatch.setattr(case.provider, "complete", generate)
        follower = asyncio.create_task(case.run())
        await following.wait()
        leader.cancel()
        with pytest.raises(asyncio.CancelledError):
            await leader
        assert (await follower)[1] == "MISS"
        assert case.provider.calls == 1
        assert "takeover" in case.metrics()
        assert (await case.run())[1] == "EXACT_HIT"


async def test_orphan_expiry_and_takeover(case: Case) -> None:
    await case.cache.redis.set(case.key.lease, "dead", px=180)
    async with asyncio.timeout(3):
        outcomes = await asyncio.gather(*(case.run() for _ in range(6)))
    assert case.provider.calls == 1
    assert sum(status == "MISS" for _, status in outcomes) == 1
    assert "takeover" in case.metrics()


async def test_deadline_and_follower_cancellation(case: Case, following: asyncio.Event) -> None:
    await case.cache.redis.set(case.key.lease, "active", px=3000)
    async with asyncio.timeout(2):
        follower = asyncio.create_task(case.run())
        await following.wait()
        follower.cancel()
        with pytest.raises(asyncio.CancelledError):
            await follower
        case.deadline = perf_counter() + 0.15
        with pytest.raises(TimeoutError):
            await case.run()
        assert case.provider.calls == 0
        assert await case.cache.redis.get(case.key.lease) == b"active"


async def test_takeover_attempts_bounded(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    busy = AsyncMock(return_value=False)
    monkeypatch.setattr(case.cache, "acquire", busy)
    with pytest.raises(GatewayError) as failed:
        await case.run()
    assert failed.value.status == 503
    assert busy.await_count == 3 and case.provider.calls == 0


@pytest.mark.parametrize("operation", ["snapshot", "lookup", "acquire", "publish", "release"])
async def test_cache_only_failure(
    case: Case,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    from app.cache.exact import PUBLISH, READ, RELEASE, SNAPSHOT

    commands = {
        "snapshot": SNAPSHOT,
        "lookup": READ,
        "acquire": case.key.lease,
        "publish": PUBLISH,
        "release": RELEASE,
    }
    dispatch: Callable[..., Awaitable[object]] = case.cache.redis.execute_command

    async def fail(*args: object) -> object:
        if args[1] == commands[operation]:
            raise RedisConnectionError("sensitive")
        return await dispatch(*args)

    with monkeypatch.context() as fault:
        fault.setattr(case.cache.redis, "execute_command", fail)
        _, status = await case.run()
    assert status == ("MISS" if operation in {"publish", "release"} else "BYPASS")
    assert case.provider.calls == 1
    assert f'cacherelay_cache_errors_total{{operation="{operation}"}} 1.0' in case.metrics()
    assert "sensitive" not in case.metrics()
    if operation == "release":
        assert await case.cache.redis.pttl(case.key.lease) > 0
        assert (await case.run())[1] == "EXACT_HIT"
    else:
        assert not await case.cache.redis.exists(case.key.entry, case.key.lease)


async def test_cache_timeout(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    async def stall(*args: object) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(case.cache.redis, "execute_command", stall)
    async with asyncio.timeout(2):
        with pytest.raises(GatewayError) as exc:
            await case.run()
    assert exc.value.code == "coordination_busy"
    assert case.provider.calls == 0


async def test_invalidation_between_snapshot_and_read(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await case.run())[1] == "MISS"
    snapshot = case.cache.snapshot
    snapshots = 0

    async def rotate(tenant: UUID, alias: str, deadline: float) -> tuple[str, str]:
        nonlocal snapshots
        epochs = await snapshot(tenant, alias, deadline)
        snapshots += 1
        if snapshots == 1:
            await case.cache.invalidate(tenant, alias, deadline)
        return epochs

    monkeypatch.setattr(case.cache, "snapshot", rotate)
    assert (await case.run())[1] == "MISS"
    assert snapshots == 2
    assert case.provider.calls == 2
    assert (await case.run())[1] == "EXACT_HIT"


async def test_generation_loss_and_corruption(case: Case) -> None:
    assert (await case.run())[1] == "MISS"
    await case.cache.redis.delete(case.key.epochs[0])
    assert (await case.run())[1] == "MISS"
    assert await case.cache.redis.get(case.key.epochs[0]) != case.key.generations[0][40:].encode()
    await case.cache.redis.set(case.key.epochs[1], "z" * 32)
    assert (await case.run())[1] == "BYPASS"
    assert case.provider.calls == 3


async def test_cancellation_before_publication(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    generate = case.provider.complete

    async def cancel(body: ChatRequest) -> Generation:
        result = await generate(body)
        task = asyncio.current_task()
        assert task is not None
        task.cancel()
        return result

    monkeypatch.setattr(case.provider, "complete", cancel)
    with pytest.raises(asyncio.CancelledError):
        await asyncio.create_task(case.run())
    assert not await case.cache.redis.exists(case.key.entry, case.key.lease)


async def test_write_timeout_preserves_result(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.cache.exact import PUBLISH

    dispatch: Callable[..., Awaitable[object]] = case.cache.redis.execute_command

    async def stall(*args: object) -> object:
        if args[1] == PUBLISH:
            await asyncio.Event().wait()
        return await dispatch(*args)

    with monkeypatch.context() as fault:
        fault.setattr(case.cache.redis, "execute_command", stall)
        async with asyncio.timeout(2):
            _, status = await case.run()
    assert status == "MISS"
    assert case.provider.calls == 1
    assert not await case.cache.redis.exists(case.key.entry, case.key.lease)


@pytest.mark.parametrize("operation", ["lookup", "acquire", "publish", "release"])
async def test_ready_reply_past_command_deadline(
    case: Case, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    from types import SimpleNamespace

    from app.core import deadline

    cache, key = case.cache, case.key
    redis = cache.redis
    dispatch: Callable[..., Awaitable[object]] = redis.execute_command
    result = await case.provider.complete(REQUEST)
    if operation != "acquire":
        assert await cache.acquire(key, "owner", case.deadline)
    if operation in ("lookup", "release"):
        assert await cache.publish(key, "owner", result, case.deadline)

    offset = 0.0

    async def late(*args: object) -> object:
        nonlocal offset
        reply = await dispatch(*args)
        # The driver has a ready reply. Advance the budget clock without
        # yielding to asyncio's cancellation callback.
        offset = cache.timeout + 0.01
        return reply

    async with asyncio.timeout(2):
        with monkeypatch.context() as patch:
            patch.setattr(
                deadline, "time", SimpleNamespace(perf_counter=lambda: perf_counter() + offset)
            )
            patch.setattr(redis, "execute_command", late)
            if operation in ("lookup", "acquire"):
                with pytest.raises(CoordinationTimeout) as failure:
                    if operation == "lookup":
                        await cache.lookup(key, case.deadline)
                    else:
                        await cache.acquire(key, "owner", case.deadline)
                assert failure.value.operation == operation
            else:
                with pytest.raises(CacheUnavailable):
                    if operation == "publish":
                        await cache.publish(key, "owner", result, case.deadline)
                    else:
                        await cache.release(key, "owner", case.deadline)
        assert offset > cache.timeout
        assert await redis.get(key.lease) == (None if operation == "release" else b"owner")
        assert await redis.exists(key.entry) == int(operation != "acquire")
        await cache.release(key, "owner", case.deadline)
        assert (await case.run())[1] == ("MISS" if operation == "acquire" else "EXACT_HIT")
        assert await cache.lookup(key, case.deadline) == (result, -2)
        assert case.provider.calls == (2 if operation == "acquire" else 1)


@pytest.mark.parametrize("publish_applied", [True, False])
@pytest.mark.parametrize("release_applied", [True, False])
async def test_both_write_replies_unavailable(
    case: Case, monkeypatch: pytest.MonkeyPatch, publish_applied: bool, release_applied: bool
) -> None:
    from app.cache.exact import PUBLISH, RELEASE

    redis, key = case.cache.redis, case.key
    dispatch: Callable[..., Awaitable[object]] = redis.execute_command
    writes: list[str] = []

    async def lose(*args: object) -> object:
        if args[:2] == ("EVAL", PUBLISH):
            writes.append("publish")
            if publish_applied:
                assert await dispatch(*args) == b"stored"
        elif args[:2] == ("EVAL", RELEASE):
            writes.append("release")
            if release_applied:
                assert await dispatch(*args) == 1
        else:
            return await dispatch(*args)
        raise TimeoutError

    async with asyncio.timeout(3):
        with monkeypatch.context() as patch:
            patch.setattr(redis, "execute_command", lose)
            answer, status = await case.run()
        assert status == "MISS" and case.provider.calls == 1
        assert writes == ["publish", "release"]
        hit, ttl = await case.cache.lookup(key, case.deadline)
        assert hit == (answer if publish_applied else None)
        assert await redis.exists(key.entry) == int(publish_applied)
        assert ttl == -2 if release_applied else 0 < ttl <= case.cache.lease_ms
        if not release_applied:
            owner = await redis.get(key.lease)
            assert owner
            if publish_applied:
                assert await case.run() == (answer, "EXACT_HIT")
            else:
                case.deadline = perf_counter() + 0.25
                with pytest.raises(TimeoutError):
                    await case.run()
                case.deadline = perf_counter() + 2
            assert case.provider.calls == 1
            assert await redis.get(key.lease) == owner
            # Accelerate only the test lease's expiry after observing it intact.
            assert await redis.pexpire(key.lease, 25)
            await asyncio.sleep(0.05)
            assert not await redis.exists(key.lease)
        assert await case.run() == (answer, "EXACT_HIT" if publish_applied else "MISS")
        assert await case.run() == (answer, "EXACT_HIT")
        assert await case.cache.lookup(key, case.deadline) == (answer, -2)
        assert case.provider.calls == (1 if publish_applied else 2)


@pytest.mark.parametrize("fault", ["cancel", "timeout", "successor"])
async def test_lost_acquisition_reply(
    case: Case, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    applied = asyncio.Event()
    redis, key = case.cache.redis, case.key
    dispatch: Callable[..., Awaitable[object]] = redis.execute_command

    async def delay_reply(*args: object, **kwargs: object) -> object:
        response = await dispatch(*args, **kwargs)
        if args[:2] == ("SET", key.lease) and "NX" in args:
            assert response is True
            applied.set()
            await asyncio.Event().wait()
        return response

    async with asyncio.timeout(3):
        with monkeypatch.context() as patch:
            patch.setattr(redis, "execute_command", delay_reply)
            pending = asyncio.create_task(case.run())
            await applied.wait()
            if fault == "timeout":
                assert (await pending)[1] == "BYPASS"
                assert case.provider.calls == 1
                assert 'operation="acquire"} 2.0' in case.metrics()
                assert 'event="acquire_recheck"} 1.0' in case.metrics()
            else:
                if fault == "successor":
                    await redis.set(key.lease, "new-owner", px=2000)
                pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
                assert case.provider.calls == 0

        if fault == "successor":
            assert await redis.get(key.lease) == b"new-owner"
        else:
            assert not await redis.exists(key.lease, key.entry)
            assert (await case.run())[1] == "MISS"


async def test_lost_nx_rejection_rechecks_competing_owner(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    redis, key = case.cache.redis, case.key
    acquire = case.cache.acquire
    answer = await FakeProvider().complete(REQUEST)
    attempts = 0

    async def lose_reply(candidate: CacheKey, token: str, deadline: float) -> bool:
        nonlocal attempts
        attempts += 1
        # Model separate actors. Each real command keeps its own timeout.
        # Running the competitor inside execute_command would force all three
        # operations to share the loser's single SET deadline.
        assert candidate == key
        assert await redis.set(key.lease, "other", nx=True, px=3000)
        assert not await acquire(candidate, token, deadline)
        assert await case.cache.publish(key, "other", answer, case.deadline)
        raise CoordinationTimeout("acquire")

    with monkeypatch.context() as fault:
        fault.setattr(case.cache, "acquire", lose_reply)
        assert await case.run() == (answer, "COALESCED")
    assert attempts == 1 and case.provider.calls == 0
    assert await redis.get(key.lease) == b"other"


async def test_leader_reserves_release_before_deadline(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hang(body: ChatRequest) -> Generation:
        await asyncio.Event().wait()
        raise AssertionError

    with monkeypatch.context() as patch:
        patch.setattr(case.provider, "complete", hang)
        case.deadline = perf_counter() + 0.5
        async with asyncio.timeout(0.5):
            with pytest.raises(TimeoutError):
                await case.run()
    assert not await case.cache.redis.exists(case.key.lease, case.key.entry)
    case.deadline = perf_counter() + 2
    assert (await case.run())[1] == "MISS"


@pytest.mark.parametrize("operation", ["snapshot", "lookup"])
async def test_concurrent_read_timeouts_rejoin_singleflight(
    case: Case,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    from app.cache.exact import READ, SNAPSHOT

    flight = SingleFlight(case.cache, 1)
    count = 12
    barrier = asyncio.Barrier(count)
    dispatch: Callable[..., Awaitable[object]] = case.cache.redis.execute_command
    script = SNAPSHOT if operation == "snapshot" else READ
    failed: set[asyncio.Task[object]] = set()

    async def timeout_once(*args: object) -> object:
        task = asyncio.current_task()
        assert task is not None
        if args[1] == script and task not in failed:
            failed.add(task)
            raise TimeoutError
        return await dispatch(*args)

    async def send() -> tuple[Generation, str]:
        # Synchronize callers outside the read permits. Each caller loses
        # exactly its own first reply, regardless of Redis scheduling.
        await barrier.wait()
        return await flight.run(
            case.identity,
            REQUEST,
            case.provider,
            case.deadline,
            lambda _deadline, _check: case.provider.complete(REQUEST),
        )

    case.provider.latency_ms = 80
    with monkeypatch.context() as fault:
        fault.setattr(case.cache.redis, "execute_command", timeout_once)
        async with asyncio.timeout(3):
            results = await asyncio.gather(*(send() for _ in range(count)))
    assert len(failed) == count
    assert case.provider.calls == 1
    assert sum(status == "MISS" for _, status in results) == 1
    assert all(status in {"MISS", "COALESCED", "EXACT_HIT"} for _, status in results)
    assert 'event="read_retry"} 12.0' in case.metrics()
    assert not flight._pollers and not flight._bypassing


async def test_follower_retry_preserves_initial_miss(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, key = case.cache, case.key
    assert await cache.acquire(key, "other", case.deadline)
    answer = await FakeProvider().complete(REQUEST)
    lookup = cache.lookup
    reads = 0

    async def race(key: CacheKey, deadline: float) -> tuple[Generation | None, int]:
        nonlocal reads
        reads += 1
        if reads == 2:
            await cache.publish(key, "other", answer, deadline)
            await cache.release(key, "other", deadline)
            raise CoordinationTimeout("lookup")
        return await lookup(key, deadline)

    monkeypatch.setattr(cache, "lookup", race)
    assert await case.run() == (answer, "COALESCED")
    assert reads == 3 and case.provider.calls == 0
    assert 'event="lookup_miss"} 1.0' in case.metrics()
    assert 'event="lookup_hit"' not in case.metrics()


@pytest.mark.parametrize("last_read", ["published", "invalidated", "unavailable"])
async def test_follower_recovers_after_two_lost_replies(
    case: Case, monkeypatch: pytest.MonkeyPatch, last_read: str
) -> None:
    cache, key = case.cache, case.key
    assert await cache.acquire(key, "other", case.deadline)
    answer = await FakeProvider().complete(REQUEST)
    lookup = cache.lookup
    reads = 0

    async def race(key: CacheKey, deadline: float) -> tuple[Generation | None, int]:
        nonlocal reads
        reads += 1
        if reads == 2:
            assert await cache.publish(key, "other", answer, deadline)
            await cache.release(key, "other", deadline)
        if reads in (2, 3):
            assert (await lookup(key, deadline))[0] == answer
            raise CoordinationTimeout("lookup")
        if reads == 4:
            if last_read == "invalidated":
                await cache.invalidate(case.identity.tenant_id, REQUEST.model, deadline)
            elif last_read == "unavailable":
                raise CoordinationTimeout("lookup")
        return await lookup(key, deadline)

    monkeypatch.setattr(cache, "lookup", race)
    if last_read == "published":
        assert await case.run() == (answer, "COALESCED")
    else:
        with pytest.raises(GatewayError) as exc:
            await case.run()
        assert exc.value.code == "coordination_busy"
    assert case.provider.calls == 0
    # A real command failure can consume a restart before the injected losses.
    assert reads == 4, [
        line
        for line in case.metrics().splitlines()
        if line.startswith(("cacherelay_cache_errors_total", "cacherelay_singleflight_total"))
    ]
    assert 'event="read_retry"} 1.0' in case.metrics()


@pytest.mark.parametrize("published", [False, True])
async def test_lost_follower_lookup_then_lost_restart_snapshot(
    case: Case, monkeypatch: pytest.MonkeyPatch, published: bool
) -> None:
    cache, key = case.cache, case.key
    assert await cache.acquire(key, "other", case.deadline)
    answer = await FakeProvider().complete(REQUEST)
    snapshot, lookup = cache.snapshot, cache.lookup
    stages: list[str] = []

    async def read(candidate: CacheKey, deadline: float) -> tuple[Generation | None, int]:
        stages.append("lookup")
        result = await lookup(candidate, deadline)
        if stages.count("lookup") == 2:
            assert result[0] is None and result[1] > 0
            raise CoordinationTimeout("lookup")
        return result

    async def epochs(tenant: UUID, alias: str, deadline: float) -> tuple[str, str]:
        stages.append("snapshot")
        result = await snapshot(tenant, alias, deadline)
        if stages.count("snapshot") == 2:
            if published:
                assert await cache.publish(key, "other", answer, deadline)
            raise CoordinationTimeout("snapshot")
        return result

    monkeypatch.setattr(cache, "lookup", read)
    monkeypatch.setattr(cache, "snapshot", epochs)
    async with asyncio.timeout(2):
        if published:
            assert await case.run() == (answer, "COALESCED")
        else:
            with pytest.raises(GatewayError) as failed:
                await case.run()
            assert (failed.value.status, failed.value.code) == (503, "coordination_busy")
    assert stages == ["snapshot", "lookup", "lookup", "snapshot", "snapshot", "lookup"]
    assert case.provider.calls == 0
    assert await cache.redis.get(key.lease) == b"other"
    assert await cache.redis.pttl(key.lease) > 0
    assert await cache.redis.exists(key.entry) == int(published)


@pytest.mark.parametrize("state", ["published", "active", "invalidated", "offline"])
async def test_lost_initial_lookups_check_before_bypass(
    case: Case, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    cache, key = case.cache, case.key
    assert await cache.acquire(key, "other", case.deadline)
    answer = await FakeProvider().complete(REQUEST)
    lookup = cache.lookup
    reads = 0

    async def lost_reply(key: CacheKey, deadline: float) -> tuple[Generation | None, int]:
        nonlocal reads
        reads += 1
        if reads <= 2:
            assert (await lookup(key, deadline))[0] is None
            if reads == 2 and state in {"published", "invalidated"}:
                assert await cache.publish(key, "other", answer, deadline)
                await cache.release(key, "other", deadline)
                if state == "invalidated":
                    await cache.invalidate(case.identity.tenant_id, None, deadline)
            raise CoordinationTimeout("lookup")
        if state == "offline":
            raise CoordinationTimeout("lookup")
        return await lookup(key, deadline)

    monkeypatch.setattr(cache, "lookup", lost_reply)
    if state == "active":
        with pytest.raises(GatewayError) as exc:
            await case.run()
        assert exc.value.code == "coordination_busy"
        assert await cache.redis.get(key.lease) == b"other"
        assert case.provider.calls == 0
    elif state == "published":
        assert await case.run() == (answer, "EXACT_HIT")
        assert 'event="lookup_hit"} 1.0' in case.metrics()
        assert case.provider.calls == 0
    else:
        with pytest.raises(GatewayError) as exc:
            await case.run()
        assert exc.value.code == "coordination_busy"
        assert case.provider.calls == 0
    assert reads == 3


async def test_recovery_does_not_bypass_confirmed_owner(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, key = case.cache, case.key
    assert await cache.acquire(key, "other", case.deadline)
    lookup = cache.lookup
    reads = 0

    async def race(key: CacheKey, deadline: float) -> tuple[Generation | None, int]:
        nonlocal reads
        reads += 1
        if reads in (2, 3):
            raise CoordinationTimeout("lookup")
        return await lookup(key, deadline)

    monkeypatch.setattr(cache, "lookup", race)
    with pytest.raises(GatewayError) as exc:
        await case.run()
    assert exc.value.code == "coordination_busy"
    assert reads == 4 and case.provider.calls == 0
    assert await cache.redis.get(key.lease) == b"other"


async def test_persistent_outage_bounds_bypass_and_cleans_up(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    flight = SingleFlight(case.cache, 1)
    started = asyncio.Event()
    attempts = 0

    async def hang() -> Generation:
        nonlocal attempts
        attempts += 1
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    async def send() -> tuple[Generation, str]:
        return await flight.run(
            case.identity, REQUEST, case.provider, case.deadline, lambda _deadline, _check: hang()
        )

    down = AsyncMock(side_effect=RedisConnectionError)
    async with asyncio.timeout(3):
        with monkeypatch.context() as fault:
            fault.setattr(case.cache.redis, "execute_command", down)
            first = asyncio.create_task(send())
            await started.wait()
            others = await asyncio.gather(*(send() for _ in range(8)), return_exceptions=True)
            assert all(isinstance(err, GatewayError) and err.status == 503 for err in others)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
    assert attempts == 1 and down.await_count == 9
    assert not flight._bypassing
    assert (
        await flight.run(
            case.identity,
            REQUEST,
            case.provider,
            case.deadline,
            lambda _deadline, _check: case.provider.complete(REQUEST),
        )
    )[1] == "MISS"


async def test_local_waiters_wake_on_cancel_and_recheck_epoch(
    case: Case,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flight = SingleFlight(case.cache, 1)
    started = asyncio.Event()
    waiting = asyncio.Event()

    async def hang() -> Generation:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    async with asyncio.timeout(3):
        leader = asyncio.create_task(
            flight.run(
                case.identity,
                REQUEST,
                case.provider,
                case.deadline,
                lambda _deadline, _check: hang(),
            )
        )
        await started.wait()
        signal = flight._pollers[case.key.fingerprint]
        wait = signal.wait

        async def observe() -> bool:
            waiting.set()
            return await wait()

        monkeypatch.setattr(signal, "wait", observe)
        follower = asyncio.create_task(
            flight.run(
                case.identity,
                REQUEST,
                case.provider,
                case.deadline,
                lambda _deadline, _check: case.provider.complete(REQUEST),
            )
        )
        await waiting.wait()
        await case.cache.invalidate(case.identity.tenant_id, REQUEST.model, case.deadline)
        leader.cancel()
        with pytest.raises(asyncio.CancelledError):
            await leader
        assert (await follower)[1] == "MISS"
    assert not flight._pollers
    assert not await case.cache.redis.exists(case.key.entry, case.key.lease)
    assert (await case.run())[1] == "EXACT_HIT"


async def test_read_queue_bounds_fanout_and_returns_cancelled_permits(
    case: Case, migrated: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = ExactCache(
        case.cache.redis,
        migrated.model_copy(update={"redis_max_connections": 2}),
        case.cache.metrics,
    )
    entered = asyncio.Event()
    dispatch: Callable[..., Awaitable[object]] = cache.redis.execute_command
    active = peak = 0

    async def blocked(*args: object) -> object:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            if not entered.is_set():
                entered.set()
                await asyncio.Event().wait()
            return await dispatch(*args)
        finally:
            active -= 1

    async with asyncio.timeout(3):
        with monkeypatch.context() as fault:
            fault.setattr(cache.redis, "execute_command", blocked)
            first = asyncio.create_task(cache.lookup(case.key, case.deadline))
            await entered.wait()
            queued = [asyncio.create_task(cache.lookup(case.key, case.deadline)) for _ in range(8)]
            await asyncio.sleep(0)
            queued[0].cancel()
            first.cancel()
            for task in (first, queued[0]):
                with pytest.raises(asyncio.CancelledError):
                    await task
            assert await asyncio.gather(*queued[1:]) == [(None, -2)] * 7
            assert peak == 1 and active == 0
            assert await cache.lookup(case.key, case.deadline) == (None, -2)


@pytest.mark.parametrize("state", ["active", "published", "offline", "disconnect"])
async def test_two_lost_snapshot_replies(
    case: Case, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    cache, key = case.cache, case.key
    assert await cache.acquire(key, "other", case.deadline)
    original = cache.snapshot
    answer = await FakeProvider().complete(REQUEST)
    count = 0

    async def lose(tenant: UUID, alias: str, deadline: float) -> tuple[str, str]:
        nonlocal count
        count += 1
        result = await original(tenant, alias, deadline)
        if count == 2 and state == "published":
            assert await cache.publish(key, "other", answer, deadline)
            await cache.release(key, "other", deadline)
        if count == 2 and state == "disconnect":
            raise CacheUnavailable
        if count < 3 or state == "offline":
            raise CoordinationTimeout("snapshot")
        return result

    monkeypatch.setattr(cache, "snapshot", lose)
    if state == "published":
        assert await case.run() == (answer, "EXACT_HIT")
    else:
        with pytest.raises(GatewayError) as exc:
            await case.run()
        assert exc.value.code == "coordination_busy"
        assert await cache.redis.get(key.lease) == b"other"
    assert count == (2 if state == "disconnect" else 3)
    assert case.provider.calls == 0


async def test_snapshot_fences_previous_process_owner(case: Case) -> None:
    cache, key = case.cache, case.key
    run_id = (await cache.redis.info("server"))["run_id"]
    assert key.generations[0][:40] == run_id
    # Keep the same restored epoch keys and a matching lease. Only the
    # process component changes between acquisition and publication.
    tenant, model = key.generations
    stale = cache_key(case.identity, REQUEST, case.provider, 1, ("0" * 40 + tenant[40:], model))
    assert stale.fingerprint != key.fingerprint and stale.epochs == key.epochs
    assert await cache.acquire(stale, "previous", case.deadline)
    try:
        with pytest.raises(GenerationChanged):
            await cache.lookup(stale, case.deadline, owner="previous")
        answer = await case.provider.complete(REQUEST)
        assert not await cache.publish(stale, "previous", answer, case.deadline)
        assert not await cache.redis.exists(stale.entry)
    finally:
        await cache.release(stale, "previous", case.deadline)
