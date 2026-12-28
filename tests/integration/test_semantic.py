"""Real Search with deterministic vectors. Exercise stale index interleavings."""

import asyncio
import json
import os
import statistics
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from pathlib import Path
from time import perf_counter
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
import pytest_asyncio

from app.api.schemas import ChatRequest, Message
from app.cache.exact import ExactCache
from app.cache.faq import WORKLOAD
from app.cache.identity import CacheKey, cache_key
from app.cache.semantic import Context, Evidence, SemanticCache
from app.coordination.singleflight import SingleFlight
from app.core.config import Settings
from app.core.lifespan import Resources, open_gateway
from app.db.identity import Identity
from app.embeddings import DIM, VECTOR, VERSION, LocalEmbedding
from app.providers.base import FallbackGeneration, Generation, ProviderUnavailable
from app.providers.fake import FakeProvider
from app.telemetry import Metrics
from benchmarks.dataset import DATA
from benchmarks.evaluate import read_pairs

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]
A = "How do I export a report?"
B = "What are the steps to export a report?"
V = VECTOR.pack(1, *([0.0] * (DIM - 1)))


class Constant:
    version = VERSION
    calls = 0

    async def embed(self, text: str) -> bytes:
        self.calls += 1
        return V


@dataclass
class Demo:
    semantic: SemanticCache
    flight: SingleFlight
    identity: Identity
    fake: FakeProvider
    model: Constant
    epochs: tuple[str, str]
    deadline: float

    def body(self, text: str) -> ChatRequest:
        return ChatRequest(
            model="fake-chat", temperature=0, messages=[Message(role="user", content=text)]
        )

    def key(self, text: str) -> CacheKey:
        return cache_key(self.identity, self.body(text), self.fake, 1, self.epochs)

    async def run(self, text: str, user: Identity | None = None) -> tuple[Generation, str]:
        body = self.body(text)
        return await self.flight.run(
            user or self.identity,
            body,
            self.fake,
            self.deadline,
            lambda _deadline, _check: self.fake.complete(body),
            semantic=True,
        )


@pytest_asyncio.fixture
async def demo(resources: Resources, migrated: Settings) -> AsyncIterator[Demo]:
    index = "faq_" + uuid4().hex
    exact = ExactCache(resources.redis, migrated, Metrics())
    model = Constant()
    semantic = SemanticCache(exact, model, 0.05, index, index + ":")
    identity = Identity(
        uuid4(), uuid4(), "admin", frozenset({"fake-chat"}), 1, 1, 1, 1, 1, 10, WORKLOAD
    )
    end = perf_counter() + 6
    epochs = await exact.snapshot(identity.tenant_id, "fake-chat", end)
    case = Demo(
        semantic, SingleFlight(exact, 1, semantic), identity, FakeProvider(), model, epochs, end
    )
    try:
        await semantic.initialize()
        yield case
    finally:
        await resources.redis.ft(index).dropindex(delete_documents=True)
        await resources.redis.delete(*case.key(A).epochs, case.key(A).entry, case.key(B).entry)


async def test_real_search_and_no_replay_publication(demo: Demo) -> None:
    await demo.semantic.initialize()  # replica joining
    first, status = await demo.run(A)
    assert status == "MISS"
    assert await demo.run(A) == (first, "EXACT_HIT")
    assert demo.model.calls == 1
    assert await demo.run(B) == (first, "SEMANTIC_HIT")
    assert await demo.run(B) == (first, "SEMANTIC_HIT")
    assert demo.fake.calls == 1 and demo.model.calls == 3
    key = demo.key(B)
    assert not await demo.semantic.redis.exists(key.entry, demo.semantic.prefix + key.fingerprint)


