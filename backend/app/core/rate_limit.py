"""Thread-safe in-memory sliding-window rate limiter for authentication endpoints.

Note: Suitable for single-instance local development and tests. For multi-replica
deployments, swap the backing store for Redis in Phase 4/8.
"""

import math
import threading
import time
from collections import defaultdict, deque

from app.core.exceptions import RateLimitExceededError


class SlidingWindowRateLimiter:
    """Tracks request timestamps per key inside a configurable rolling window."""

    def __init__(self, *, max_keys: int = 10_000) -> None:
        self._lock = threading.Lock()
        self._max_keys = max_keys
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, *, max_attempts: int, window_seconds: int) -> None:
        """Record an attempt for key or raise RateLimitExceededError if over quota."""
        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            if len(self._events) > self._max_keys:
                stale_keys = [k for k, dq in self._events.items() if not dq or dq[-1] <= cutoff]
                for k in stale_keys:
                    del self._events[k]

            bucket = self._events[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= max_attempts:
                retry_after = max(1, math.ceil(window_seconds - (now - bucket[0])))
                raise RateLimitExceededError(retry_after_seconds=retry_after)

            bucket.append(now)

    def reset(self) -> None:
        """Clear all recorded rate-limit buckets (used by automated tests)."""
        with self._lock:
            self._events.clear()


auth_rate_limiter = SlidingWindowRateLimiter()
