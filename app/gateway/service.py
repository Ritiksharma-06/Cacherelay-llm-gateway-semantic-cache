import asyncio
import json
import time
from collections.abc import Mapping
from uuid import uuid4

from app.api.schemas import ChatRequest, Completion, Model, ModelList
from app.cache.exact import CacheUnavailable
from app.cache.identity import eligible
from app.coordination.limiter import RateLimiter
from app.coordination.singleflight import SingleFlight
from app.core.config import Settings
from app.core.deadline import remaining
from app.core.errors import GatewayError, deadline_exceeded, forbidden
from app.db.identity import Authenticator
from app.providers.base import Generation, Provider, ProviderRejected, ProviderUnavailable
from app.telemetry import CacheObservation, Metrics, logger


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
        self.slots = {
            provider.name: asyncio.Semaphore(settings.provider_concurrency)
            for provider in providers.values()
        }

    async def list_models(self, token: str, deadline: float) -> ModelList:
        remaining(deadline)
        identity = await self.auth.authenticate(token)
        remaining(deadline)
        await self.limiter.admit(identity)
        aliases = identity.allowed_models.intersection(self.providers)
        return ModelList(data=[Model(id=alias, created=self.created) for alias in sorted(aliases)])

    async def invalidate(self, token: str, alias: str | None, deadline: float) -> None:
        remaining(deadline)
        identity = await self.auth.authenticate(token)
        if identity.role != "admin" or (
            alias is not None
            and (alias not in identity.allowed_models or alias not in self.providers)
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
        provider = self.providers.get(request.model)
        if provider is None or request.model not in identity.allowed_models:
            raise forbidden()
        reuse = eligible(identity, request, mode)
        await self.limiter.admit(identity)
        remaining(deadline)

        if reuse:
            result, status = await self.flight.run(
                identity,
                request,
                provider,
                deadline,
                lambda: self._generate(provider, request, deadline),
                observation,
                semantic=mode == "semantic",
            )
        else:
            self.metrics.cache_events.labels("off" if mode == "off" else "ineligible").inc()
            result, status = await self._generate(provider, request, deadline), "BYPASS"
        completion = Completion(
            id=f"chatcmpl-{uuid4().hex}",
            created=int(time.time()),
            model=result.model,
            choices=result.choices,
            usage=result.usage,
        )
        return completion, provider.name, status

    async def _generate(
        self, provider: Provider, request: ChatRequest, deadline: float
    ) -> Generation:
        remaining(deadline)
        # Never queue behind a slow upstream. Checking and acquiring a free
        # asyncio semaphore does not yield control on this event loop.
        slots = self.slots[provider.name]
        if slots.locked():
            raise GatewayError(503, "provider_busy", "Provider capacity exhausted.")
        async with slots:
            start = time.perf_counter()
            provider_deadline = min(deadline, start + self.settings.provider_timeout_seconds)
            budget = remaining(provider_deadline)
            self.metrics.attempts.labels(provider.name).inc()
            outcome = "unavailable"
            try:
                async with asyncio.timeout(budget):
                    result = await provider.complete(request)
                    remaining(provider_deadline)
                outcome = "success"
            except asyncio.CancelledError:
                outcome = "timeout" if time.perf_counter() >= deadline else "cancelled"
                raise
            except TimeoutError:
                outcome = "timeout"
                raise deadline_exceeded() from None
            except ProviderRejected:
                outcome = "rejected"
                raise GatewayError(
                    400, "provider_rejected", "Provider rejected the request."
                ) from None
            except ProviderUnavailable:
                raise GatewayError(503, "provider_unavailable", "Provider unavailable.") from None
            finally:
                self.metrics.provider_duration.labels(provider.name, outcome).observe(
                    time.perf_counter() - start
                )

        return result
