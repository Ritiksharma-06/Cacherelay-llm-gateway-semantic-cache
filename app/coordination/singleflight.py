"""Best-effort duplicate suppression. The gateway bounds total waiters per process."""

import asyncio
import random
from collections.abc import Awaitable, Callable
from contextlib import suppress
from secrets import token_hex
from time import perf_counter

from app.api.schemas import ChatRequest
from app.cache.exact import (
    CacheUnavailable,
    CoordinationTimeout,
    ExactCache,
    GenerationChanged,
    LeaseLost,
)
from app.cache.identity import CacheKey, cache_key
from app.cache.semantic import Context, Evidence, SemanticCache
from app.core.deadline import deadline_timeout, remaining
from app.core.errors import GatewayError
from app.db.identity import Identity
from app.providers.base import FallbackGeneration, Generation, Provider
from app.telemetry import CacheObservation
from app.tracing import span

type Recheck = Callable[[], Awaitable[None]]
type Generate = Callable[[float, Recheck | None], Awaitable[Generation]]
MAX_ACQUISITIONS = 3
MAX_POLLS = 1200


def _work_deadline(deadline: float) -> float:
    # Reserve part of the original budget for compare-and-delete, even if
    # acquisition or generation times out. Never extend the request deadline.
    return deadline - min(0.1, remaining(deadline) / 5)


