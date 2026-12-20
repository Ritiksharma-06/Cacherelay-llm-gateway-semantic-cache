import asyncio
import json
import time
from collections.abc import Mapping
from uuid import uuid4

from app.api.schemas import ChatRequest, Completion, Model, ModelList
from app.cache.exact import CacheUnavailable
from app.cache.identity import eligible
from app.coordination.limiter import RateLimiter
from app.coordination.singleflight import Recheck, SingleFlight
from app.core.config import Settings
from app.core.deadline import remaining
from app.core.errors import GatewayError, forbidden
from app.db.identity import Authenticator
from app.providers.base import FallbackGeneration, Generation, Provider, matches_model
from app.routing.registry import Registry
from app.routing.router import Router
from app.telemetry import CacheObservation, Metrics, logger, route_event


class Gateway:
    def __init__(
        self,
        settings: Settings,
        auth: Authenticator,
        limiter: RateLimiter,
        providers: Mapping[str, Provider],
        metrics: Metrics,
        flight: SingleFlight,
    ) -> None:
        self.settings = settings
        self.auth = auth
        self.limiter = limiter
        self.providers = providers
        self.metrics = metrics
        self.flight = flight
        self.created = int(time.time())
        self.requests = asyncio.Semaphore(settings.max_inflight_requests)
        self.registry = Registry(providers, settings.model_routes)
        self.router = Router(providers.values(), settings, metrics)

    async def list_models(self, token: str, deadline: float) -> ModelList:
        remaining(deadline)
        identity = await self.auth.authenticate(token)
        remaining(deadline)
        await self.limiter.admit(identity)
        aliases = [
            alias
            for alias in self.registry.rules
            if self.registry.authorized(alias, identity.allowed_models)
        ]
        return ModelList(data=[Model(id=alias, created=self.created) for alias in sorted(aliases)])

    async def invalidate(self, token: str, alias: str | None, deadline: float) -> None:
        remaining(deadline)
        identity = await self.auth.authenticate(token)
        if identity.role != "admin" or (
            alias is not None and not self.registry.authorized(alias, identity.allowed_models)
        ):
            raise forbidden()
        remaining(deadline)
        await self.limiter.admit(identity)
        remaining(deadline)
        acknowledged = False
        try:
            await self.flight.cache.invalidate(identity.tenant_id, alias, deadline)
            acknowledged = True
        except CacheUnavailable:
            raise GatewayError(503, "cache_unavailable", "Invalidation unavailable.") from None
        finally:
            logger.info(
                json.dumps(
                    {
                        "event": "cache_invalidation",
                        "tenant_id": identity.tenant_id.hex,
                        "actor_id": identity.key_id.hex,
                        "model": alias,
                        "acknowledged": acknowledged,
                    }
                )
            )

    async def chat(
        self,
        token: str,
        request: ChatRequest,
        deadline: float,
        mode: str = "off",
        observation: CacheObservation | None = None,
    ) -> tuple[Completion, str, str]:
        remaining(deadline)
        identity = await self.auth.authenticate(token)
        remaining(deadline)
        routes = self.registry.resolve(request, identity.allowed_models)
        provider = routes[0]
        reuse = eligible(identity, request, mode)
        await self.limiter.admit(identity)
        remaining(deadline)

        async def generate(work_deadline: float, recheck: Recheck | None) -> Generation:
            return await self.router.generate(
                routes, request, work_deadline, self.settings.provider_timeout_seconds, recheck
            )

        if reuse:
            result, status = await self.flight.run(
                identity,
                request,
                provider,
                deadline,
                generate,
                observation,
                semantic=mode == "semantic",
            )
        else:
            self.metrics.cache_events.labels("off" if mode == "off" else "ineligible").inc()
            result, status = await generate(deadline, None), "BYPASS"
        completion = Completion(
            id=f"chatcmpl-{uuid4().hex}",
            created=int(time.time()),
            model=result.model,
            choices=result.choices,
            usage=result.usage,
        )
        selected, model = provider.name, provider.model
        source = "primary" if status in {"MISS", "BYPASS"} else "cache"
        if isinstance(result, FallbackGeneration):
            source = "fallback"
            selected, model = result.provider, result.configured_model
        self.metrics.selections.labels(selected, model, source).inc()
        # Never accept arbitrary upstream data as log fields or metric labels.
        actual = result.model if matches_model(selected, model, result.model) else "unrecognized"
        route_event(
            "response_selected",
            selected,
            model,
            alias=request.model,
            actual_model=actual,
            source=source,
        )
        return completion, selected, status
