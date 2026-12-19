"""Simple in-process sliding-window rate limiter.

Suitable for a single API instance. For multiple instances behind a load balancer,
replace the storage with a shared store (e.g. Redis) keeping the same interface.
"""

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import settings
from app.core.exceptions import RateLimitExceeded


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window_seconds:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def rate_limit(scope: str, per_minute_setting: str):
    """FastAPI dependency factory: limits requests per client IP for a named scope."""

    def _dependency(request: Request) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return
        limit = int(getattr(settings, per_minute_setting))
        key = f"{scope}:{client_ip(request)}"
        if not limiter.hit(key, limit):
            raise RateLimitExceeded("Too many requests, please slow down")

    return _dependency
