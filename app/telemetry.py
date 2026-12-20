import json
import logging
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

logger = logging.getLogger("uvicorn.error.cacherelay")
request_context: ContextVar[str | None] = ContextVar("request_id", default=None)


def route_event(event: str, provider: str, model: str, **fields: object) -> None:
    logger.info(
        json.dumps(
            {
                "request_id": request_context.get(),
                "event": event,
                "provider": provider,
                "model": model,
                **fields,
            }
        )
    )


LATENCY = (0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 25, 30, 60)


@dataclass(slots=True)
class CacheObservation:
    """Request-local outcome retained when generation raises or is cancelled."""

    status: str = "BYPASS"


class Metrics:
    """One registry per process. Labels come only from routes and server decisions."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        route = ["provider", "model"]
        self.failures = Counter(
            "cacherelay_provider_failures",
            "Classified provider errors",
            [*route, "category"],
            registry=self.registry,
        )
        self.retries = Counter(
            "cacherelay_provider_retries",
            "Same-route retries",
            route,
            registry=self.registry,
        )
        self.failovers = Counter(
            "cacherelay_failovers",
            "Fallback calls by outcome",
            [*route, "outcome"],
            registry=self.registry,
        )
        self.selections = Counter(
            "cacherelay_selections",
            "Selected response route",
            [*route, "source"],
            registry=self.registry,
        )
        self.breaker_state = Gauge(
            "cacherelay_circuit_state",
            "Current breaker state (one-hot)",
            [*route, "state"],
            registry=self.registry,
        )
        self.transitions = Counter(
            "cacherelay_circuit_transitions",
            "Transitions into each state",
            [*route, "state"],
            registry=self.registry,
        )
        self.rejected = Counter(
            "cacherelay_circuit_rejected",
            "Calls denied by circuit",
            [*route, "state"],
            registry=self.registry,
        )
        self.deadlines = Counter(
            "cacherelay_deadline_exhausted",
            "Requests returning a timeout",
            ["route"],
            registry=self.registry,
        )
        self.requests = Counter(
            "cacherelay_requests",
            "API requests",
            ["route", "status", "cache"],
            registry=self.registry,
        )
        self.duration = Histogram(
            "cacherelay_request_duration_seconds",
            "Gateway latency",
            ["route"],
            buckets=LATENCY,
            registry=self.registry,
        )
        self.inflight = Gauge("cacherelay_inflight", "Active requests", registry=self.registry)
        self.attempts = Counter(
            "cacherelay_provider_calls",
            "Actual provider calls",
            ["provider"],
            registry=self.registry,
        )
        self.provider_duration = Histogram(
            "cacherelay_provider_duration_seconds",
            "Provider latency",
            ["provider", "outcome"],
            buckets=LATENCY,
            registry=self.registry,
        )
        self.limited = Counter(
            "cacherelay_rate_limited",
            "Requests denied by Redis",
            registry=self.registry,
        )
        self.cache_queue = Histogram(
            "cacherelay_cache_read_queue_seconds",
            "Time waiting for a local cache read permit",
            buckets=LATENCY,
            registry=self.registry,
        )
        self.cache_duration = Histogram(
            "cacherelay_cache_duration_seconds",
            "Redis cache operation latency",
            ["operation"],
            buckets=LATENCY,
            registry=self.registry,
        )
        self.cache_errors = Counter(
            "cacherelay_cache_errors",
            "Redis cache command failures",
            ["operation"],
            registry=self.registry,
        )
        self.cache_events = Counter(
            "cacherelay_cache_events",
            "Cache lookup, validation and publication outcomes",
            ["event"],
            registry=self.registry,
        )
        self.coordination = Counter(
            "cacherelay_singleflight",
            "Lease and follower events",
            ["event"],
            registry=self.registry,
        )
        self.wait = Histogram(
            "cacherelay_singleflight_wait_seconds",
            "Follower wait until exit or takeover",
            buckets=LATENCY,
            registry=self.registry,
        )

    def record(
        self, request_id: str, route: str, status: int, start: float, cache: str = "BYPASS"
    ) -> None:
        elapsed = perf_counter() - start
        self.requests.labels(route, str(status), cache).inc()
        self.duration.labels(route).observe(elapsed)
        if status == 429:
            self.limited.inc()
        if status == 504:
            self.deadlines.labels(route).inc()
        logger.info(
            json.dumps(
                {
                    "request_id": request_id,
                    "route": route,
                    "status": status,
                    "deadline_exhausted": status == 504,
                    "latency_ms": round(elapsed * 1000, 3),
                    "cache": cache,
                }
            )
        )
