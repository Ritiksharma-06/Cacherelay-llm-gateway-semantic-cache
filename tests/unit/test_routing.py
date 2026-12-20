import asyncio
import random
import time
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr

from app.api.schemas import ChatRequest, Message
from app.core.config import RouteRule, Settings
from app.core.errors import GatewayError
from app.providers.base import Failure, FallbackGeneration, Generation, ProviderUnavailable
from app.providers.fake import FakeProvider
from app.routing.breaker import State
from app.routing.registry import Registry
from app.routing.router import Router
from app.telemetry import Metrics

REQUEST = ChatRequest(model="support", messages=[Message(role="user", content="secret")])
ALLOWED = frozenset({"support", "main", "backup"})


class Backup(FakeProvider):
    name = "alternate"
    model = "other"


def configured(*providers: FakeProvider, threshold: int = 5, attempts: int = 2) -> Router:
    settings = Settings(
        database_url=SecretStr("postgresql+asyncpg://localhost/test"),
        redis_url=SecretStr("redis://localhost"),
        provider_max_attempts=attempts,
        breaker_threshold=threshold,
        breaker_cooldown_seconds=10,
        provider_concurrency=2,
    )
    return Router(providers, settings, Metrics())


def test_authorization_and_capability_filtering() -> None:
    main, backup = FakeProvider(), Backup()
    registry = Registry(
        {"main": main, "backup": backup},
        {
            "support": RouteRule(primary="main", fallbacks=("backup",), max_tokens=512),
            "main": RouteRule(primary="main", system_messages=False),
            "backup": RouteRule(primary="backup", multi_turn=False),
        },
    )
    assert registry.resolve(REQUEST, ALLOWED) == (main, backup)
    assert registry.resolve(REQUEST, ALLOWED - {"backup"}) == (main,)
    history = REQUEST.model_copy(update={"messages": REQUEST.messages * 2})
    assert registry.resolve(history, ALLOWED) == (main,)
    for allowed in (ALLOWED - {"support"}, ALLOWED - {"main"}):
        with pytest.raises(GatewayError) as exc:
            registry.resolve(REQUEST, allowed)
        assert exc.value.status == 403
    updates: list[dict[str, object]] = [
        {"messages": [Message(role="system", content="instruction")]},
        {"max_tokens": 513},
        {"stream": True},
    ]
    for update in updates:
        with pytest.raises(GatewayError) as exc:
            registry.resolve(REQUEST.model_copy(update=update), ALLOWED)
        assert exc.value.code == "unsupported_capability"


@pytest.mark.parametrize(
    "alias,rule",
    [
        ("support", RouteRule(primary="missing")),
        ("support", RouteRule(primary="main", fallbacks=("main",))),
        ("main", RouteRule(primary="backup")),
        ("support", RouteRule(primary="main", fallbacks=("support",))),
    ],
)
def test_no_recursive_or_unknown_routes(alias: str, rule: RouteRule) -> None:
    with pytest.raises(ValueError):
        Registry({"main": FakeProvider(), "backup": Backup()}, {alias: rule})


@pytest.mark.asyncio
async def test_retry_after_backoff_and_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = FakeProvider()
    router = configured(provider, attempts=4)
    result = await provider.complete(REQUEST)
    complete = AsyncMock(
        side_effect=[
            ProviderUnavailable(Failure.RATE_LIMIT, 1),
            ProviderUnavailable(Failure.CONNECT),
            ProviderUnavailable(Failure.CONNECT),
            result,
        ]
    )
    monkeypatch.setattr(provider, "complete", complete)
    now = 10.0
    waits: list[float] = []

    async def advance(delay: float) -> None:
        nonlocal now
        assert not router.slots["fake"].locked()
        if delay > 0:
            waits.append(delay)
        now += delay

    monkeypatch.setattr(time, "perf_counter", lambda: now)
    monkeypatch.setattr(asyncio, "sleep", advance)
    monkeypatch.setattr(random, "uniform", lambda low, high: high / 2)
    assert await router.generate((provider,), REQUEST, 20, 1) == result
    assert complete.await_count == 4
    assert waits == pytest.approx([1, 0.05, 0.1])
    complete.side_effect = ProviderUnavailable(Failure.RATE_LIMIT, 5)
    with pytest.raises(GatewayError) as exc:
        await router.generate((provider,), REQUEST, now + 4, 2)
    assert exc.value.status == 504 and complete.await_count == 5
    assert len(waits) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure,status",
    [
        ("auth", 503),
        ("rejected", 400),
        ("server", 503),
        ("timeout", 504),
        ("ambiguous", 503),
    ],
)
async def test_unsafe_failure_stops_all_routes(failure: str, status: int) -> None:
    main, backup = FakeProvider(failure=failure), Backup()
    router = configured(main, backup, threshold=1)
    with pytest.raises(GatewayError) as exc:
        await router.generate((main, backup), REQUEST, time.perf_counter() + 2, 1)
    assert exc.value.status == status
    assert (main.calls, backup.calls) == (1, 0)
    state = router.breakers[(main.name, main.model)].state
    assert state == (State.CLOSED if failure in {"auth", "rejected"} else State.OPEN)


