import asyncio
import time
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.config import Price
from app.telemetry import Metrics
from app.usage.events import Event, Recorder
from app.usage.report import summarize
from app.usage.store import Writer


def test_decimal_pricing_and_unknowns() -> None:
    price = Price(version="demo", input=Decimal("2.5"), output=Decimal("5"))
    event = Event(uuid4(), "chat")
    r = Recorder(event, {"generation/fake/v1": price, "embedding/local/v1": price}, Metrics())
    now = datetime.now(UTC)
    r.attempt("embedding", "local", "v1", "success", now, time.perf_counter(), 3, 0)
    r.attempt("generation", "fake", "v1", "success", now, time.perf_counter(), 4, 2)
    r.attempt("generation", "fake", "v1", "timeout", now, time.perf_counter())
    r.attempt("generation", "fake", "v2", "success", now, time.perf_counter(), 4, 2)
    embed, success, unknown, unpriced = event.attempts
    assert embed.estimated_usd == Decimal("0.0000075")
    assert success.input_usd == success.output_usd == Decimal("0.00001")
    assert unknown.estimated_usd is None and unknown.price_version == "demo"
    assert unpriced.price_version is None and unpriced.estimated_usd is None
    totals = summarize(event.attempts[1:])
    assert totals.estimated_usd is None and totals.known_estimated_usd == Decimal("0.00002")
    assert totals.tokens_in is totals.tokens_out is None
    assert totals.unknown_costs == 2
    assert summarize([]).estimated_usd == 0
    with pytest.raises(ValidationError):
        Price(version="test", input=Decimal("-1"), output=Decimal("0"))


@pytest.mark.asyncio
async def test_retry_exhaustion_then_recovery_and_drain() -> None:
    metrics = Metrics()
    persist = AsyncMock(side_effect=[OSError(), OSError(), OSError(), OSError(), None])
    writer = Writer(persist, metrics, 2)
    first = Event(uuid4(), "chat")
    second = Event(uuid4(), "chat")
    writer.submit(first)
    writer.submit(second)
    await writer.close()
    assert [call.args[0] for call in persist.await_args_list] == [first] * 3 + [second] * 2
    sample = metrics.registry.get_sample_value
    assert sample("cacherelay_accounting_failures_total") == 4
    assert sample("cacherelay_accounting_dropped_total", {"reason": "exhausted"}) == 1
    assert sample("cacherelay_accounting_persisted_total") == 1
    assert writer.worker.done()


@pytest.mark.asyncio
async def test_queue_full_shutdown_and_cancellation() -> None:
    entered = asyncio.Event()
    stopped = asyncio.Event()

    async def blocked(event: Event) -> None:
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    metrics = Metrics()
    sample = metrics.registry.get_sample_value
    async with asyncio.timeout(2):
        writer = Writer(blocked, metrics, 1)
        writer.submit(Event(uuid4(), "chat"))
        await entered.wait()
        writer.submit(Event(uuid4(), "chat"))
        writer.submit(Event(uuid4(), "chat"))
        assert sample("cacherelay_accounting_queue_depth") == 1
        assert sample("cacherelay_accounting_dropped_total", {"reason": "full"}) == 1
        await writer.close(grace=0.01)
        await writer.queue.join()
        assert stopped.is_set() and writer.worker.done()
        assert sample("cacherelay_accounting_dropped_total", {"reason": "shutdown"}) == 2
        assert sample("cacherelay_accounting_queue_depth") == 0


@pytest.mark.asyncio
async def test_full_queue_recovers_without_replaying_dropped_requests() -> None:
    entered = asyncio.Event()
    resume = asyncio.Event()
    committed: list[Event] = []

    async def persist(event: Event) -> None:
        entered.set()
        await resume.wait()
        committed.append(event)

    metrics = Metrics()
    writer = Writer(persist, metrics, 1)
    first, pending, dropped, later = (Event(uuid4(), "chat") for _ in range(4))
    try:
        async with asyncio.timeout(2):
            writer.submit(first)
            await entered.wait()
            writer.submit(pending)
            writer.submit(dropped)
            resume.set()
            await writer.queue.join()
            writer.submit(later)
            await writer.queue.join()
            assert committed == [first, pending, later]
            sample = metrics.registry.get_sample_value
            assert sample("cacherelay_accounting_dropped_total", {"reason": "full"}) == 1
            assert sample("cacherelay_accounting_persisted_total") == 3
            assert sample("cacherelay_accounting_queue_depth") == 0
    finally:
        resume.set()
        await writer.close()


@pytest.mark.asyncio
async def test_child_cancellation_does_not_kill_writer() -> None:
    metrics = Metrics()
    persist = AsyncMock(side_effect=[asyncio.CancelledError(), None, None])
    writer = Writer(persist, metrics, 2)
    first = Event(uuid4(), "chat")
    second = Event(uuid4(), "chat")
    writer.submit(first)
    writer.submit(second)
    await writer.close(grace=0.5)
    assert [call.args[0] for call in persist.await_args_list] == [first, first, second]
    assert metrics.registry.get_sample_value("cacherelay_accounting_failures_total") == 1
    assert metrics.registry.get_sample_value("cacherelay_accounting_persisted_total") == 2


@pytest.mark.asyncio
async def test_submission_freezes_accounting_fields() -> None:
    received: list[Event] = []

    async def save(event: Event) -> None:
        received.append(event)

    writer = Writer(save, Metrics(), 1)
    event = Event(uuid4(), "chat", tenant_id=uuid4(), status=200)
    tenant = event.tenant_id
    Recorder(event, {}, Metrics()).attempt(
        "generation", "fake", "v1", "success", datetime.now(UTC), time.perf_counter(), 2, 1
    )
    writer.submit(event)
    event.tenant_id = uuid4()
    event.attempts.clear()
    await writer.close()
    assert received[0].tenant_id == tenant
    assert len(received[0].attempts) == 1


@pytest.mark.asyncio
async def test_zero_capacity_never_creates_unbounded_queue() -> None:
    with pytest.raises(ValueError):
        Writer(AsyncMock(), Metrics(), 0)


@pytest.mark.asyncio
async def test_driver_translates_shutdown_cancellation() -> None:
    started = asyncio.Event()

    async def persist(event: Event) -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise ConnectionError from None

    metrics = Metrics()
    writer = Writer(persist, metrics, 1)
    writer.submit(Event(uuid4(), "chat"))
    await started.wait()
    async with asyncio.timeout(0.5):
        await writer.close(grace=0)
    assert writer.worker.done()
    assert (
        metrics.registry.get_sample_value(
            "cacherelay_accounting_dropped_total", {"reason": "shutdown"}
        )
        == 1
    )


@pytest.mark.asyncio
async def test_bounded_batch_shutdown_counts_all_unfinished() -> None:
    metrics = Metrics()
    entered = asyncio.Event()

    async def blocked(events: list[Event]) -> None:
        assert len(events) == 32
        entered.set()
        await asyncio.Event().wait()

    writer = Writer(AsyncMock(), metrics, 40, persist_batch=blocked)
    for _ in range(40):
        writer.submit(Event(uuid4(), "chat"))
    async with asyncio.timeout(2):
        await entered.wait()
        await writer.close(grace=0)
        await writer.queue.join()
    assert (
        metrics.registry.get_sample_value(
            "cacherelay_accounting_dropped_total", {"reason": "shutdown"}
        )
        == 40
    )
