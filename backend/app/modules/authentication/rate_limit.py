"""Fixed-window counters in Redis. If Redis is unreachable the request is refused."""

import hashlib

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import RateLimited, ServiceUnavailable


async def hit(
    redis: Redis, *, prefix: str, scope: str, subject: str, limit: int, window: int
) -> None:
    # Hashed so that email addresses do not appear in Redis keys.
    digest = hashlib.sha256(subject.encode()).hexdigest()
    key = f"{prefix}:rate:{scope}:{digest}"
    try:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, window, nx=True)
            pipe.ttl(key)
            count, _, ttl = await pipe.execute()
    except RedisError as exc:
        raise ServiceUnavailable from exc
    if count > limit:
        raise RateLimited(headers={"Retry-After": str(max(ttl, 1))})
