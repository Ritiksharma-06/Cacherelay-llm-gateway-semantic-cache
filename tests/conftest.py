"""Integration fixtures use only the loopback Compose test database."""

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from pydantic import SecretStr

from app.core.config import Settings
from app.core.lifespan import Resources, open_resources


@pytest.fixture(scope="session")
def migrated() -> Settings:
    database = "postgresql+asyncpg://cacherelay:local-only@127.0.0.1:15432/cacherelay_test"
    redis = "redis://127.0.0.1:16379/0"
    if os.getenv("CACHERELAY_TEST_ISOLATED") == "1":
        database = database.replace(":15432/", ":25432/")
        redis = "redis://127.0.0.1:26379/0"
    with pytest.MonkeyPatch.context() as env:
        env.setenv("DATABASE_URL", database)
        env.setenv("REDIS_URL", redis)
        command.upgrade(Config("alembic.ini"), "head")
    return Settings(
        database_url=SecretStr(database),
        redis_url=SecretStr(redis),
        fake_latency_ms=0,
        fake_failure="none",
        cacherelay_openai_api_key=None,
        ollama_model=None,
        model_routes={},
        provider_max_attempts=2,
        breaker_threshold=5,
        breaker_cooldown_seconds=15,
        metrics_token=None,
        provider_concurrency=8,
        max_inflight_requests=64,
        request_timeout_seconds=10,
        provider_timeout_seconds=5,
        semantic_model_dir=None,
    )


@pytest_asyncio.fixture
async def resources(migrated: Settings) -> AsyncIterator[Resources]:
    async with open_resources(migrated) as services:
        yield services
