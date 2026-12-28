"""Redis scripts are the consistency boundary for each read and publication."""

import asyncio
import random
import re
from secrets import token_hex
from time import perf_counter
from uuid import UUID

from pydantic import BaseModel
from redis.asyncio import Redis
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.typing import EncodableT

from app.cache.identity import FORMAT, CacheKey, epoch_keys
from app.core.config import Settings
from app.core.deadline import remaining
from app.core.json import decode_json
from app.providers.base import FallbackGeneration, Generation, matches_model
from app.telemetry import Metrics
from app.tracing import span

# A restored RDB carries the old random epochs and entries together. Redis
# generates a fresh run_id per process, outside the restored keyspace.
BOOT = """
local function boot()
    local id = string.match(redis.call("INFO", "server"), "run_id:(%x+)")
    assert(id and #id == 40)
    return id
end
"""

SNAPSHOT = (
    BOOT
    + """
for i = 1, 2 do
    redis.call("SET", KEYS[i], ARGV[i], "NX")
    assert(redis.call("STRLEN", KEYS[i]) == 32)
end
return {boot() .. redis.call("GET", KEYS[1]), redis.call("GET", KEYS[2])}
"""
)

# KEYS: tenant epoch, model epoch, entry, lease. ARGV starts with the epochs.
COMMON = (
    BOOT
    + """
local function current()
    local tenant = redis.call("GET", KEYS[1])
    return tenant and boot() .. tenant == ARGV[1] and redis.call("GET", KEYS[2]) == ARGV[2]
end
local function now_ms()
    local t = redis.call("TIME")
    return t[1] * 1000 + math.floor(t[2] / 1000)
end
"""
)

READ = (
    COMMON
    + """
if not current() then return nil end
local lease_ms = redis.call("PTTL", KEYS[4])
if ARGV[5] and (lease_ms <= 0 or redis.call("GET", KEYS[4]) ~= ARGV[5]) then
    return "lost"
end
local ttl = redis.call("PTTL", KEYS[3])
local value = false
if ttl ~= -2 then
    value = ""
    if ttl > 0 and ttl <= tonumber(ARGV[4])
        and redis.call("TYPE", KEYS[3]).ok == "string"
        and redis.call("STRLEN", KEYS[3]) <= tonumber(ARGV[3]) then
        value = redis.call("GET", KEYS[3])
    end
end
return {lease_ms, value, now_ms()}
"""
)

PUBLISH = (
    COMMON
    + """
if redis.call("GET", KEYS[4]) ~= ARGV[3] then return "lost" end
if not current() then return "stale" end
local now = now_ms()
local value = string.format('{"created":%d,"expires":%d,"record":%s}',
                            now, now + tonumber(ARGV[4]), ARGV[5])
if #value > tonumber(ARGV[6]) then return "oversize" end
redis.call("SET", KEYS[3], value, "PX", ARGV[4])
return "stored"
"""
)

