from collections import Counter
from dataclasses import fields
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.db.models import UsageAttempt, UsageRequest
from app.usage.events import Attempt


class Window(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=96)

    def bounds(
        self, request_start: datetime
    ) -> tuple[datetime, datetime, tuple[datetime, UUID] | None]:
        end = (self.end or request_start).astimezone(UTC)
        start = self.start.astimezone(UTC) if self.start else end - timedelta(days=1)
        if not timedelta(0) < end - start <= timedelta(days=31):
            raise ValueError
        before = None
        if self.cursor:
            stamp, key = self.cursor.split("/", 1)
            when = datetime.fromisoformat(stamp)
            if not when.tzinfo:
                raise ValueError
            before = (when.astimezone(UTC), UUID(key))
        return start, end, before


class Entry(BaseModel):
    request_id: UUID
    created_at: datetime
    route: str
    route_alias: str | None
    provider: str | None
    model: str | None
    status: int
    latency_ms: float
    cache_outcome: str
    attempts: list[Attempt]

    @field_validator("attempts", mode="before")
    @classmethod
    def from_rows(cls, rows: list[UsageAttempt]) -> list[Attempt]:
        return [Attempt(**{f.name: getattr(row, f.name) for f in fields(Attempt)}) for row in rows]


class Totals(BaseModel):
    count: int
    statuses: dict[str, int]
    retries: int
    fallback_attempts: int
    tokens_in: int | None
    tokens_out: int | None
    known_estimated_usd: Decimal
    estimated_usd: Decimal | None
    unknown_costs: int


class Page(BaseModel):
    start: datetime
    end: datetime
    next_cursor: str | None
    request_count: int
    statuses: dict[int, int]
    cache_outcomes: dict[str, int]
    generation: Totals
    embedding: Totals
    requests: list[Entry]


def summarize(attempts: list[Attempt]) -> Totals:
    unknown = sum(a.estimated_usd is None for a in attempts)
    cost = sum((a.estimated_usd for a in attempts if a.estimated_usd is not None), Decimal(0))

    def total(values: list[int | None]) -> int | None:
        return None if None in values else sum(x for x in values if x is not None)

    return Totals(
        count=len(attempts),
        statuses=Counter(a.status for a in attempts),
        retries=sum(a.retry for a in attempts),
        fallback_attempts=sum(a.fallback for a in attempts),
        tokens_in=total([a.tokens_in for a in attempts]),
        tokens_out=total([a.tokens_out for a in attempts]),
        known_estimated_usd=cost,
        estimated_usd=None if unknown else cost,
        unknown_costs=unknown,
    )


def report(rows: list[UsageRequest], start: datetime, end: datetime, limit: int) -> Page:
    entries = [Entry.model_validate(row, from_attributes=True) for row in rows[:limit]]
    cursor = None
    if len(rows) > limit:
        last = entries[-1]
        cursor = f"{last.created_at.isoformat()}/{last.request_id.hex}"
    attempts = [a for r in entries for a in r.attempts]
    return Page(
        start=start,
        end=end,
        next_cursor=cursor,
        request_count=len(entries),
        statuses=Counter(r.status for r in entries),
        cache_outcomes=Counter(r.cache_outcome for r in entries if r.route == "chat"),
        generation=summarize([a for a in attempts if a.kind == "generation"]),
        embedding=summarize([a for a in attempts if a.kind == "embedding"]),
        requests=entries,
    )
