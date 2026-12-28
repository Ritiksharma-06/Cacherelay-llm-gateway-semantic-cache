import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.core import lifespan
from app.core.config import Settings
from app.main import create_app

pytestmark = pytest.mark.asyncio


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url=SecretStr("postgresql+asyncpg://localhost/test"),
        redis_url=SecretStr("redis://localhost"),
        health_check_timeout_seconds=1,
    )


@pytest.fixture
def clients(monkeypatch: pytest.MonkeyPatch) -> tuple[AsyncMock, MagicMock]:
    redis = AsyncMock()
    redis.ping.return_value = True
    engine = MagicMock()
    engine.dispose = AsyncMock()
    monkeypatch.setattr(lifespan, "create_redis", lambda _: redis)
    monkeypatch.setattr(lifespan, "create_engine", lambda _, **kwargs: engine)
    return redis, engine


async def test_health_and_recovery(
    settings: Settings, clients: tuple[AsyncMock, MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    redis, engine = clients
    accounting = MagicMock()
    accounting.dispose = AsyncMock()
    factory = MagicMock(side_effect=[engine, accounting])
    monkeypatch.setattr(lifespan, "create_engine", factory)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        writer = app.state.gateway.writer
        config = factory.call_args_list[1].args[0]
        assert (config.db_pool_size, config.db_max_overflow) == (2, 0)
        redis.ping.reset_mock()
        engine.connect.reset_mock()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            live = await http.get("/health/live")
            assert live.status_code == 200
            assert live.json() == {"status": "alive"}
            redis.ping.assert_not_awaited()
            engine.connect.assert_not_called()
            for redis_down, db_down in [(True, False), (False, True), (True, True), (False, False)]:
                redis.ping.side_effect = ConnectionError("secret") if redis_down else None
                engine.connect.side_effect = TimeoutError("secret") if db_down else None
                response = await http.get("/health/ready")
                failed = redis_down or db_down
                assert response.status_code == (503 if failed else 200)
                assert response.json() == {
                    "status": "not_ready" if failed else "ready",
                    "checks": {
                        "redis": "down" if redis_down else "up",
                        "postgres": "down" if db_down else "up",
                    },
                }
    engine.dispose.assert_awaited_once()
    redis.aclose.assert_awaited_once()
    accounting.dispose.assert_awaited_once()
    assert writer.closed and writer.worker.done()
    assert not hasattr(app.state, "resources")


async def test_partial_setup_cleanup(
    settings: Settings, clients: tuple[AsyncMock, MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    redis, _ = clients
    monkeypatch.setattr(lifespan, "create_engine", MagicMock(side_effect=RuntimeError("setup")))
    with pytest.raises(RuntimeError, match="setup"):
        async with lifespan.open_resources(settings):
            pytest.fail("unexpected startup")
    redis.aclose.assert_awaited_once()


@pytest.mark.parametrize(("pool", "limit", "expected"), [(2, 64, 2), (64, 32, 16), (16, 3, 3)])
async def test_gateway_warms_bounded_pool_once(
    settings: Settings,
    clients: tuple[AsyncMock, MagicMock],
    pool: int,
    limit: int,
    expected: int,
) -> None:
    redis, _ = clients
    config = settings.model_copy(
        update={"redis_max_connections": pool, "max_inflight_requests": limit}
    )
    barrier = asyncio.Barrier(expected)

    async def concurrent_ping() -> bool:
        await barrier.wait()
        return True

    redis.ping.side_effect = concurrent_ping
    async with lifespan.open_resources(config, identity_only=True) as resources:
        assert redis.ping.await_count == expected
        redis.ping.side_effect = None
        assert (await resources.checks())["redis"] == "up"
        assert redis.ping.await_count == expected + 1


async def test_gateway_warmup_timeout_joins_pending_probes(
    settings: Settings, clients: tuple[AsyncMock, MagicMock]
) -> None:
    redis, engine = clients
    config = settings.model_copy(
        update={"redis_max_connections": 3, "health_check_timeout_seconds": 0.1}
    )
    pending = 0

    async def stall() -> bool:
        nonlocal pending
        if redis.ping.await_count == 1:
            return True
        pending += 1
        try:
            await asyncio.Event().wait()
        finally:
            pending -= 1
        raise AssertionError

    redis.ping.side_effect = stall
    with pytest.raises(RuntimeError, match="^Unavailable at startup: redis$"):
        async with lifespan.open_resources(config, identity_only=True):
            pytest.fail("partial warmup accepted")
    assert redis.ping.await_count == 3 and pending == 0
    redis.aclose.assert_awaited_once()
    engine.dispose.assert_awaited_once()


async def test_failed_startup(settings: Settings, clients: tuple[AsyncMock, MagicMock]) -> None:
    redis, engine = clients
    redis.ping.side_effect = ConnectionError("secret")
    with pytest.raises(RuntimeError, match="^Unavailable at startup: redis$"):
        async with lifespan.open_resources(settings):
            pytest.fail("unexpected startup")
    redis.aclose.assert_awaited_once()
    engine.dispose.assert_awaited_once()


async def test_concurrent_timeout(settings: Settings, clients: tuple[AsyncMock, MagicMock]) -> None:
    redis, engine = clients
    async with lifespan.open_resources(settings) as resources:
        started = asyncio.Event()

        async def hang() -> None:
            started.set()
            await asyncio.Event().wait()

        async def wait_for_redis(*args: object) -> int:
            await started.wait()
            return 1

        redis.ping.side_effect = hang
        engine.connect.return_value.__aenter__.return_value.execute.side_effect = wait_for_redis
        fast = replace(resources, health_timeout=0.1)
        assert await asyncio.wait_for(fast.checks(), 2) == {"redis": "down", "postgres": "up"}


@pytest.mark.parametrize("gateway", [False, True])
async def test_cancel_startup(
    settings: Settings, clients: tuple[AsyncMock, MagicMock], gateway: bool
) -> None:
    redis, engine = clients
    started = asyncio.Event()
    pending = 0

    async def hang() -> None:
        nonlocal pending
        pending += 1
        if pending == (16 if gateway else 1):
            started.set()
        try:
            await asyncio.Event().wait()
        finally:
            pending -= 1

    async def start() -> None:
        async with lifespan.open_resources(settings, identity_only=gateway):
            pytest.fail("unexpected startup")

    redis.ping.side_effect = hang
    task = asyncio.create_task(start())
    await asyncio.wait_for(started.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert pending == 0
    redis.aclose.assert_awaited_once()
    engine.dispose.assert_awaited_once()
