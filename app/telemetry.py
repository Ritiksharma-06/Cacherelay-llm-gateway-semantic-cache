import json
import logging
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from prometheus_client.metrics_core import Metric

from app.tracing import trace_id

logger = logging.getLogger("uvicorn.error.cacherelay")
request_context: ContextVar[str | None] = ContextVar("request_id", default=None)


def route_event(event: str, provider: str, model: str, **fields: object) -> None:
    log_info(
        json.dumps(
            {
                "request_id": request_context.get(),
                "trace_id": trace_id(),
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


def log_info(message: str) -> None:
    with suppress(Exception):
        logger.info(message)


class Instrument:
    """Isolate the client library, including creation of labelled children."""

    def __init__(self, metric: Counter | Gauge | Histogram | None):
        self.metric = metric

    def labels(self, *values: str) -> "Instrument":
        if self.metric is not None:
            with suppress(Exception):
                return Instrument(self.metric.labels(*values))
        return Instrument(None)

    def collect(self) -> Iterable[Metric]:
        return self.metric.collect() if self.metric else ()

    def inc(self, value: float = 1) -> None:
        if isinstance(self.metric, (Counter, Gauge)):
            with suppress(Exception):
                self.metric.inc(value)

    def set(self, value: float) -> None:
        if isinstance(self.metric, Gauge):
            with suppress(Exception):
                self.metric.set(value)

    def observe(self, value: float) -> None:
        if isinstance(self.metric, Histogram):
            with suppress(Exception):
                self.metric.observe(value)

    @contextmanager
    def time(self) -> Iterator[None]:
        start = perf_counter()
        try:
            yield
        finally:
            self.observe(perf_counter() - start)

    @contextmanager
    def track_inprogress(self) -> Iterator[None]:
        self.inc()
        try:
            yield
        finally:
            self.inc(-1)


class Metrics:
    """One registry per process. Labels come only from routes and server decisions."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        # Initialize numerator and denominator together, including idle replicas.
        self.successful_chats = Instrument(
            Counter(
                "cacherelay_successful_chats", "Successful chat requests", registry=self.registry
            )
        )
        self.successful_attempts = Instrument(
            Counter(
                "cacherelay_successful_chat_attempts",
                "Generation attempts on successful chat requests",
                registry=self.registry,
            )
        )

        def timer(name: str, description: str) -> Instrument:
            return Instrument(
                Histogram(
                    "cacherelay_" + name + "_seconds",
                    description,
                    buckets=LATENCY,
                    registry=self.registry,
                )
            )

        self.queue_residence = timer("accounting_queue", "Submission to writer dequeue")
        self.write_duration = timer(
            "accounting_transaction", "Insert through commit or failure after checkout"
        )
        self.write_checkout = timer(
            "accounting_checkout", "Writer database checkout including pre-ping"
        )
        self.auth_checkout = timer(
            "auth_checkout", "Authentication database checkout including pre-ping"
        )
        self.auth_duration = timer("auth", "Authentication including session cleanup")
        self.loop_lag = timer("event_loop_lag", "Delay beyond the 100 ms sampling interval")
        self.batch_size = Instrument(
            Histogram(
                "cacherelay_accounting_batch_size",
                "Bundles per write attempt",
                buckets=(1, 2, 4, 8, 16, 32),
                registry=self.registry,
            )
        )
        self.depth = Instrument(
            Gauge(
                "cacherelay_accounting_queue_depth",
                "Waiting request bundles",
                registry=self.registry,
            )
        )
        self.dropped = Instrument(
            Counter(
                "cacherelay_accounting_dropped",
                "Lost or unconfirmed request bundles",
                ["reason"],
                registry=self.registry,
            )
        )
        self.write_failures = Instrument(
            Counter(
                "cacherelay_accounting_failures", "Failed database writes", registry=self.registry
            )
        )
        self.persisted = Instrument(
            Counter(
                "cacherelay_accounting_persisted", "Acknowledged bundles", registry=self.registry
            )
        )
        self.tokens = Instrument(
            Counter(
                "cacherelay_tokens",
                "Reported tokens",
                ["kind", "direction"],
                registry=self.registry,
            )
        )
        self.cost = Instrument(
            Counter(
                "cacherelay_estimated_usd",
                "Known estimates in USD",
                ["kind"],
                registry=self.registry,
            )
        )
        self.unknown = Instrument(
            Counter(
                "cacherelay_unknown_cost",
                "Attempts without cost estimates",
                ["kind"],
                registry=self.registry,
            )
        )
        self.semantic = Instrument(
            Counter("cacherelay_semantic", "Semantic decisions", ["reason"], registry=self.registry)
        )
        self.embedding = Instrument(
            Counter(
                "cacherelay_embeddings", "Embedding outcomes", ["outcome"], registry=self.registry
            )
        )
        route = ["provider", "model"]
        self.failures = Instrument(
            Counter(
                "cacherelay_provider_failures",
                "Classified provider errors",
                [*route, "category"],
                registry=self.registry,
            )
        )
        self.retries = Instrument(
            Counter(
                "cacherelay_provider_retries",
                "Same-route retries",
                route,
                registry=self.registry,
            )
        )
        self.failovers = Instrument(
            Counter(
                "cacherelay_failovers",
                "Fallback calls by outcome",
                [*route, "outcome"],
                registry=self.registry,
            )
        )
        self.selections = Instrument(
            Counter(
                "cacherelay_selections",
                "Selected response route",
                [*route, "source"],
                registry=self.registry,
            )
        )
        self.breaker_state = Instrument(
            Gauge(
                "cacherelay_circuit_state",
                "Current breaker state (one-hot)",
                [*route, "state"],
                registry=self.registry,
            )
        )
        self.transitions = Instrument(
            Counter(
                "cacherelay_circuit_transitions",
                "Transitions into each state",
                [*route, "state"],
                registry=self.registry,
            )
        )
        self.rejected = Instrument(
            Counter(
                "cacherelay_circuit_rejected",
                "Calls denied by circuit",
                [*route, "state"],
                registry=self.registry,
            )
        )
        self.deadlines = Instrument(
            Counter(
                "cacherelay_deadline_exhausted",
                "Requests returning a timeout",
                ["route"],
                registry=self.registry,
            )
        )
        self.requests = Instrument(
            Counter(
                "cacherelay_requests",
                "API requests",
                ["route", "status", "cache"],
                registry=self.registry,
            )
        )
        self.duration = Instrument(
            Histogram(
                "cacherelay_request_duration_seconds",
                "Gateway latency",
                ["route"],
                buckets=LATENCY,
                registry=self.registry,
            )
        )
        self.inflight = Instrument(
            Gauge("cacherelay_inflight", "Active requests", registry=self.registry)
        )
        self.attempts = Instrument(
            Counter(
                "cacherelay_provider_calls",
                "Actual provider calls",
                ["provider"],
                registry=self.registry,
            )
        )
        self.provider_duration = Instrument(
            Histogram(
                "cacherelay_provider_duration_seconds",
                "Provider latency",
                ["provider", "outcome"],
                buckets=LATENCY,
                registry=self.registry,
            )
        )
        self.limited = Instrument(
            Counter(
                "cacherelay_rate_limited",
                "Requests denied by Redis",
                registry=self.registry,
            )
        )
        self.cache_queue = Instrument(
            Histogram(
                "cacherelay_cache_read_queue_seconds",
                "Time waiting for a local cache read permit",
                buckets=LATENCY,
                registry=self.registry,
            )
        )
        self.cache_duration = Instrument(
            Histogram(
                "cacherelay_cache_duration_seconds",
                "Redis cache operation latency",
                ["operation"],
                buckets=LATENCY,
                registry=self.registry,
            )
        )
        self.cache_errors = Instrument(
            Counter(
                "cacherelay_cache_errors",
                "Redis cache command failures",
                ["operation"],
                registry=self.registry,
            )
        )
        self.cache_events = Instrument(
            Counter(
                "cacherelay_cache_events",
                "Cache lookup, validation and publication outcomes",
                ["event"],
                registry=self.registry,
            )
        )
        self.coordination = Instrument(
            Counter(
                "cacherelay_singleflight",
                "Lease and follower events",
                ["event"],
                registry=self.registry,
            )
        )
        self.wait = Instrument(
            Histogram(
                "cacherelay_singleflight_wait_seconds",
                "Follower wait until exit or takeover",
                buckets=LATENCY,
                registry=self.registry,
            )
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
        log_info(
            json.dumps(
                {
                    "request_id": request_id,
                    "trace_id": trace_id(),
                    "route": route,
                    "status": status,
                    "deadline_exhausted": status == 504,
                    "latency_ms": round(elapsed * 1000, 3),
                    "cache": cache,
                }
            )
        )
