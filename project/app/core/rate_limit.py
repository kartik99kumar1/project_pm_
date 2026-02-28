"""
Rate-limiter middleware using Redis (production) or in-memory (local).
"""
from __future__ import annotations

import time
from collections import defaultdict
from typing import Dict, Tuple

from fastapi import HTTPException, Request, status

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# ── In-memory fallback (local dev) ─────────────────────────────────
_mem_store: Dict[str, Tuple[int, float]] = defaultdict(lambda: (0, 0.0))


async def _check_rate_limit_memory(key: str, limit: int, window: int = 60) -> None:
    count, window_start = _mem_store[key]
    now = time.time()
    if now - window_start > window:
        _mem_store[key] = (1, now)
        return
    if count >= limit:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit exceeded")
    _mem_store[key] = (count + 1, window_start)


# ── Redis rate limiter ─────────────────────────────────────────────
_redis_pool = None


async def _get_redis():
    global _redis_pool
    if _redis_pool is None:
        import redis.asyncio as aioredis
        _redis_pool = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    return _redis_pool


async def _check_rate_limit_redis(key: str, limit: int, window: int = 60) -> None:
    r = await _get_redis()
    pipe = r.pipeline()
    pipe.incr(key)
    pipe.ttl(key)
    count, ttl = await pipe.execute()
    if ttl == -1:
        await r.expire(key, window)
    if count > limit:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit exceeded")


async def check_rate_limit(request: Request) -> None:
    """Call in endpoints that need rate limiting."""
    if not settings.RATE_LIMIT_ENABLED:
        return
    # Identify user by JWT sub or IP
    user_id = "anon"
    if hasattr(request.state, "user_id"):
        user_id = request.state.user_id
    else:
        user_id = request.client.host if request.client else "unknown"

    key = f"rl:{user_id}:{int(time.time() // 60)}"
    limit = settings.RATE_LIMIT_PER_MINUTE

    try:
        await _check_rate_limit_redis(key, limit)
    except ImportError:
        await _check_rate_limit_memory(key, limit)
    except Exception:
        # Fail-open in case Redis is down
        logger.warning("Rate-limit check failed; allowing request")
