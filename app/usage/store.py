import asyncio
from collections.abc import Awaitable, Callable
from contextlib import ExitStack, nullcontext
from dataclasses import asdict, replace
from datetime import datetime
from time import perf_counter
from typing import cast
from uuid import UUID

from sqlalchemy import Table, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import joinedload

from app.db.models import ApiKey, UsageAttempt, UsageRequest
from app.telemetry import Metrics
from app.tracing import current, span
from app.usage.events import Event


class Repository:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], metrics: Metrics | None = None
    ) -> None:
        self.metrics = metrics
        self.sessions = sessions
        self._reader = asyncio.Semaphore(1)

    async def persist(self, event: Event) -> None:
        try:
            await self.persist_batch([event])
        except IntegrityError:
            # A concurrent key delete may win the FK race. Treat it exactly as
            # ON DELETE SET NULL only for the originally authenticated pair.
            if (
                event.key_id is None
                or event.tenant_id is None
                or event.authenticated_actor != (event.tenant_id, event.key_id)
            ):
                raise
            async with self.sessions() as session:
                if await session.scalar(select(ApiKey.id).where(ApiKey.id == event.key_id)):
                    raise
            await self.persist_batch([replace(event, key_id=None)])

    async def persist_batch(self, events: list[Event]) -> None:
        # First occurrence owns the request and its children, even if a
        # submission was repeated in this batch or a commit reply was lost.
        unique: dict[UUID, Event] = {}
        for event in events:
            unique.setdefault(event.request_id, event)
        parents = [
            dict(
                request_id=e.request_id,
                tenant_id=e.tenant_id,
                key_id=e.key_id,
                route=e.route,
                route_alias=e.route_alias,
                provider=e.provider,
                model=e.model,
                cache_outcome=e.cache_outcome,
                status=e.status,
                latency_ms=e.latency_ms,
                created_at=e.created_at,
            )
            for e in unique.values()
        ]
        statement = (
            insert(cast(Table, UsageRequest.__table__))
            .on_conflict_do_nothing(index_elements=["request_id"])
            .returning(UsageRequest.request_id)
        )
        async with self.sessions() as session:
            with self.metrics.write_checkout.time() if self.metrics else nullcontext():
                await session.connection()
            with self.metrics.write_duration.time() if self.metrics else nullcontext():
                inserted = await session.scalars(statement, parents)
                children = [
                    dict(asdict(attempt), request_id=rid, ordinal=i)
                    for rid in inserted
                    for i, attempt in enumerate(unique[rid].attempts, 1)
                ]
                if children:
                    await session.execute(insert(cast(Table, UsageAttempt.__table__)), children)
                await session.commit()

    async def page(
        self,
        tenant: UUID,
        start: datetime,
        end: datetime,
        limit: int,
        before: tuple[datetime, UUID] | None,
    ) -> list[UsageRequest]:
        r = UsageRequest
        statement = select(r).where(
            r.tenant_id == tenant, r.created_at >= start, r.created_at < end
        )
        if before:
            statement = statement.where(tuple_(r.created_at, r.request_id) < before)
        statement = statement.order_by(r.created_at.desc(), r.request_id.desc()).limit(limit + 1)
        async with self._reader, self.sessions() as session:
            # LIMIT applies to the parent subquery. Read its children under
            # the same PostgreSQL snapshot even if retention deletes the rows.
            rows = await session.scalars(statement.options(joinedload(r.attempts)))
            return list(rows.unique())


class Writer:
    """One bounded consumer per process. No tasks spawned by submit."""

    def __init__(
        self,
        persist: Callable[[Event], Awaitable[None]],
        metrics: Metrics,
        capacity: int,
        *,
        persist_batch: Callable[[list[Event]], Awaitable[None]] | None = None,
    ):
        if not 1 <= capacity <= 8192:
            raise ValueError("Expected a bounded accounting queue")
        self.persist = persist
        self.persist_batch = persist_batch
        self.metrics = metrics
        self.queue: asyncio.Queue[tuple[float, Event]] = asyncio.Queue(capacity)
        self.closed = False
        self.worker = asyncio.create_task(self._run(), name="usage-writer")

    def submit(self, event: Event) -> None:
        if self.closed:
            self.metrics.dropped.labels("shutdown").inc()
            return
        try:
            # Freeze membership and identity before handing off to the worker.
            # Attempt objects are already immutable.
            self.queue.put_nowait((perf_counter(), replace(event, attempts=event.attempts.copy())))
        except asyncio.QueueFull:
            self.metrics.dropped.labels("full").inc()
        self.metrics.depth.set(self.queue.qsize())

    async def _write(self, events: list[Event]) -> None:
        for retry in range(3):
            try:
                with ExitStack() as spans:
                    for event in events:
                        if event.tracer is not None:
                            spans.enter_context(
                                span("usage.persist", parent=event.parent, retry=retry)
                            )
                    self.metrics.batch_size.observe(len(events))
                    async with asyncio.timeout(1):
                        if len(events) == 1:
                            await self.persist(events[0])
                        else:
                            assert self.persist_batch is not None
                            await self.persist_batch(events)
                self.metrics.persisted.inc(len(events))
                return
            except asyncio.CancelledError:
                if self.worker.cancelling():
                    raise
            except Exception as exc:
                if self.worker.cancelling():
                    raise asyncio.CancelledError from None
                if isinstance(exc, IntegrityError) and len(events) > 1:
                    # Atomic rollback. Isolate a poison record from its neighbors.
                    self.metrics.write_failures.inc()
                    raise
            self.metrics.write_failures.inc()
            if retry < 2:
                await asyncio.sleep(0.05 * 2**retry)
        self.metrics.dropped.labels("exhausted").inc(len(events))

    async def _run(self) -> None:
        task = asyncio.current_task()
        assert task is not None
        while not task.cancelling():
            # Drain only existing backlog. Low-volume writes incur no extra delay.
            pending = [await self.queue.get()]
            if self.persist_batch:
                pending.extend(self.queue.get_nowait() for _ in range(min(31, self.queue.qsize())))
            events = [event for _, event in pending]
            for queued, _ in pending:
                self.metrics.queue_residence.observe(perf_counter() - queued)
            self.metrics.depth.set(self.queue.qsize())
            token = current.set(events[0].tracer)
            remaining = len(events)
            try:
                try:
                    await self._write(events)
                except IntegrityError:
                    for event in events:
                        await self._write([event])
                        remaining -= 1
            except asyncio.CancelledError:
                self.metrics.dropped.labels("shutdown").inc(remaining)
                raise
            finally:
                current.reset(token)
                for _ in pending:
                    self.queue.task_done()

    async def close(self, grace: float = 4) -> None:
        self.closed = True
        try:
            async with asyncio.timeout(grace):
                await self.queue.join()
        except TimeoutError:
            pass
        finally:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
            while not self.queue.empty():
                self.queue.get_nowait()
                self.queue.task_done()
                self.metrics.dropped.labels("shutdown").inc()
            self.metrics.depth.set(0)
