import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import tracing
from app.cache.exact import ExactCache
from app.cache.semantic import APPROVED, SemanticCache
from app.coordination.limiter import RateLimiter
from app.coordination.singleflight import SingleFlight
from app.core.config import Settings
from app.db.identity import IDENTITY_QUERY, Authenticator
from app.db.postgres import create_engine
from app.db.redis import create_redis
from app.embeddings import LocalEmbedding
from app.gateway.service import Gateway
from app.providers.base import Provider
from app.providers.fake import FakeProvider
from app.providers.http import ProviderTransport
from app.providers.ollama import OllamaProvider
from app.providers.openai import OpenAIProvider
from app.telemetry import Metrics
from app.usage.store import Repository, Writer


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

    async def checks(self, *, redis_probes: int = 1) -> dict[str, str]:
        deadline = asyncio.get_running_loop().time() + self.health_timeout

        async def probe(check: Callable[[], Awaitable[object]]) -> str:
            try:
                async with asyncio.timeout_at(deadline):
                    return "up" if await check() else "down"
            except Exception:
                # Pool and driver errors can include credentials. Cancellation propagates.
                return "down"

        async with asyncio.TaskGroup() as group:
            count = min(16, max(1, redis_probes))
            redis = [group.create_task(probe(self.redis.ping)) for _ in range(count)]
            postgres = group.create_task(probe(self._postgres_ok))
        ready = all(task.result() == "up" for task in redis)
        return {"redis": "up" if ready else "down", "postgres": postgres.result()}


@asynccontextmanager
async def open_resources(
    settings: Settings, *, identity_only: bool = False
) -> AsyncIterator[Resources]:
    async with AsyncExitStack() as stack:
        redis = create_redis(settings)
        stack.push_async_callback(redis.aclose)
        engine = (
            create_engine(settings, identity_only=True)
            if identity_only
            else create_engine(settings)
        )
        stack.push_async_callback(engine.dispose)
        resources = Resources(
            redis,
            engine,
            async_sessionmaker(engine, expire_on_commit=False),
            settings.health_check_timeout_seconds,
        )
        # A cold pool can spend the entire cache command budget connecting.
        # Warm gateway sockets concurrently under the original startup deadline.
        # Keep readiness and non-serving clients at one PING.
        probes = min(settings.redis_max_connections, settings.max_inflight_requests)
        checks = await resources.checks(redis_probes=probes if identity_only else 1)
        failed = [name for name, state in checks.items() if state != "up"]
        if failed:
            raise RuntimeError("Unavailable at startup: " + ", ".join(failed))
        yield resources


@asynccontextmanager
async def open_gateway(settings: Settings, resources: Resources) -> AsyncIterator[Gateway]:
    async with AsyncExitStack() as stack:
        providers: dict[str, Provider] = {
            "fake-chat": FakeProvider(settings.fake_latency_ms, settings.fake_failure)
        }

        async def http_client() -> httpx.AsyncClient:
            return await stack.enter_async_context(
                httpx.AsyncClient(
                    transport=ProviderTransport(settings.provider_concurrency),
                    timeout=settings.provider_timeout_seconds,
                    trust_env=False,
                )
            )

        if settings.cacherelay_openai_api_key is not None:
            providers["openai-chat"] = OpenAIProvider(
                await http_client(), settings.cacherelay_openai_api_key, settings.openai_model
            )
        if settings.ollama_model is not None:
            providers["ollama-chat"] = OllamaProvider(
                await http_client(), settings.ollama_model, settings.ollama_host
            )
        metrics = Metrics()

        async def measure_lag() -> None:
            loop = asyncio.get_running_loop()
            while True:
                target = loop.time() + 0.1
                await asyncio.sleep(0.1)
                metrics.loop_lag.observe(max(0, loop.time() - target))

        async def stop_sampler(task: asyncio.Task[None]) -> None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        stack.push_async_callback(stop_sampler, asyncio.create_task(measure_lag()))
        exact = ExactCache(resources.redis, settings, metrics)
        semantic = None
        if settings.semantic_model_dir and APPROVED:
            model = LocalEmbedding(Path(settings.semantic_model_dir))
            candidate = SemanticCache(exact, model, settings.embedding_timeout_seconds)
            try:
                async with asyncio.timeout(60):
                    await model.start()
                    await candidate.initialize()
                stack.callback(model.close)
                semantic = candidate
            except Exception:
                metrics.cache_errors.labels("semantic_startup").inc()
            finally:
                if semantic is None:
                    model.close()
        provider = tracing.configure(settings)
        if provider:
            stack.push_async_callback(tracing.shutdown, provider)
        # One writer and one report reader. A blocked FK check or a slow
        # history scan must never borrow the last authentication connection.
        usage_engine = create_engine(
            settings.model_copy(update={"db_pool_size": 2, "db_max_overflow": 0})
        )
        stack.push_async_callback(usage_engine.dispose)
        repository = Repository(async_sessionmaker(usage_engine, expire_on_commit=False), metrics)
        writer = Writer(
            repository.persist,
            metrics,
            settings.usage_queue_size,
            persist_batch=repository.persist_batch,
        )
        stack.push_async_callback(writer.close)
        yield Gateway(
            settings,
            Authenticator(resources.sessions, metrics),
            RateLimiter(resources.redis),
            providers,
            metrics,
            SingleFlight(exact, settings.cache_route_version, semantic),
            writer,
            repository,
            provider.get_tracer("cacherelay") if provider else None,
        )
