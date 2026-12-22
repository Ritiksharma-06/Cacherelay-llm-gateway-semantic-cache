"""The only retry budget. Each adapter call sends at most one generation request."""

import asyncio
import random
import time
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime

from app.api.schemas import ChatRequest
from app.core.config import Settings
from app.core.deadline import deadline_timeout, enclosing_timeout_expired, remaining
from app.core.errors import GatewayError, deadline_exceeded
from app.providers.base import (
    Failure,
    FallbackGeneration,
    Generation,
    Provider,
    ProviderUnavailable,
    matches_model,
)
from app.routing.breaker import CircuitBreaker, State
from app.telemetry import Metrics, route_event
from app.tracing import span
from app.usage.events import capture, recording


class Router:
    def __init__(self, providers: Iterable[Provider], settings: Settings, metrics: Metrics) -> None:
        self.metrics = metrics
        self.max_attempts = settings.provider_max_attempts
        self.slots: dict[str, asyncio.Semaphore] = {}
        self.breakers: dict[tuple[str, str], CircuitBreaker] = {}
        for provider in providers:
            self.slots[provider.name] = asyncio.Semaphore(settings.provider_concurrency)
            route = (provider.name, provider.model)
            self.breakers[route] = CircuitBreaker(
                *route, settings.breaker_threshold, settings.breaker_cooldown_seconds, metrics
            )

    async def generate(
        self,
        routes: tuple[Provider, ...],
        request: ChatRequest,
        deadline: float,
        provider_timeout: float,
        recheck: Callable[[], Awaitable[None]] | None = None,
    ) -> Generation:
        attempts = 0
        busy = False
        for index, provider in enumerate(routes):
            route = (provider.name, provider.model)
            breaker = self.breakers[route]
            slots = self.slots[provider.name]
            retry = False
            while attempts < self.max_attempts:
                remaining(deadline)
                if attempts:
                    # Immediate failover and zero jitter may otherwise never yield.
                    await asyncio.sleep(0)
                    if recheck is not None:
                        await recheck()
                    remaining(deadline)
                task = asyncio.current_task()
                if task is not None and task.cancelling():
                    raise asyncio.CancelledError
                # Neither this check nor acquisition of a free permit yields control.
                if slots.locked():
                    busy = True
                    break
                async with slots:
                    epoch = breaker.enter()
                    if epoch is None:
                        break
                    attempts += 1
                    try:
                        result = await self._attempt(
                            provider,
                            request,
                            min(deadline, time.perf_counter() + provider_timeout),
                            breaker,
                            epoch,
                            attempts,
                            retry,
                            index > 0,
                        )
                    except ProviderUnavailable as error:
                        remaining(deadline)
                        if error.category == Failure.TIMEOUT:
                            raise deadline_exceeded() from None
                        if error.category == Failure.INVALID:
                            raise GatewayError(
                                400, "provider_rejected", "Provider rejected the request."
                            ) from None
                        if error.category == Failure.UNAVAILABLE:
                            # Known unavailable before dispatch. Skip to another
                            # approved destination without retrying this one.
                            break
                        if not error.category.retryable:
                            raise GatewayError(
                                503, "provider_unavailable", "Provider unavailable."
                            ) from None
                        retry_after = error.retry_after or 0.0
                    else:
                        if index:
                            return FallbackGeneration(
                                model=result.model,
                                choices=result.choices,
                                usage=result.usage,
                                provider=provider.name,
                                configured_model=provider.model,
                            )
                        return result

                # Prefer the next approved destination. Retry only the final route.
                if (
                    index + 1 < len(routes)
                    or attempts >= self.max_attempts
                    or breaker.state != State.CLOSED
                ):
                    break
                delay = max(retry_after, random.uniform(0.0, 0.05 * 2 ** (attempts - 1)))
                if delay >= remaining(deadline):
                    raise deadline_exceeded()
                route_event("retry_scheduled", *route, delay_seconds=delay)
                # asyncio timers can wake slightly early. Respect the monotonic floor.
                with span("provider.backoff"):
                    resume = time.perf_counter() + delay
                    while (wait := resume - time.perf_counter()) > 0:  # noqa: ASYNC110
                        await asyncio.sleep(min(wait, remaining(deadline)))
                retry = True
        if busy and not attempts:
            raise GatewayError(503, "provider_busy", "Provider capacity exhausted.")
        raise GatewayError(503, "provider_unavailable", "Provider unavailable.")

    async def _attempt(
        self,
        provider: Provider,
        request: ChatRequest,
        deadline: float,
        breaker: CircuitBreaker,
        epoch: int,
        attempt: int,
        retry: bool,
        fallback: bool,
    ) -> Generation:
        start = time.perf_counter()
        route = (provider.name, provider.model)
        started_at = datetime.now(UTC)
        dispatched = False
        result: Generation | None = None
        outcome = "cancelled"
        health: bool | None = None
        try:
            async with deadline_timeout(deadline):
                self.metrics.attempts.labels(provider.name).inc()
                if retry:
                    self.metrics.retries.labels(*route).inc()
                try:
                    with span(
                        "provider.attempt",
                        provider=provider.name,
                        attempt=attempt,
                        retry=retry,
                        fallback=fallback,
                    ):
                        if counter := recording.get():
                            counter.generation_calls += 1
                        dispatched = True
                        result = await provider.complete(request)
                except ProviderUnavailable:
                    # A ready failure can also beat the timeout callback.
                    remaining(deadline)
                    raise
                remaining(deadline)
            outcome = "success"
            health = True
            return result
        except ProviderUnavailable as exc:
            outcome = exc.category.value
            if exc.category not in {Failure.AUTH, Failure.INVALID}:
                health = False
            self.metrics.failures.labels(*route, outcome).inc()
            raise
        except asyncio.CancelledError:
            # The enclosing HTTP or leader budget may fire before this timer.
            # Preserve cancellation so the enclosing timeout owns the response.
            if enclosing_timeout_expired():
                outcome = Failure.TIMEOUT.value
                health = False
                self.metrics.failures.labels(*route, outcome).inc()
            raise
        except TimeoutError:
            outcome = Failure.TIMEOUT.value
            health = False
            self.metrics.failures.labels(*route, outcome).inc()
            raise deadline_exceeded() from None
        except Exception:
            outcome = "error"
            self.metrics.failures.labels(*route, outcome).inc()
            raise
        finally:
            with capture() as recorder:
                if dispatched and recorder:
                    usage = result.usage if result else None
                    partial = result._partial_tokens if result else (None, None)
                    model = (
                        result.model
                        if result and matches_model(*route, result.model)
                        else provider.model
                    )
                    recorder.attempt(
                        "generation",
                        provider.name,
                        model,
                        outcome,
                        started_at,
                        start,
                        usage.prompt_tokens if usage else partial[0],
                        usage.completion_tokens if usage else partial[1],
                        retry=retry,
                        fallback=fallback,
                    )
            breaker.finish(epoch, health)
            elapsed = time.perf_counter() - start
            self.metrics.provider_duration.labels(provider.name, outcome).observe(elapsed)
            if fallback:
                self.metrics.failovers.labels(*route, outcome).inc()
            route_event(
                "provider_attempt",
                *route,
                attempt=attempt,
                retry=retry,
                fallback=fallback,
                outcome=outcome,
                latency_ms=round(elapsed * 1000, 3),
            )
