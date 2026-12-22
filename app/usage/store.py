import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import joinedload

from app.db.models import UsageAttempt, UsageRequest
from app.telemetry import Metrics
from app.tracing import current, span
from app.usage.events import Event


class Repository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions
        self._reader = asyncio.Semaphore(1)

    async def persist(self, event: Event) -> None:
        # The parent is the idempotency key for the entire atomic bundle.
        statement = (
            insert(UsageRequest)
            .values(
                request_id=event.request_id,
                tenant_id=event.tenant_id,
                key_id=event.key_id,
                route=event.route,
                route_alias=event.route_alias,
                provider=event.provider,
                model=event.model,
                cache_outcome=event.cache_outcome,
                status=event.status,
                latency_ms=event.latency_ms,
                created_at=event.created_at,
            )
            .on_conflict_do_nothing(index_elements=["request_id"])
            .returning(UsageRequest.request_id)
        )
        async with self.sessions.begin() as session:
            inserted = await session.scalar(statement)
            if inserted and event.attempts:
                await session.execute(
                    insert(UsageAttempt).values(
                        [
                            dict(asdict(attempt), request_id=event.request_id, ordinal=i)
                            for i, attempt in enumerate(event.attempts, 1)
                        ]
                    )
                )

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
        self, persist: Callable[[Event], Awaitable[None]], metrics: Metrics, capacity: int
    ):
        if not 1 <= capacity <= 8192:
            raise ValueError("Expected a bounded accounting queue")
        self.persist = persist
        self.metrics = metrics
        self.queue: asyncio.Queue[Event] = asyncio.Queue(capacity)
        self.closed = False
        self.worker = asyncio.create_task(self._run(), name="usage-writer")

    def submit(self, event: Event) -> None:
        if self.closed:
            self.metrics.dropped.labels("shutdown").inc()
            return
        try:
            # Freeze membership and identity before handing off to the worker.
            # Attempt objects are already immutable.
            self.queue.put_nowait(replace(event, attempts=event.attempts.copy()))
        except asyncio.QueueFull:
            self.metrics.dropped.labels("full").inc()
        self.metrics.depth.set(self.queue.qsize())

    async def _write(self, event: Event) -> None:
        for retry in range(3):
            try:
                with span("usage.persist", parent=event.parent, retry=retry):
                    async with asyncio.timeout(1):
                        await self.persist(event)
                self.metrics.persisted.inc()
                return
            except asyncio.CancelledError:
                # A cancelled database future need not mean worker shutdown.
                if self.worker.cancelling():
                    raise
            except Exception:
                # Drivers may translate shutdown cancellation to a connection
                # exception. Do not enter backoff or wait for another item.
                if self.worker.cancelling():
                    raise asyncio.CancelledError from None
            self.metrics.write_failures.inc()
            if retry < 2:
                await asyncio.sleep(0.05 * 2**retry)
        self.metrics.dropped.labels("exhausted").inc()

    async def _run(self) -> None:
        task = asyncio.current_task()
        assert task is not None
        while not task.cancelling():
            event = await self.queue.get()
            self.metrics.depth.set(self.queue.qsize())
            token = current.set(event.tracer)
            try:
                await self._write(event)
            except asyncio.CancelledError:
                self.metrics.dropped.labels("shutdown").inc()
                raise
            finally:
                current.reset(token)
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