async def test_fallback_never_publishes_even_with_identical_model(demo: Demo) -> None:
    body = demo.body(A)
    key = demo.key(A)
    calls = 0

    async def fallback() -> Generation:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.03)
        result = await demo.fake.complete(body)
        return FallbackGeneration(
            provider="alternate", configured_model=result.model, **result.model_dump()
        )

    async def run() -> tuple[Generation, str]:
        return await demo.flight.run(
            demo.identity,
            body,
            demo.fake,
            demo.deadline,
            lambda _deadline, _check: fallback(),
            semantic=True,
        )

    async with asyncio.timeout(3):
        responses = await asyncio.gather(*(run() for _ in range(4)))
    assert calls == len(responses) == 4
    assert all(isinstance(r, FallbackGeneration) and s == "MISS" for r, s in responses)
    assert not demo.flight._pollers
    assert not await demo.semantic.redis.exists(
        key.entry, key.lease, demo.semantic.prefix + key.fingerprint
    )
    assert (await demo.run(A))[1] == "MISS"
    assert (await demo.run(B))[1] == "SEMANTIC_HIT"


async def test_incompatible_existing_index(demo: Demo) -> None:
    cache = demo.semantic
    index = cache.index + "_other"
    # Same dimension and compatible query syntax can mask the wrong metric.
    await cache.redis.execute_command(  # type: ignore[no-untyped-call]
        "FT.CREATE",
        index,
        "ON",
        "HASH",
        "PREFIX",
        1,
        cache.prefix,
        "SCHEMA",
        "family",
        "TAG",
        "expires",
        "NUMERIC",
        "vector",
        "VECTOR",
        "FLAT",
        6,
        "TYPE",
        "FLOAT32",
        "DIM",
        DIM,
        "DISTANCE_METRIC",
        "L2",
    )
    try:
        with pytest.raises(ValueError, match="schema"):
            await SemanticCache(cache.cache, demo.model, 1, index, cache.prefix).initialize()
    finally:
        await cache.redis.ft(index).dropindex(delete_documents=False)


async def test_cross_record_vector_swap(demo: Demo, monkeypatch: pytest.MonkeyPatch) -> None:
    # An export query must never reuse an import answer after a partial restore.
    wrong = "How do I import a report?"
    other = VECTOR.pack(0, 1, *([0.0] * (DIM - 2)))
    ev = AsyncMock(side_effect=[other, V, V])
    monkeypatch.setattr(demo.model, "embed", ev)
    assert (await demo.run(wrong))[1] == "MISS"
    assert (await demo.run(A))[1] == "MISS"
    redis = demo.semantic.redis
    source = demo.semantic.prefix + demo.key(A).fingerprint
    target = demo.semantic.prefix + demo.key(wrong).fingerprint
    data = await redis.hgetall(source)
    await redis.hset(target, mapping={k: data[k] for k in (b"vector", b"checksum")})
    await redis.delete(source)
    assert (await demo.run(B))[1] == "MISS"


