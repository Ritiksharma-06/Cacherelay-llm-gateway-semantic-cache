from redis.asyncio import BlockingConnectionPool, Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from app.core.config import Settings


def create_redis(settings: Settings) -> Redis:
    # Short cache polls and quota checks can overlap. Bound pool waiting instead
    # of immediately failing admission when every connection is momentarily busy.
    pool = BlockingConnectionPool.from_url(
        settings.redis_url.get_secret_value(),
        timeout=settings.redis_socket_timeout_seconds,
        max_connections=settings.redis_max_connections,
        socket_connect_timeout=settings.redis_connect_timeout_seconds,
        socket_timeout=settings.redis_socket_timeout_seconds,
        retry=Retry(NoBackoff(), 0),
    )
    return Redis.from_pool(pool)
