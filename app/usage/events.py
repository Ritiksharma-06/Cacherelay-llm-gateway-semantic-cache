from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from time import perf_counter
from uuid import UUID, uuid4

from opentelemetry import trace
from opentelemetry.context import Context

from app.core.config import Price
from app.db.identity import Identity
from app.telemetry import Metrics
from app.tracing import current


@dataclass(frozen=True, slots=True)
class Attempt:
    attempt_id: UUID
    kind: str
    provider: str
    model: str
    status: str
    started_at: datetime
    latency_ms: float
    retry: bool
    fallback: bool
    tokens_in: int | None
    tokens_out: int | None
    price_version: str | None
    input_usd: Decimal | None
    output_usd: Decimal | None
    estimated_usd: Decimal | None
    billing: str


def parent_context() -> Context:
    with suppress(Exception):
        if current.get() is not None:
            ctx = trace.get_current_span().get_span_context()
            return trace.set_span_in_context(trace.NonRecordingSpan(ctx), Context())
    return Context()


@dataclass(slots=True)
class Event:
    request_id: UUID
    route: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    tenant_id: UUID | None = None
    key_id: UUID | None = None
    # Only authentication establishes the provenance needed after hard deletion.
    authenticated_actor: tuple[UUID, UUID] | None = None
    route_alias: str | None = None
    provider: str | None = None
    model: str | None = None
    cache_outcome: str = "BYPASS"
    status: int = 499
    latency_ms: float = 0
    attempts: list[Attempt] = field(default_factory=list)
    incomplete: bool = False
    tracer: trace.Tracer | None = field(default_factory=current.get)
    parent: Context = field(default_factory=parent_context)


@dataclass(slots=True)
class Recorder:
    event: Event
    prices: dict[str, Price]
    metrics: Metrics
    generation_calls: int = 0

    def attempt(
        self,
        kind: str,
        provider: str,
        model: str,
        status: str,
        started_at: datetime,
        start: float,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        *,
        retry: bool = False,
        fallback: bool = False,
    ) -> None:
        price = self.prices.get(f"{kind}/{provider}/{model}")

        def cost(tokens: int | None, rate: Decimal) -> Decimal | None:
            return tokens * rate / 1_000_000 if tokens is not None else None

        incoming = cost(tokens_in, price.input) if price else None
        outgoing = cost(tokens_out, price.output) if price else None
        total = incoming + outgoing if incoming is not None and outgoing is not None else None
        self.event.attempts.append(
            Attempt(
                uuid4(),
                kind,
                provider,
                model,
                status,
                started_at,
                (perf_counter() - start) * 1000,
                retry,
                fallback,
                tokens_in,
                tokens_out,
                price.version if price else None,
                incoming,
                outgoing,
                total,
                "estimated" if total is not None else "unknown",
            )
        )
        if kind == "generation":
            self.event.provider = provider
            self.event.model = model
        for direction, count in (("input", tokens_in), ("output", tokens_out)):
            if count is not None:
                self.metrics.tokens.labels(kind, direction).inc(count)
        if total is not None:
            self.metrics.cost.labels(kind).inc(float(total))
        else:
            self.metrics.unknown.labels(kind).inc()


recording: ContextVar[Recorder | None] = ContextVar("usage", default=None)


@contextmanager
def capture() -> Iterator[Recorder | None]:
    """Keep accounting errors out of provider cleanup and discard partial bundles."""
    recorder = recording.get()
    try:
        yield recorder
    except Exception:
        if recorder:
            recorder.event.incomplete = True


def identify(identity: Identity) -> None:
    if recorder := recording.get():
        recorder.event.tenant_id = identity.tenant_id
        recorder.event.key_id = identity.key_id
        recorder.event.authenticated_actor = (identity.tenant_id, identity.key_id)