RELEASE = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("DEL", KEYS[1])
end
return 0
"""


class CacheUnavailable(Exception):
    pass


class CoordinationTimeout(CacheUnavailable):
    """Timeout before generation. A new election requires a fresh snapshot."""

    def __init__(self, operation: str) -> None:
        super().__init__(operation)
        self.operation = operation


class GenerationChanged(Exception):
    pass


class LeaseLost(Exception):
    pass


class Record(BaseModel):
    version: int
    fingerprint: str
    generations: list[str]
    provider: str
    model: str
    result: Generation


class Entry(BaseModel):
    created: int
    expires: int
    record: Record


def complete(key: CacheKey, result: Generation) -> bool:
    if isinstance(result, FallbackGeneration):
        return False
    if not matches_model(key.provider, key.model, result.model):
        return False
    choice = result.choices[0]
    usage = result.usage
    return (
        choice.finish_reason == "stop"
        and bool(choice.message.content.strip())
        and (
            usage is None
            or (
                usage.completion_tokens <= key.max_tokens
                and usage.total_tokens == usage.prompt_tokens + usage.completion_tokens
            )
        )
    )


def decode(
    key: CacheKey, value: bytes, now: int, *, expires: int | None = None
) -> Generation | None:
    try:
        entry = Entry.model_validate(decode_json(value), strict=True, extra="forbid")
    except ValueError:
        return None
    record = entry.record
    if (
        entry.created <= now < entry.expires <= entry.created + key.ttl_ms
        and (expires is None or entry.expires == expires)
        and record.version == FORMAT
        and record.fingerprint == key.fingerprint
        and tuple(record.generations) == key.generations
        and record.provider == key.provider
        and record.model == key.model
        and complete(key, record.result)
    ):
        return record.result
    return None


class ExactCache:
    def __init__(self, redis: Redis, settings: Settings, metrics: Metrics) -> None:
        self.redis = redis
        self.metrics = metrics
        self.timeout = settings.cache_timeout_seconds
        self.limit = settings.cache_max_entry_bytes
        self.lease_ms = int(settings.request_timeout_seconds * 1000) + 5000
        # A burst of rechecks must leave pool capacity for quota and lease
        # commands. The gateway admission cap bounds the number of waiters.
        self._reads = asyncio.Semaphore(min(4, max(1, settings.redis_max_connections // 2)))

    async def _read(self, deadline: float, operation: str, *args: EncodableT) -> object:
        with self.metrics.cache_queue.time():
            async with asyncio.timeout(remaining(deadline)):
                await self._reads.acquire()
        try:
            return await self._command(deadline, operation, *args)
        finally:
            self._reads.release()

    async def _command(self, deadline: float, operation: str, *args: EncodableT) -> object:
        with span("cache." + operation), self.metrics.cache_duration.labels(operation).time():
            try:
                end = min(deadline, perf_counter() + self.timeout)
                async with asyncio.timeout(remaining(end)):
                    # redis-py 8.2.1 leaves the raw command dispatcher untyped.
                    reply = await self.redis.execute_command(*args)  # type: ignore[no-untyped-call]
                    # A ready reply can beat the timer callback after a loop stall.
                    # A late write is still ambiguous and must not be replayed.
                    remaining(end)
                    return reply
            except (TimeoutError, RedisError, OSError) as exc:
                self.metrics.cache_errors.labels(operation).inc()
                if operation in {"snapshot", "lookup", "acquire"} and isinstance(
                    exc, (TimeoutError, RedisTimeoutError)
                ):
                    raise CoordinationTimeout(operation) from None
                raise CacheUnavailable from None

    async def snapshot(self, tenant: UUID, alias: str, deadline: float) -> tuple[str, str]:
        keys = epoch_keys(tenant, alias)
        values = await self._read(
            deadline, "snapshot", "EVAL", SNAPSHOT, 2, *keys, token_hex(16), token_hex(16)
        )
        if (
            not isinstance(values, list)
            or len(values) != 2
            or not isinstance(values[0], bytes)
            or not isinstance(values[1], bytes)
            or not re.fullmatch(rb"[0-9a-f]{72}", values[0])
            or not re.fullmatch(rb"[0-9a-f]{32}", values[1])
        ):
            raise CacheUnavailable
        return values[0].decode(), values[1].decode()

    async def invalidate(self, tenant: UUID, alias: str | None, deadline: float) -> None:
        wide, model = epoch_keys(tenant, alias or "")
        ok = await self._command(
            deadline, "invalidate", "SET", wide if alias is None else model, token_hex(16)
        )
        if ok is not True:
            raise CacheUnavailable

    async def lookup(
        self, key: CacheKey, deadline: float, *, owner: str | None = None
    ) -> tuple[Generation | None, int]:
        reply = await self._read(
            deadline,
            "lookup",
            "EVAL",
            READ,
            4,
            *key.epochs,
            key.entry,
            key.lease,
            *key.generations,
            self.limit,
            key.ttl_ms,
            *((owner,) if owner is not None else ()),
        )
        if reply is None:
            raise GenerationChanged
        if reply == b"lost":
            raise LeaseLost
        if not isinstance(reply, list) or len(reply) != 3:
            raise CacheUnavailable
        lease_ms, value, now = reply
        if type(lease_ms) is not int or type(now) is not int:
            raise CacheUnavailable
        result = None
        if value is not None:
            if isinstance(value, bytes) and len(value) <= self.limit:
                result = decode(key, value, now)
            if result is None:
                self.metrics.cache_events.labels("invalid").inc()
        return result, lease_ms

    async def acquire(self, key: CacheKey, token: str, deadline: float) -> bool:
        ok = await self._command(
            deadline, "acquire", "SET", key.lease, token, "NX", "PX", self.lease_ms
        )
        if ok is not None and ok is not True:
            raise CacheUnavailable
        return ok is True

    async def publish(self, key: CacheKey, token: str, result: Generation, deadline: float) -> bool:
        if not complete(key, result):
            self.metrics.cache_events.labels("incomplete").inc()
            return False
        data = (
            Record(
                version=FORMAT,
                fingerprint=key.fingerprint,
                generations=list(key.generations),
                provider=key.provider,
                model=key.model,
                result=result,
            )
            .model_dump_json()
            .encode()
        )
        if len(data) > self.limit:
            self.metrics.cache_events.labels("oversize").inc()
            return False
        ttl = random.randint(key.ttl_ms * 9 // 10, key.ttl_ms)
        outcome = await self._command(
            deadline,
            "publish",
            "EVAL",
            PUBLISH,
            4,
            *key.epochs,
            key.entry,
            key.lease,
            *key.generations,
            token,
            ttl,
            data,
            self.limit,
        )
        if not isinstance(outcome, bytes) or outcome not in (
            b"stored",
            b"lost",
            b"stale",
            b"oversize",
        ):
            raise CacheUnavailable
        self.metrics.cache_events.labels(outcome.decode()).inc()
        return outcome == b"stored"

    async def release(self, key: CacheKey, token: str, deadline: float) -> None:
        await self._command(deadline, "release", "EVAL", RELEASE, 1, key.lease, token)
