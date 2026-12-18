import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.postgres import create_engine
from app.db.redis import create_redis


@dataclass(frozen=True)
class Resources:
    redis: Redis
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    health_timeout: float

    async def _postgres_ok(self) -> bool:
        async with self.engine.connect() as connection:
            return bool(await connection.scalar(text("SELECT 1")) == 1)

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
