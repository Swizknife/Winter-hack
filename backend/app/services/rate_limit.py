"""In-process token buckets (API.md §1 rate limits). Owner: M2.

Per process: with `uvicorn --workers 2` each worker keeps its own buckets, so the effective limit
is up to 2x. Acceptable for the MVP demo (logged in backend/m2-work.md, O15).
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable


class TokenBucket:
    """`capacity` tokens per key, refilled continuously at `capacity / period_s` per second."""

    def __init__(
        self,
        capacity: int,
        period_s: float,
        *,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if capacity < 1 or period_s <= 0:
            raise ValueError("capacity must be >= 1 and period_s > 0")
        self._capacity = float(capacity)
        self._rate = capacity / period_s
        self._max_keys = max_keys
        self._clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last refill)
        self._lock = threading.Lock()

    def take(self, key: str) -> int:
        """Consume one token. Returns 0 if allowed, else whole seconds until one is available."""
        with self._lock:
            now = self._clock()
            tokens, last = self._buckets.get(key, (self._capacity, now))
            tokens = min(self._capacity, tokens + (now - last) * self._rate)
            if tokens >= 1:
                self._buckets[key] = (tokens - 1, now)
                self._evict(now)
                return 0
            self._buckets[key] = (tokens, now)
            return max(1, math.ceil((1 - tokens) / self._rate))

    def _evict(self, now: float) -> None:
        """Bound memory: drop keys whose bucket would already be full again."""
        if len(self._buckets) <= self._max_keys:
            return
        full_after = self._capacity / self._rate
        for key in [k for k, (_, last) in self._buckets.items() if now - last >= full_after]:
            del self._buckets[key]
        while len(self._buckets) > self._max_keys:  # still too many: drop the oldest
            del self._buckets[min(self._buckets, key=lambda k: self._buckets[k][1])]