class SingleFlight:
    def __init__(
        self, cache: ExactCache, route_version: int, semantic: SemanticCache | None = None
    ) -> None:
        self.cache = cache
        self.semantic = semantic
        self.route_version = route_version
        self.metrics = cache.metrics
        # Per-replica signals only. Never share responses or authorization.
        self._pollers: dict[str, asyncio.Event] = {}
        self._bypassing: set[str] = set()

    async def run(
        self,
        identity: Identity,
        request: ChatRequest,
        provider: Provider,
        deadline: float,
        generate: Generate,
        observation: CacheObservation | None = None,
        *,
        semantic: bool = False,
    ) -> tuple[Generation, str]:
        observation = observation or CacheObservation()
        context = Context(identity, request, provider, self.route_version) if semantic else None
        # Only restart before upstream execution. A failed publication must
        # never turn into a second provider call for this request.
        key: CacheKey | None = None
        for attempt in range(2):
            try:
                epochs = await self.cache.snapshot(identity.tenant_id, request.model, deadline)
                key = cache_key(identity, request, provider, self.route_version, epochs)
                return await self._elect(key, deadline, generate, observation, context)
            except GenerationChanged:
                self.metrics.coordination.labels("invalidated").inc()
                if attempt:
                    raise self._uncertain() from None
            except CoordinationTimeout as exc:
                # A lost SET reply could also be an NX rejection. Token cleanup
                # has already run. Recheck for the winner before bypassing.
                if remaining(deadline) <= self.cache.timeout:
                    raise TimeoutError from None
                if attempt:
                    # A lost snapshot gives us no reliable key. Recover the
                    # current epochs once for a read only, never a third election.
                    if exc.operation == "snapshot":
                        try:
                            epochs = await self.cache.snapshot(
                                identity.tenant_id, request.model, deadline
                            )
                        except CacheUnavailable:
                            raise self._uncertain() from None
                        key = cache_key(identity, request, provider, self.route_version, epochs)
                    if key is None:
                        raise self._uncertain() from None
                    winner = await self._last_read(key, deadline)
                    if winner is not None:
                        if observation.status == "BYPASS":
                            self.metrics.cache_events.labels("lookup_hit").inc()
                            return winner, "EXACT_HIT"
                        return winner, "COALESCED"
                    break
                retry = "acquire_recheck" if exc.operation == "acquire" else "read_retry"
                self.metrics.coordination.labels(retry).inc()
                await asyncio.sleep(min(random.uniform(0.005, 0.025), remaining(deadline)))
            except CacheUnavailable:
                if attempt:
                    raise self._uncertain() from None
                break
        remaining(deadline)
        observation.status = "BYPASS"
        self.metrics.cache_events.labels("degraded").inc()
        # With Redis unavailable, bound duplicate work without serving an
        # unvalidated response to another caller. The provider cap still applies.
        scope = cache_key(identity, request, provider, self.route_version, ("", "")).fingerprint
        if scope in self._bypassing:
            self.metrics.coordination.labels("bypass_busy").inc()
            raise GatewayError(503, "coordination_busy", "Cache coordination unavailable.")
        self._bypassing.add(scope)
        try:
            return await generate(deadline, None), "BYPASS"
        finally:
            self._bypassing.remove(scope)

    def _uncertain(self) -> GatewayError:
        self.metrics.coordination.labels("uncertain").inc()
        return GatewayError(503, "coordination_busy", "Cache coordination exhausted.")

    async def _last_read(self, key: CacheKey, deadline: float) -> Generation | None:
        # A timed-out follower may have missed publication. Join a local
        # poller if present, then validate once without restarting election.
        current = self._pollers.get(key.fingerprint)
        if current is not None:
            async with asyncio.timeout(remaining(deadline)):
                with span("singleflight.wait"):
                    await current.wait()
        try:
            result, lease_ms = await self.cache.lookup(key, deadline)
        except (CacheUnavailable, GenerationChanged):
            raise self._uncertain() from None
        if result is not None:
            self.metrics.coordination.labels("recovered_publication").inc()
        elif lease_ms != -2:
            # The restart budget is spent and a live owner is confirmed.
            raise GatewayError(503, "coordination_busy", "Cache coordination exhausted.")
        return result

    async def _elect(
        self,
        key: CacheKey,
        deadline: float,
        generate: Generate,
        observation: CacheObservation,
        context: Context | None,
    ) -> tuple[Generation, str]:
        attempts = 0
        waiting = None
        signal = None
        evidence = None
        try:
            for poll in range(MAX_POLLS):
                remaining(deadline)
                result, lease_ms = await self.cache.lookup(key, deadline)
                if observation.status == "BYPASS":
                    observation.status = "MISS" if result is None else "EXACT_HIT"
                    self.metrics.cache_events.labels(
                        "lookup_miss" if result is None else "lookup_hit"
                    ).inc()
                if result is not None:
                    # A snapshot restart resets poll but preserves the first lookup.
                    return result, "COALESCED" if observation.status == "MISS" else "EXACT_HIT"
                if lease_ms == -1:  # A lease without expiry cannot recover.
                    raise CacheUnavailable
                if poll == 0 and context is not None:
                    if self.semantic is None:
                        self.metrics.semantic.labels("disabled").inc()
                    else:
                        hit, evidence = await self.semantic.lookup(context, key, deadline)
                        if hit is not None:
                            return hit, "SEMANTIC_HIT"
                if signal is None:
                    current = self._pollers.get(key.fingerprint)
                    if current is not None:
                        if waiting is None:
                            waiting = perf_counter()
                            self.metrics.coordination.labels("local_follower").inc()
                        async with asyncio.timeout(remaining(deadline)):
                            with span("singleflight.wait"):
                                await current.wait()
                        # Spread rechecks across the bounded Redis pool. Always
                        # validate epochs and TTL again after a local wakeup.
                        await asyncio.sleep(min(random.uniform(0, 0.025), remaining(deadline)))
                        continue
                    signal = asyncio.Event()
                    self._pollers[key.fingerprint] = signal
                if lease_ms == -2:
                    if attempts >= MAX_ACQUISITIONS:
                        break
                    attempts += 1
                    token = token_hex(32)
                    work = _work_deadline(deadline)
                    # SET can reach Redis before its reply reaches us. Only a
                    # definitive NX rejection proves we have nothing to release.
                    may_own = True
                    try:
                        with span("singleflight.acquire"):
                            may_own = await self.cache.acquire(key, token, work)
                        if may_own:
                            if waiting is not None:
                                self.metrics.wait.observe(perf_counter() - waiting)
                                waiting = None
                            event = "takeover" if poll else "leader"
                            self.metrics.coordination.labels(event).inc()
                            return await self._lead(key, token, work, generate, evidence)
                    except LeaseLost:
                        # Rejoin the bounded poll loop. A successor may already
                        # be generating for this fingerprint.
                        self.metrics.coordination.labels("lost_before_generation").inc()
                    finally:
                        if may_own:
                            with suppress(CacheUnavailable):
                                await self.cache.release(key, token, deadline)
                if waiting is None:
                    waiting = perf_counter()
                    self.metrics.coordination.labels("follower").inc()
                delay = random.uniform(0.04, 0.10)
                if lease_ms > 0:
                    delay = min(delay, lease_ms / 1000 + random.uniform(0.001, 0.01))
                with span("singleflight.wait"):
                    await asyncio.sleep(min(delay, remaining(deadline)))
            raise GatewayError(503, "coordination_busy", "Cache coordination exhausted.")
        finally:
            if signal is not None:
                del self._pollers[key.fingerprint]
                signal.set()
            if waiting is not None:
                self.metrics.wait.observe(perf_counter() - waiting)

    async def _lead(
        self,
        key: CacheKey,
        token: str,
        deadline: float,
        generate: Generate,
        evidence: Evidence | None,
    ) -> tuple[Generation, str]:
        # A previous owner may have published and released between our
        # miss and SET NX. Check again before consuming a provider slot.
        hit, _ = await self.cache.lookup(key, deadline, owner=token)
        if hit is not None:
            self.metrics.coordination.labels("double_check_hit").inc()
            return hit, "COALESCED"

        async def recheck() -> None:
            # A retry delay can outlive ownership or an invalidation. Once an
            # attempt has run, never restart election with a fresh attempt budget.
            try:
                cached, _ = await self.cache.lookup(key, deadline, owner=token)
                if cached is None:
                    return
            except (CacheUnavailable, GenerationChanged, LeaseLost):
                pass
            self.metrics.coordination.labels("retry_blocked").inc()
            raise GatewayError(503, "coordination_busy", "Cache coordination unavailable.")

        async with deadline_timeout(deadline):
            result = await generate(deadline, recheck)
            # Deliver pending cancellation before dispatching an atomic write.
            await asyncio.sleep(0)
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                raise asyncio.CancelledError
            remaining(deadline)
        if isinstance(result, FallbackGeneration):
            self.metrics.cache_events.labels("fallback_skipped").inc()
            return result, "MISS"
        with suppress(CacheUnavailable):
            stored = await self.cache.publish(key, token, result, deadline)
            if stored and self.semantic is not None and evidence is not None:
                await self.semantic.publish(key, token, evidence, deadline)
        return result, "MISS"
