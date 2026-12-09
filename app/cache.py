import json
import logging
import time
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import get_settings

logger = logging.getLogger(__name__)
_redis: Redis | None = None
_redis_checked_at = 0.0
_redis_healthy = False


async def get_redis() -> Redis | None:
    global _redis, _redis_checked_at, _redis_healthy
    settings = get_settings()
    if not settings.cache_url:
        return None
    if _redis is None:
        _redis = Redis.from_url(settings.cache_url, decode_responses=True, socket_timeout=1)
    if _redis_checked_at and time.monotonic() - _redis_checked_at < 5:
        return _redis if _redis_healthy else None
    try:
        await _redis.ping()
        _redis_healthy = True
    except RedisError:
        _redis_healthy = False
        logger.warning("Redis unavailable; continuing without shared cache")
        return None
    finally:
        _redis_checked_at = time.monotonic()
    return _redis


async def close_redis() -> None:
    global _redis, _redis_checked_at, _redis_healthy
    if _redis is not None:
        await _redis.aclose()
        _redis = None
        _redis_checked_at = 0
        _redis_healthy = False


async def cache_get(key: str) -> Any | None:
    client = await get_redis()
    if client is None:
        return None
    try:
        value = await client.get(key)
        return json.loads(value) if value else None
    except (RedisError, json.JSONDecodeError):
        logger.warning("Redis cache read failed")
        return None


async def cache_set(key: str, value: Any, ttl: int = 60) -> None:
    client = await get_redis()
    if client is not None:
        try:
            await client.set(key, json.dumps(value, default=str), ex=ttl)
        except (RedisError, TypeError, ValueError):
            logger.warning("Redis cache write failed")
