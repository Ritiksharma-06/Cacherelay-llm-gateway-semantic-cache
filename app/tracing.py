"""Per-lifespan tracing. Never collect exception messages, baggage or HTTP payloads."""

import asyncio
import logging
import secrets
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from contextvars import ContextVar

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExportResult
from opentelemetry.sdk.trace.sampling import ParentBased, SamplingResult, TraceIdRatioBased
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from opentelemetry.util.types import Attributes

from app.core.config import Settings

current: ContextVar[trace.Tracer | None] = ContextVar("tracer", default=None)
propagator = TraceContextTextMapPropagator()


class RemoteSampler(TraceIdRatioBased):
    """An untrusted traceparent cannot choose our sampling decision."""

    def should_sample(
        self,
        parent_context: Context | None,
        trace_id: int,
        name: str,
        kind: trace.SpanKind | None = None,
        attributes: Attributes = None,
        links: Sequence[trace.Link] | None = None,
        trace_state: trace.TraceState | None = None,
    ) -> SamplingResult:
        # Keep the original trace ID. Only the sampling draw is local.
        return super().should_sample(
            parent_context, secrets.randbits(64), name, kind, attributes, links, trace_state
        )


_exporting: ContextVar[bool] = ContextVar("exporting", default=False)


def _outside_export(record: logging.LogRecord) -> bool:
    return not _exporting.get()


# The SDK logs arbitrary collector reason phrases and transport errors.
# Suppress only our export calls, retaining a fixed diagnostic on failure.
logging.getLogger(OTLPSpanExporter.__module__).addFilter(_outside_export)


class SafeExporter(OTLPSpanExporter):
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        marker = _exporting.set(True)
        try:
            result = super().export(spans)
        except Exception:
            result = SpanExportResult.FAILURE
        finally:
            _exporting.reset(marker)
        if result == SpanExportResult.FAILURE:
            with suppress(Exception):
                logging.getLogger("uvicorn.error.cacherelay").warning(
                    '{"event":"trace_export_failed"}'
                )
        return result


def configure(settings: Settings) -> TracerProvider | None:
    if not settings.trace_endpoint:
        return None
    try:
        remote = RemoteSampler(settings.trace_sample_ratio)
        provider = TracerProvider(
            resource=Resource({"service.name": "cacherelay"}),
            sampler=ParentBased(
                root=TraceIdRatioBased(settings.trace_sample_ratio),
                remote_parent_sampled=remote,
                remote_parent_not_sampled=remote,
            ),
            shutdown_on_exit=False,
        )
        exporter = SafeExporter(endpoint=settings.trace_endpoint, timeout=1)
        provider.add_span_processor(
            BatchSpanProcessor(
                exporter,
                max_queue_size=512,
                max_export_batch_size=64,
                schedule_delay_millis=500,
                export_timeout_millis=1500,
            )
        )
        return provider
    except Exception:
        return None


async def shutdown(provider: TracerProvider) -> None:
    with suppress(Exception):
        async with asyncio.timeout(2):
            await asyncio.to_thread(provider.shutdown)


def trace_id() -> str | None:
    if current.get() is None:
        return None
    with suppress(Exception):
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            return trace.format_trace_id(ctx.trace_id)
    return None


def headers() -> dict[str, str]:
    carrier: dict[str, str] = {}
    if current.get() is not None:
        with suppress(Exception):
            propagator.inject(carrier)
    return {"traceparent": carrier["traceparent"]} if "traceparent" in carrier else {}


@contextmanager
def span(
    name: str, *, parent: Context | None = None, **attributes: str | int | bool
) -> Iterator[trace.Span | None]:
    tracer = current.get()
    if tracer is None:
        yield None
        return
    try:
        active = tracer.start_span(
            name,
            context=parent,
            attributes=attributes,
            kind=trace.SpanKind.SERVER if name == "gateway.request" else trace.SpanKind.INTERNAL,
        )
    except Exception:
        yield None
        return
    # Protect SDK enter/exit independently. Never suppress an application
    # failure, retry the work, or pass an exception payload to the SDK.
    stack = ExitStack()
    try:
        try:
            stack.enter_context(
                trace.use_span(active, record_exception=False, set_status_on_exception=False)
            )
        except Exception:
            yield None
            return
        try:
            yield active
        except BaseException:
            with suppress(Exception):
                active.set_status(trace.StatusCode.ERROR)
            raise
    finally:
        with suppress(Exception):
            stack.close()
        with suppress(Exception):
            active.end()


@contextmanager
def request_span(
    tracer: trace.Tracer | None, request_id: str, route: str, header: str
) -> Iterator[trace.Span | None]:
    token = current.set(tracer)
    try:
        parent = Context()
        if tracer and len(header) <= 256:
            with suppress(Exception):
                parent = propagator.extract({"traceparent": header}, context=parent)
        with span("gateway.request", parent=parent, request_id=request_id, route=route) as active:
            if active is None:
                current.set(None)
            yield active
    finally:
        current.reset(token)
