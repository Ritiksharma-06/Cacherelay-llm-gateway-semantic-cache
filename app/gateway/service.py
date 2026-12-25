import asyncio
import json
import time
from collections.abc import Mapping
from uuid import uuid4

from opentelemetry.trace import Tracer

from app.api.schemas import ChatRequest, Completion, Model, ModelList
from app.cache.exact import CacheUnavailable
from app.cache.identity import eligible
from app.coordination.limiter import RateLimiter
from app.coordination.singleflight import Recheck, SingleFlight
from app.core.config import Settings
from app.core.deadline import remaining
from app.core.errors import GatewayError, forbidden
from app.db.identity import Authenticator, Identity
from app.providers.base import FallbackGeneration, Generation, Provider, matches_model
from app.routing.registry import Registry
from app.routing.router import Router
from app.telemetry import CacheObservation, Metrics, log_info, request_context, route_event
from app.tracing import span
from app.usage.events import identify, recording
from app.usage.store import Repository, Writer


class Gateway:
    def __init__(
        self,
        settings: Settings,
        auth: Authenticator,
        limiter: RateLimiter,
        providers: Mapping[str, Provider],
        metrics: Metrics,
        flight: SingleFlight,
        writer: Writer | None = None,
        repository: Repository | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self.settings = settings
        self.writer = writer
        self.repository = repository
        self.tracer = tracer
        self.auth = auth
        self.limiter = limiter
        self.providers = providers
        self.metrics = metrics
        self.flight = flight
        self.created = int(time.time())
        self.requests = asyncio.Semaphore(settings.max_inflight_requests)
        self.registry = Registry(providers, settings.model_routes)
        self.router = Router(providers.values(), settings, metrics)

    async def authenticate(self, token: str) -> Identity:
        with span("auth.authenticate"), self.metrics.auth_duration.time():
            identity = await self.auth.authenticate(token)
        identify(identity)
        return identity

    async def admit(self, identity: Identity) -> None:
        with span("admission"):
            await self.limiter.admit(identity)

    async def list_models(self, token: str, deadline: float) -> ModelList:
        remaining(deadline)
        identity = await self.authenticate(token)
        remaining(deadline)
        await self.admit(identity)
        aliases = [
            alias
            for alias in self.registry.rules
            if self.registry.authorized(alias, identity.allowed_models)
        ]
        return ModelList(data=[Model(id=alias, created=self.created) for alias in sorted(aliases)])

    async def invalidate(self, token: str, alias: str | None, deadline: float) -> None:
        remaining(deadline)
        identity = await self.authenticate(token)
        if identity.role != "admin" or (
            alias is not None and not self.registry.authorized(alias, identity.allowed_models)
        ):
            raise forbidden()
        remaining(deadline)
        await self.admit(identity)
        remaining(deadline)
        acknowledged = False
        try:
            await self.flight.cache.invalidate(identity.tenant_id, alias, deadline)
            acknowledged = True
        except CacheUnavailable:
            raise GatewayError(503, "cache_unavailable", "Invalidation unavailable.") from None
        finally:
            log_info(
                json.dumps(
                    {
                        "event": "cache_invalidation",
                        "request_id": request_context.get(),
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
        identity = await self.authenticate(token)
        remaining(deadline)
        routes = self.registry.resolve(request, identity.allowed_models)
        if recorder := recording.get():
            recorder.event.route_alias = request.model
        provider = routes[0]
        reuse = eligible(identity, request, mode)
        await self.admit(identity)
        remaining(deadline)

        async def generate(work_deadline: float, recheck: Recheck | None) -> Generation:
            with span("provider.route"):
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
        if recorder:
            recorder.event.provider = selected
            recorder.event.model = actual
        route_event(
            "response_selected",
            selected,
            model,
            alias=request.model,
            actual_model=actual,
            source=source,
        )
        return completion, selected, status
