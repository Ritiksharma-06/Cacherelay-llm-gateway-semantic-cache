import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.cache.exact import ExactCache
from app.coordination.limiter import RateLimiter
from app.coordination.singleflight import SingleFlight
from app.core.config import Settings
from app.db.identity import IDENTITY_QUERY, Authenticator
from app.db.postgres import create_engine
from app.db.redis import create_redis
from app.gateway.service import Gateway
from app.providers.base import Provider
from app.providers.fake import FakeProvider
from app.providers.openai import OpenAIProvider
from app.telemetry import Metrics


@dataclass(frozen=True)
class Resources:
    redis: Redis
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    health_timeout: float

    async def _postgres_ok(self) -> bool:
        async with self.engine.connect() as connection:
            # Verify the admission schema and read privileges without loading keys.
            await connection.execute(IDENTITY_QUERY.limit(0))
            return True

    async def checks(self) -> dict[str, str]:
        deadline = asyncio.get_running_loop().time() + self.health_timeout

        async def probe(check: Callable[[], Awaitable[object]]) -> str:
            try:
                async with asyncio.timeout_at(deadline):
                    return "up" if await check() else "down"
            except Exception:
                # Pool and driver errors can include credentials. Cancellation propagates.
                return "down"

        redis, postgres = await asyncio.gather(probe(self.redis.ping), probe(self._postgres_ok))
        return {"redis": redis, "postgres": postgres}


@asynccontextmanager
async def open_resources(settings: Settings) -> AsyncIterator[Resources]:
    async with AsyncExitStack() as stack:
        redis = create_redis(settings)
        stack.push_async_callback(redis.aclose)
        engine = create_engine(settings)
        stack.push_async_callback(engine.dispose)
        resources = Resources(
            redis,
            engine,
            async_sessionmaker(engine, expire_on_commit=False),
            settings.health_check_timeout_seconds,
        )
        failed = [name for name, state in (await resources.checks()).items() if state != "up"]
        if failed:
            raise RuntimeError("Unavailable at startup: " + ", ".join(failed))
        yield resources


@asynccontextmanager
async def open_gateway(settings: Settings, resources: Resources) -> AsyncIterator[Gateway]:
    async with AsyncExitStack() as stack:
        providers: dict[str, Provider] = {
            "fake-chat": FakeProvider(settings.fake_latency_ms, settings.fake_failure)
        }
        if settings.cacherelay_openai_api_key is not None:
            client = await stack.enter_async_context(
                httpx.AsyncClient(
                    limits=httpx.Limits(max_connections=settings.provider_concurrency),
                    timeout=settings.provider_timeout_seconds,
                    trust_env=False,
                )
            )
            providers["openai-chat"] = OpenAIProvider(
                client, settings.cacherelay_openai_api_key, settings.openai_model
            )
        metrics = Metrics()
        yield Gateway(
            settings,
            Authenticator(resources.sessions),
            RateLimiter(resources.redis),
            providers,
            metrics,
            SingleFlight(
                ExactCache(resources.redis, settings, metrics), settings.cache_route_version
            ),
        )
