import json
import logging
from time import perf_counter

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

logger = logging.getLogger("uvicorn.error.cacherelay")
LATENCY = (0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 25, 30, 60)


class Metrics:
    """One registry per process. Labels come only from routes and server decisions."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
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

    def record(self, request_id: str, route: str, status: int, start: float) -> None:
        elapsed = perf_counter() - start
        self.requests.labels(route, str(status), "BYPASS").inc()
        self.duration.labels(route).observe(elapsed)
        if status == 429:
            self.limited.inc()
        logger.info(
            json.dumps(
                {
                    "request_id": request_id,
                    "route": route,
                    "status": status,
                    "latency_ms": round(elapsed * 1000, 3),
                    "cache": "BYPASS",
                }
            )
        )
