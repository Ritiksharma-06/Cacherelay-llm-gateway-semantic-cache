"""Run explicitly against the loopback ports of the local Compose project."""

import asyncio
import struct
from dataclasses import replace
from time import perf_counter
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.commands.search.field import VectorField
from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import Query
from sqlalchemy import text

from app.cache.exact import CoordinationTimeout, ExactCache
from app.cache.identity import epoch_keys
from app.core.config import Settings
from app.core.lifespan import open_resources
from app.main import create_app
from app.telemetry import Metrics

pytestmark = pytest.mark.integration


@pytest.fixture
def settings(migrated: Settings) -> Settings:
    return migrated


def test_migrations_are_repeatable(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", settings.database_url.get_secret_value())
    monkeypatch.setenv("REDIS_URL", settings.redis_url.get_secret_value())
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    command.upgrade(config, "head")

    async def verify() -> None:
        async with open_resources(settings) as resources, resources.sessions() as session:
            assert await session.scalar(text("SELECT current_database()")) == "cacherelay_test"
            assert await session.scalar(text("SELECT version_num FROM alembic_version")) == "0006"

    asyncio.run(verify())


@pytest.mark.asyncio
async def test_vector_search(settings: Settings) -> None:
    index = f"test_{uuid4().hex}"
    key = f"{index}:one"
    vector = struct.pack("<ff", 1, 0)
    async with open_resources(settings) as resources:
        redis = resources.redis
        assert await redis.config_get("maxmemory-policy") == {"maxmemory-policy": "noeviction"}
        assert int((await redis.config_get("maxmemory"))["maxmemory"] or 0) > 0
        search = redis.ft(index)
        field = VectorField("v", "FLAT", {"TYPE": "FLOAT32", "DIM": 2, "DISTANCE_METRIC": "COSINE"})
        # redis-py 8.2.1 leaves this constructor untyped.
        definition = IndexDefinition(  # type: ignore[no-untyped-call]
            prefix=[f"{index}:"], index_type=IndexType.HASH
        )
        await search.create_index([field], definition=definition, skip_initial_scan=True)
        try:
            async with redis.pipeline(transaction=True) as pipe:
                pipe.hset(key, mapping={"v": vector})
                pipe.expire(key, 60)
                await pipe.execute()
            async with asyncio.timeout(3):
                while True:
                    query = Query("*=>[KNN 1 @v $q]").no_content().dialect(2)
                    result = await search.search(query, query_params={"q": vector})
                    if result.total:
                        assert [doc.id for doc in result.docs] == [key]
                        break
                    await asyncio.sleep(0.05)
        finally:
            await search.dropindex(delete_documents=False)
            await redis.delete(key)


@pytest.mark.asyncio
async def test_pool_timeout_and_recovery(settings: Settings) -> None:
    limited = settings.model_copy(update={"db_pool_size": 1, "db_max_overflow": 0})
    async with open_resources(limited) as resources:
        # Hold the only connection past the probe deadline. The cancelled
        # waiter must leave the pool usable when the connection is returned.
        async with resources.engine.connect():
            probe = replace(resources, health_timeout=0.25)
            async with asyncio.timeout(2):
                assert await probe.checks() == {"redis": "up", "postgres": "down"}
        assert await resources.checks() == {"redis": "up", "postgres": "up"}


@pytest.mark.asyncio
async def test_warm_pool_checkout_still_consumes_cache_budget(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = settings.model_copy(update={"redis_max_connections": 2})
    async with open_resources(config, identity_only=True) as resources:
        redis = resources.redis
        cache = ExactCache(redis, config, Metrics())
        tenant = uuid4()

        def unexpected_connect() -> None:
            pytest.fail("first burst needed another connection")

        monkeypatch.setattr(redis.connection_pool, "make_connection", unexpected_connect)
        async with asyncio.timeout(2), redis.client(), redis.client():
            with pytest.raises(CoordinationTimeout) as error:
                await cache.snapshot(tenant, "fake-chat", perf_counter() + 5)
            assert error.value.operation == "snapshot"
        # After a cancelled checkout both the pool and read permit must be reusable.
        async with asyncio.timeout(2), redis.client():
            try:
                await cache.snapshot(tenant, "fake-chat", perf_counter() + 5)
            finally:
                await redis.delete(*epoch_keys(tenant, "fake-chat"))


@pytest.mark.asyncio
async def test_readiness(settings: Settings) -> None:
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.get("/health/ready")
        assert response.status_code == 200
        assert response.json()["checks"] == {"redis": "up", "postgres": "up"}
