"""Per-zone token bucket rate limiting (design §5.4: 20 req/s per zone)."""

import time
from collections.abc import Callable


class TokenBucket:
    def __init__(
        self,
        rate: float,
        capacity: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._rate = rate
        self._capacity = capacity
        self._tokens = capacity
        self._clock = clock
        self._sleep = sleep
        self._last = clock()

    def _refill(self) -> None:
        now = self._clock()
        self._tokens = min(self._capacity, self._tokens + (now - self._last) * self._rate)
        self._last = now

    def acquire(self) -> None:
        self._refill()
        if self._tokens < 1:
            self._sleep((1 - self._tokens) / self._rate)
            self._refill()
        self._tokens -= 1


class RateLimiter:
    """One TokenBucket per zone."""

    def __init__(self, rate: float = 20, capacity: float = 20, clock=time.monotonic, sleep=time.sleep):
        self._args = (rate, capacity, clock, sleep)
        self._buckets: dict[str, TokenBucket] = {}

    def acquire(self, zone: str) -> None:
        bucket = self._buckets.get(zone)
        if bucket is None:
            bucket = self._buckets[zone] = TokenBucket(*self._args)
        bucket.acquire()
