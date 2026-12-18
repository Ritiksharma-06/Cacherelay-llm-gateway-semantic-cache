from redis.asyncio import Redis

from app.core.errors import GatewayError
from app.db.identity import Identity

# Fixed point: one token costs 60,000 units, accrue rpm units per ms.
# Read and validate both keys before any write. A denial leaves both as-is.
BUCKETS = """
local time = redis.call("TIME")
local now = time[1] * 1000 + math.floor(time[2] / 1000)
local cost = 60000

local function inspect(key, rpm, burst)
    local capacity = burst * cost
    local old = redis.call("HMGET", key, "credit", "ms")
    local credit, last = capacity, now
    if old[1] or old[2] or redis.call("EXISTS", key) == 1 then
        -- Lua errors do not roll back earlier writes. Require decimal integers
        -- and bound the timestamp so both expiry arguments are exact and valid.
        assert(old[1] and old[2] and #old[1] <= 9 and #old[2] <= 14)
        assert(string.match(old[1], "^%d+$") and string.match(old[2], "^%d+$"))
        credit, last = tonumber(old[1]), tonumber(old[2])
        assert(credit <= capacity)
    end
    local elapsed = math.max(0, now - last)
    local horizon = math.ceil(capacity / rpm)
    credit = math.min(capacity, credit + math.min(elapsed, horizon) * rpm)
    local skew = math.max(0, last - now)
    local wait = 0
    if credit < cost then
        wait = skew + math.ceil((cost - credit) / rpm)
    end
    return {credit = credit, ms = now + skew, ttl = horizon + skew + 1000, wait = wait}
end

local tenant = inspect(KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2]))
local api = inspect(KEYS[2], tonumber(ARGV[3]), tonumber(ARGV[4]))
local wait = math.max(tenant.wait, api.wait)
if wait > 0 then
    return math.min(60, math.ceil(wait / 1000))
end
local function debit(key, bucket)
    redis.call("HSET", key, "credit", bucket.credit - cost, "ms", bucket.ms)
    redis.call("PEXPIRE", key, bucket.ttl)
end
debit(KEYS[1], tenant)
debit(KEYS[2], api)
return 0
"""


def bucket_keys(identity: Identity) -> tuple[str, str]:
    prefix = f"rl:{{{identity.tenant_id}}}:v{identity.version}"
    return f"{prefix}:tenant", f"{prefix}:key:{identity.key_id}"


class RateLimiter:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def admit(self, identity: Identity) -> None:
        try:
            wait = await self.redis.eval(
                BUCKETS,
                2,
                *bucket_keys(identity),
                identity.tenant_rpm,
                identity.tenant_burst,
                identity.key_rpm,
                identity.key_burst,
            )
            if type(wait) is not int or not 0 <= wait <= 60:
                raise ValueError("Invalid admission result")
        except Exception:
            raise GatewayError(503, "limiter_unavailable", "Admission unavailable.") from None
        if wait:
            raise GatewayError(429, "rate_limit_exceeded", "Rate limit exceeded.", retry_after=wait)