@pytest.mark.parametrize("stage", ["embed", "nearest"])
async def test_late_optional_result_is_discarded(
    demo: Demo, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    # A ready awaitable can complete after the budget without an event-loop tick.
    await demo.run(A)
    now = perf_counter()
    monkeypatch.setattr("time.perf_counter", lambda: now)
    monkeypatch.setattr("app.cache.semantic.perf_counter", lambda: now)
    # The next exact command starts after the optional stage advanced the
    # clock. Its start and remaining budget must use the same instant.
    monkeypatch.setattr("app.cache.exact.perf_counter", lambda: now)
    target = demo.model if stage == "embed" else demo.semantic
    original = getattr(target, stage)

    async def late(arg: object) -> object:
        nonlocal now
        result = await original(arg)
        now += 0.2
        return result

    monkeypatch.setattr(target, stage, late)
    assert (await demo.run(B))[1] == "MISS"
    event = "embedding_timeout" if stage == "embed" else "semantic_search_timeout"
    assert (
        demo.semantic.cache.metrics.registry.get_sample_value(
            "cacherelay_cache_events_total", {"event": event}
        )
        == 1
    )
    assert not await demo.semantic.redis.exists(demo.semantic.prefix + demo.key(B).fingerprint)


async def test_semantic_cancellation_before_search(
    demo: Demo, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = asyncio.Event()

    async def wait(text: str) -> bytes:
        entered.set()
        await asyncio.Event().wait()
        return V

    async with asyncio.timeout(2):
        with monkeypatch.context() as fault:
            fault.setattr(demo.model, "embed", wait)
            job = asyncio.create_task(demo.run(A))
            await entered.wait()
            job.cancel()
            with pytest.raises(asyncio.CancelledError):
                await job
        assert demo.fake.calls == 0 and not await demo.semantic.redis.exists(demo.key(A).lease)
        assert (await demo.run(A))[1] == "MISS"


async def test_isolation_and_guards(demo: Demo) -> None:
    assert (await demo.run(A))[1] == "MISS"
    for change in (dict(key_id=uuid4()), dict(role="member"), dict(version=2)):
        assert (await demo.run(B, replace(demo.identity, **change)))[1] == "MISS"
    assert (await demo.run(B))[1] == "SEMANTIC_HIT"
    assert (await demo.run("How do I export a report in v1.2?"))[1] == "MISS"
    assert (await demo.run("How do I export a report in v1.3?"))[1] == "MISS"


async def test_nearest_with_competing_seeds(demo: Demo, monkeypatch: pytest.MonkeyPatch) -> None:
    other = VECTOR.pack(0, 1, *([0.0] * (DIM - 2)))
    below = VECTOR.pack(0.93, (1 - 0.93**2) ** 0.5, *([0.0] * (DIM - 2)))
    above = VECTOR.pack(0.95, (1 - 0.95**2) ** 0.5, *([0.0] * (DIM - 2)))
    monkeypatch.setattr(demo.model, "embed", AsyncMock(side_effect=[other, V, above, below]))
    assert (await demo.run("How do I import a report?"))[1] == "MISS"
    answer, status = await demo.run(A)
    assert status == "MISS"
    assert await demo.run(B) == (answer, "SEMANTIC_HIT")
    assert (await demo.run("How can I download a report?"))[1] == "MISS"


async def test_failed_search_startup_releases_embedding(
    migrated: Settings, resources: Resources, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed = Mock()
    monkeypatch.setattr(LocalEmbedding, "start", AsyncMock())
    monkeypatch.setattr(LocalEmbedding, "close", closed)
    monkeypatch.setattr(SemanticCache, "initialize", AsyncMock(side_effect=TimeoutError))
    config = migrated.model_copy(update={"semantic_model_dir": "fixture"})
    async with open_gateway(config, resources) as gateway:
        assert gateway.flight.semantic is None
        closed.assert_called_once()
    closed.assert_called_once()


@pytest.mark.parametrize(
    "damage",
    [
        "family",
        "question",
        "checksum",
        "vector",
        "expires",
        "persistent",
        "missing",
        "expired",
        "corrupt_exact",
        "removed_exact",
        "model",
        "tenant",
    ],
)
async def test_candidate_changes_after_search(
    demo: Demo, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    await demo.run(A)
    cache = demo.semantic
    redis = cache.redis
    key = demo.key(A)
    candidate = cache.prefix + key.fingerprint
    original = cache.nearest
    changed = False

    async def race(evidence: Evidence) -> str | None:
        nonlocal changed
        hit = await original(evidence)
        if changed or hit != key.fingerprint:
            return hit
        match damage:
            case "persistent":
                await redis.persist(candidate)
            case "missing":
                await redis.delete(candidate)
            case "expired":
                await redis.pexpire(candidate, 1)
                await asyncio.sleep(0.02)
            case "corrupt_exact":
                await redis.set(key.entry, b"{", keepttl=True)
            case "removed_exact":
                await redis.delete(key.entry)
            case "tenant" | "model":
                await cache.cache.invalidate(
                    demo.identity.tenant_id,
                    "fake-chat" if damage == "model" else None,
                    demo.deadline,
                )
            case _:
                await redis.hset(candidate, damage, B if damage == "question" else "wrong")
        changed = True
        return hit

    monkeypatch.setattr(cache, "nearest", race)
    fresh, status = await demo.run(B)
    assert changed and status == "MISS" and demo.fake.calls == 2
    assert fresh == await FakeProvider().complete(demo.body(B))


@pytest.mark.parametrize(
    "fault",
    ["timeout", "dimension", "version", "gate", "search", "provider", "truncated", "wrong_model"],
)
async def test_degradation(demo: Demo, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    async def stall(text: str) -> bytes:
        await asyncio.Event().wait()
        return V

    if fault == "timeout":
        monkeypatch.setattr(demo.model, "embed", stall)
    elif fault == "dimension":
        monkeypatch.setattr(demo.model, "embed", AsyncMock(return_value=b""))
    elif fault == "version":
        demo.model.version = "unapproved"
    elif fault == "gate":
        monkeypatch.setattr("app.cache.semantic.APPROVED", False)
    elif fault == "search":
        demo.semantic.index = "missing_" + uuid4().hex
    elif fault == "provider":
        demo.fake.failure = "unavailable"
        with pytest.raises(ProviderUnavailable):
            await demo.run(A)
    elif fault in ("truncated", "wrong_model"):
        result = await demo.fake.complete(demo.body(A))
        if fault == "truncated":
            result.choices[0].finish_reason = "length"
        else:
            result.model = "other"
        monkeypatch.setattr(demo.fake, "complete", AsyncMock(return_value=result))
    if fault != "provider":
        async with asyncio.timeout(1):
            assert (await demo.run(A))[1] == "MISS"
    key = demo.key(A)
    assert not await demo.semantic.redis.exists(demo.semantic.prefix + key.fingerprint, key.lease)
    if fault in ("provider", "truncated", "wrong_model"):
        assert not await demo.semantic.redis.exists(key.entry)
    else:
        assert (await demo.run(A))[1] == "EXACT_HIT"
    assert demo.fake.calls == 1


@pytest.mark.parametrize("race", ["owner", "epoch"])
async def test_publication_fenced(demo: Demo, monkeypatch: pytest.MonkeyPatch, race: str) -> None:
    semantic = demo.semantic
    publish = semantic.publish
    key = demo.key(A)
    called = False

    async def rotate(k: CacheKey, token: str, evidence: Evidence, deadline: float) -> None:
        nonlocal called
        if race == "owner":
            await semantic.redis.set(key.lease, "successor", px=1000)
        else:
            await semantic.cache.invalidate(demo.identity.tenant_id, None, deadline)
        await publish(k, token, evidence, deadline)
        called = True

    monkeypatch.setattr(semantic, "publish", rotate)
    assert (await demo.run(A))[1] == "MISS"
    assert called and not await semantic.redis.exists(semantic.prefix + key.fingerprint)
    assert (
        semantic.cache.metrics.registry.get_sample_value(
            "cacherelay_cache_events_total", {"event": "semantic_store_skipped"}
        )
        == 1
    )
    if race == "owner":
        assert await semantic.redis.get(key.lease) == b"successor"


async def test_semantic_cold_burst(demo: Demo) -> None:
    demo.fake.latency_ms = 150
    results = await asyncio.gather(*(demo.run(A) for _ in range(12)))
    assert demo.fake.calls == 1 and sum(status == "MISS" for _, status in results) == 1
    assert len({item.model_dump_json() for item, _ in results}) == 1


async def test_failed_semantic_write_preserves_exact(demo: Demo) -> None:
    key = demo.key(A)
    candidate = demo.semantic.prefix + key.fingerprint
    await demo.semantic.redis.set(candidate, "wrong-type", px=2000)
    answer, status = await demo.run(A)
    assert status == "MISS"
    assert await demo.run(A) == (answer, "EXACT_HIT")
    assert demo.fake.calls == 1
    assert not await demo.semantic.redis.exists(key.lease)


async def test_semantic_store_timeout_keeps_exact_only(
    demo: Demo, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = demo.semantic.cache
    dispatch = cache._command
    started = asyncio.Event()

    async def stall_store(deadline: float, operation: str, *args: str | bytes | int) -> object:
        if operation == "semantic_store":
            started.set()
            await asyncio.Event().wait()
        return await dispatch(deadline, operation, *args)

    with monkeypatch.context() as fault:
        fault.setattr(cache, "_command", stall_store)
        async with asyncio.timeout(2):
            answer, status = await demo.run(A)
    assert started.is_set()
    assert status == "MISS"
    assert (
        cache.metrics.registry.get_sample_value(
            "cacherelay_cache_events_total", {"event": "semantic_write_failed"}
        )
        == 1
    )
    assert not await cache.redis.exists(demo.key(A).lease)
    assert await demo.run(A) == (answer, "EXACT_HIT")
    assert demo.fake.calls == 1
    assert (await demo.run(B))[1] == "MISS"
    assert demo.fake.calls == 2


async def test_real_held_out_replay(demo: Demo) -> None:
    directory = os.environ.get("FAQ_EVAL_MODEL")
    if not directory:
        pytest.skip("Set FAQ_EVAL_MODEL for local CPU + Redis replay")
    model = LocalEmbedding(Path(directory))
    report = json.loads(DATA.with_suffix(".json").read_text(encoding="utf-8"))
    errors = {(e["seed"], e["query"]) for e in report["errors"]}
    hits = wrong = mandatory = 0
    elapsed = []
    demo.semantic.embedder = model
    demo.semantic.timeout = 1
    try:
        async with asyncio.timeout(120):
            await model.start()
        for pair in read_pairs():
            if pair.split != "held":
                continue
            # One fresh key scope per pair, one exact seed, one query.
            demo.identity = replace(demo.identity, key_id=uuid4())
            demo.deadline = perf_counter() + 5
            seed, status = await demo.run(pair.seed)
            assert status == "MISS"
            document = demo.semantic.prefix + demo.key(pair.seed).fingerprint
            assert await demo.semantic.redis.exists(document), pair
            start = perf_counter()
            answer, status = await demo.run(pair.query)
            elapsed.append((perf_counter() - start) * 1000)
            hit = status == "SEMANTIC_HIT"
            assert status in {"MISS", "SEMANTIC_HIT"}
            assert hit == (answer == seed)
            assert (hit != pair.equivalent) == ((pair.seed, pair.query) in errors), pair
            hits += hit
            wrong += hit and not pair.equivalent
            mandatory += hit and pair.mandatory
        assert (hits, wrong, mandatory) == (
            report["held"]["hits"],
            report["held"]["false_accepts"],
            0,
        )
        # A degraded lookup could otherwise appear to be a correct rejection.
        rejected = demo.semantic.cache.metrics.registry.get_sample_value(
            "cacherelay_cache_events_total", {"event": "semantic_rejected"}
        )
        assert len(elapsed) == report["held"]["pairs"]
        assert rejected == len(elapsed) - hits, {
            (sample.name, str(sample.labels)): sample.value
            for family in demo.semantic.cache.metrics.registry.collect()
            for sample in family.samples
            if sample.name.endswith("_total")
        }
        percentiles = statistics.quantiles(elapsed, n=100, method="inclusive")
        print(
            "Held-out Redis replay",
            len(elapsed),
            hits,
            wrong,
            mandatory,
            "query ms p50/p95/p99",
            [percentiles[n - 1] for n in (50, 95, 99)],
        )
    finally:
        model.close()


async def test_snapshot_recovery_fences_semantic_fetch_and_store(
    demo: Demo, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Leave an entire valid keyspace in place, including an owner lease.
    # Substitute only the server identity inside the two real Lua checks.
    from app.cache import semantic

    original, status = await demo.run(A)
    assert status == "MISS"
    seed, query = demo.key(A), demo.key(B)
    index = demo.semantic
    ctx = Context(demo.identity, demo.body(B), demo.fake, 1)
    evidence = Evidence(ctx.family(query, VERSION), B, V)
    assert await index.fetch(ctx, query, evidence, seed.fingerprint, demo.deadline) == original
    assert await index.cache.acquire(seed, "previous", demo.deadline)
    try:
        for name in ("FETCH", "STORE"):
            script = getattr(semantic, name)
            monkeypatch.setattr(
                semantic, name, script.replace("return id", 'return string.rep("0", 40)')
            )
        assert await index.fetch(ctx, query, evidence, seed.fingerprint, demo.deadline) is None
        vector = index.prefix + seed.fingerprint
        assert await index.redis.delete(vector) == 1
        await index.publish(seed, "previous", Evidence(evidence.family, A, V), demo.deadline)
        assert not await index.redis.exists(vector)
    finally:
        await index.cache.release(seed, "previous", demo.deadline)
