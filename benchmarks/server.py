"""Host-only processes with the production gateway and a publish-only control."""

import asyncio
import multiprocessing
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from secrets import token_hex
from typing import Any

import uvicorn
from fastapi import FastAPI
from prometheus_client import Gauge
from pydantic import SecretStr
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource
from sqlalchemy import event

from app.api import gateway, health
from app.cache.exact import CacheUnavailable, GenerationChanged
from app.cache.identity import CacheKey
from app.cache.semantic import Context
from app.coordination.singleflight import Generate, SingleFlight
from app.core.config import Price, Settings
from app.core.lifespan import open_gateway, open_resources
from app.providers.base import FallbackGeneration, Generation
from app.telemetry import CacheObservation

DB = "postgresql+asyncpg://cacherelay:local-only@127.0.0.1:25432/cacherelay_test"
REDIS = "redis://127.0.0.1:26379/0"
PRICES = {"generation/fake/fake-v1": Price(version="sim-v1", input=1, output=3)}


class ExactOnly(SingleFlight):
    """Never wait or elect for generation. Still fence publication with the real lease."""

    async def _elect(
        self,
        key: CacheKey,
        deadline: float,
        generate: Generate,
        observation: CacheObservation,
        context: Context | None,
    ) -> tuple[Generation, str]:
        hit, _ = await self.cache.lookup(key, deadline)
        if hit is not None:
            self.metrics.cache_events.labels("lookup_hit").inc()
            return hit, "EXACT_HIT"
        observation.status = "MISS"
        self.metrics.cache_events.labels("lookup_miss").inc()
        result = await generate(deadline, None)
        if not isinstance(result, FallbackGeneration):
            # Never restart generation on publication failure or invalidation.
            token = token_hex(32)
            with suppress(CacheUnavailable, GenerationChanged):
                try:
                    if await self.cache.acquire(key, token, deadline):
                        await self.cache.publish(key, token, result, deadline)
                finally:
                    await self.cache.release(key, token, deadline)
        return result, "MISS"


def settings(variant: str, latency: int) -> Settings:
    # Ignore ambient provider configuration, credentials and .env.
    model = os.environ.get("FAQ_EVAL_MODEL") if variant == "D" else None

    class Isolated(Settings):
        @classmethod
        def settings_customise_sources(
            cls,
            settings_cls: type[BaseSettings],
            init_settings: PydanticBaseSettingsSource,
            env_settings: PydanticBaseSettingsSource,
            dotenv_settings: PydanticBaseSettingsSource,
            file_secret_settings: PydanticBaseSettingsSource,
        ) -> tuple[PydanticBaseSettingsSource, ...]:
            return (init_settings,)

    return Isolated(
        database_url=SecretStr(DB),
        redis_url=SecretStr(REDIS),
        usage_prices=PRICES,
        fake_latency_ms=latency,
        provider_concurrency=128,
        max_inflight_requests=128,
        semantic_model_dir=model,
        model_routes={},
        ollama_model=None,
        cacherelay_openai_api_key=None,
        trace_endpoint=None,
        metrics_token=None,
    )


def serve(port: int, variant: str, latency: int, stop: Any, profile: str | None) -> None:
    config = settings(variant, latency)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with (
            open_resources(config, identity_only=True) as resources,
            open_gateway(config, resources) as service,
        ):
            if variant == "B":
                service.flight = ExactOnly(service.flight.cache, config.cache_route_version)
            if variant == "D" and service.flight.semantic is None:
                raise RuntimeError("Reviewed local semantic adapter unavailable")
            app.state.gateway = service
            app.state.resources = resources
            registry = service.metrics.registry
            pool = Gauge("bench_auth_connections", "Checked out", registry=registry)
            event.listen(resources.engine.sync_engine, "checkout", lambda *_: pool.inc())
            event.listen(resources.engine.sync_engine, "checkin", lambda *_: pool.dec())

            async def monitor() -> None:
                parent = multiprocessing.parent_process()
                while not await asyncio.to_thread(stop.wait, 1):
                    if parent and not parent.is_alive():
                        break
                server.should_exit = True

            task = asyncio.create_task(monitor())
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(lifespan=lifespan)
    for router in (health.router, gateway.router, gateway.internal):
        app.include_router(router)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="info")
    )
    if profile:
        import cProfile

        with cProfile.Profile() as profiler:
            server.run()
        profiler.dump_stats(str(Path(profile)))
    else:
        server.run()
