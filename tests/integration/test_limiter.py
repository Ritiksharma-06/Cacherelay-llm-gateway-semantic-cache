from dataclasses import replace
from uuid import uuid4

import pytest
from redis.typing import EncodableT, FieldT

from app.coordination.limiter import RateLimiter, bucket_keys
from app.core.errors import GatewayError
from app.core.lifespan import Resources
from app.db.identity import Identity

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


async def test_two_buckets_refill_and_skew(resources: Resources) -> None:
    limiter = RateLimiter(resources.redis)
    redis = resources.redis
    first = Identity(uuid4(), uuid4(), "member", frozenset(), 1, 1, 2, 2, 1)
    second = replace(first, key_id=uuid4())
    tenant, key = bucket_keys(first)
    _, other = bucket_keys(second)
    try:
        await limiter.admit(first)
        assert 119000 < await redis.pttl(tenant) <= 121000
        assert 29000 < await redis.pttl(key) <= 31000
        before = await redis.hgetall(tenant)
        with pytest.raises(GatewayError) as denied:
            await limiter.admit(first)
        assert denied.value.status == 429
        assert denied.value.retry_after in (29, 30)
        assert await redis.hgetall(tenant) == before
        await limiter.admit(second)
        # Advance only the key bucket through its full refill horizon.
        await redis.hincrby(key, "ms", -30000)
        before = await redis.hgetall(key)
        with pytest.raises(GatewayError) as denied:
            await limiter.admit(first)
        assert denied.value.retry_after in (59, 60)
        assert await redis.hgetall(key) == before
        # Refill tenant without sleeping, then simulate a wall clock rollback.
        await redis.hincrby(tenant, "ms", -120000)
        await limiter.admit(first)
        await redis.hincrby(key, "ms", 120000)
        with pytest.raises(GatewayError) as denied:
            await limiter.admit(first)
        assert denied.value.retry_after == 60
    finally:
        await redis.delete(tenant, key, other)


@pytest.mark.parametrize(
    "corrupt",
    [
        None,
        {"broken": 1},
        {"credit": 120000, "ms": "99999999999999999999"},
        {"credit": "75000.5", "ms": 0},
    ],
)
async def test_invalid_bucket_does_not_debit_tenant(
    resources: Resources, corrupt: dict[FieldT, EncodableT] | None
) -> None:
    limiter = RateLimiter(resources.redis)
    user = Identity(uuid4(), uuid4(), "member", frozenset(), 1, 1, 2, 1, 2)
    tenant, key = bucket_keys(user)
    if corrupt is None:
        await resources.redis.set(key, "invalid-type", ex=60)
    else:
        await resources.redis.hset(key, mapping=corrupt)
        await resources.redis.expire(key, 60)
    before = await resources.redis.dump(key)
    try:
        with pytest.raises(GatewayError) as failed:
            await limiter.admit(user)
        assert failed.value.status == 503
        assert not await resources.redis.exists(tenant)
        assert await resources.redis.dump(key) == before
    finally:
        await resources.redis.delete(tenant, key)