@pytest.mark.asyncio
async def test_pre_dispatch_outage_skips_unavailable_route() -> None:
    main, backup = FakeProvider(failure="unavailable"), Backup()
    router = configured(main, backup)
    result = await router.generate((main, backup), REQUEST, time.perf_counter() + 2, 1)
    assert isinstance(result, FallbackGeneration) and result.provider == backup.name
    assert (main.calls, backup.calls) == (1, 1)


@pytest.mark.asyncio
async def test_total_budget_and_open_primary() -> None:
    main, backup = FakeProvider(failure="connect"), Backup(failure="rate_limit")
    router = configured(main, backup, threshold=2)
    for attempts in (1, 2):
        with pytest.raises(GatewayError) as exc:
            await router.generate((main, backup), REQUEST, time.perf_counter() + 2, 1)
        assert exc.value.code == "provider_unavailable"
        assert main.calls == backup.calls == attempts
    with pytest.raises(GatewayError) as exc:
        await router.generate((main, backup), REQUEST, time.perf_counter() + 2, 1)
    assert exc.value.code == "provider_unavailable" and main.calls == backup.calls == 2
    router = configured(main, backup, threshold=1, attempts=1)
    backup.failure = "none"
    with pytest.raises(GatewayError):
        await router.generate((main, backup), REQUEST, time.perf_counter() + 2, 1)
    assert (main.calls, backup.calls) == (3, 2)
    result = await router.generate((main, backup), REQUEST, time.perf_counter() + 2, 1)
    assert isinstance(result, FallbackGeneration) and result.provider == backup.name
    assert (main.calls, backup.calls) == (3, 3)


@pytest.mark.asyncio
async def test_half_open_single_probe_and_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    main = FakeProvider(failure="connect")
    router = configured(main, threshold=1)
    circuit = router.breakers[(main.name, main.model)]
    now = time.perf_counter()
    monkeypatch.setattr(time, "perf_counter", lambda: now)

    async def call() -> Generation:
        return await router.generate((main,), REQUEST, now + 5, 2)

    def current_state() -> State:
        return circuit.state

    stale = circuit.enter()
    assert stale is not None
    with pytest.raises(GatewayError):
        await call()
    circuit.finish(stale, True)
    assert current_state() == State.OPEN
    now += 9
    with pytest.raises(GatewayError):
        await call()
    assert main.calls == 1
    now += 2
    with pytest.raises(GatewayError):
        await call()
    assert current_state() == State.OPEN and main.calls == 2
    now += 11
    started = asyncio.Event()

    async def hold(body: ChatRequest) -> Generation:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    async with asyncio.timeout(3):
        with monkeypatch.context() as patch:
            patch.setattr(main, "complete", hold)
            probe = asyncio.create_task(call())
            await started.wait()
            assert current_state() == State.HALF_OPEN
            rejected = await asyncio.gather(*(call() for _ in range(20)), return_exceptions=True)
            assert all(isinstance(e, GatewayError) and e.status == 503 for e in rejected)
            probe.cancel()
            with pytest.raises(asyncio.CancelledError):
                await probe
        main.failure = "none"
        assert (await call()).model == main.model
        assert circuit.state == State.CLOSED and main.calls == 3
        assert not router.slots[main.name].locked()
        assert (
            router.metrics.registry.get_sample_value(
                "cacherelay_circuit_rejected_total",
                {"provider": "fake", "model": "fake-v1", "state": "half_open"},
            )
            == 20
        )


@pytest.mark.asyncio
async def test_cancel_backoff_releases_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    main = FakeProvider()
    router = configured(main)
    started = asyncio.Event()

    async def reject(body: ChatRequest) -> Generation:
        started.set()
        raise ProviderUnavailable(Failure.RATE_LIMIT, 10)

    with monkeypatch.context() as patch:
        patch.setattr(main, "complete", reject)
        async with asyncio.timeout(2):
            task = asyncio.create_task(
                router.generate((main,), REQUEST, time.perf_counter() + 20, 2)
            )
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert (await router.generate((main,), REQUEST, time.perf_counter() + 2, 1)).model == main.model
    assert main.calls == 1


@pytest.mark.asyncio
async def test_pending_cancellation_stops_failover(monkeypatch: pytest.MonkeyPatch) -> None:
    main, backup = FakeProvider(), Backup()
    router = configured(main, backup)

    async def reject(body: ChatRequest) -> Generation:
        current = asyncio.current_task()
        assert current
        current.cancel()
        raise ProviderUnavailable(Failure.CONNECT)

    monkeypatch.setattr(main, "complete", reject)
    task = asyncio.create_task(router.generate((main, backup), REQUEST, time.perf_counter() + 5, 2))
    with pytest.raises(asyncio.CancelledError):
        await task
    assert backup.calls == 0


@pytest.mark.asyncio
async def test_late_failure_cannot_start_failover(monkeypatch: pytest.MonkeyPatch) -> None:
    main, backup = FakeProvider(), Backup()
    router = configured(main, backup)
    now = time.perf_counter()
    monkeypatch.setattr(time, "perf_counter", lambda: now)

    async def late(body: ChatRequest) -> Generation:
        nonlocal now
        now += 3
        raise ProviderUnavailable(Failure.RATE_LIMIT)

    monkeypatch.setattr(main, "complete", late)
    with pytest.raises(GatewayError) as exc:
        await router.generate((main, backup), REQUEST, now + 10, 2)
    assert exc.value.status == 504 and backup.calls == 0
