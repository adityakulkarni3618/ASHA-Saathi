"""Sliding-window rate limiter with optional Redis backend for multi-instance deployments.

Uses Redis sorted-sets when REDIS_URL is configured (and `redis` is installed), falling back
gracefully to a bounded in-memory sliding window for single-node / test runs.
"""
import time
import uuid
from collections import defaultdict, deque

from fastapi import HTTPException

from .config import get_settings

_hits: dict[str, deque[float]] = defaultdict(deque)
_call_count = 0
_redis_client = None
_redis_checked = False


def _get_redis():
    global _redis_client, _redis_checked
    if _redis_checked:
        return _redis_client
    _redis_checked = True
    url = get_settings().redis_url.strip()
    if not url:
        return None
    try:
        import redis  # type: ignore

        client = redis.Redis.from_url(url, socket_connect_timeout=1.5, socket_timeout=1.5)
        client.ping()
        _redis_client = client
    except Exception:
        _redis_client = None
    return _redis_client


def _prune(now: float, max_age: int = 3600):
    stale = [k for k, q in _hits.items() if not q or (now - q[-1]) > max_age]
    for k in stale:
        del _hits[k]


def check(key: str, limit: int, window_s: int):
    client = _get_redis()
    if client is not None:
        try:
            now_ms = int(time.time() * 1000)
            rkey = f"rl:{key}"
            pipe = client.pipeline()
            pipe.zremrangebyscore(rkey, 0, now_ms - window_s * 1000)
            pipe.zcard(rkey)
            pipe.zadd(rkey, {f"{now_ms}:{uuid.uuid4().hex[:8]}": now_ms})
            pipe.expire(rkey, window_s + 5)
            _, current, _, _ = pipe.execute()
            if int(current) >= limit:
                raise HTTPException(429, "Too many attempts. Please wait a minute.")
            return
        except HTTPException:
            raise
        except Exception:
            pass  # fall back to local limiter if Redis blips

    global _call_count
    now = time.monotonic()
    _call_count += 1
    if _call_count % 200 == 0 or len(_hits) > 5000:
        _prune(now)
    q = _hits[key]
    while q and now - q[0] > window_s:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts. Please wait a minute.")
    q.append(now)


def reset():
    _hits.clear()
    global _redis_checked, _redis_client
    _redis_checked = False
    _redis_client = None
