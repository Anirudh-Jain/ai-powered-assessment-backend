"""In-memory sliding-window rate limits.

Counts live in this process, which is enough for a single instance. Running
several instances would need a shared store such as Redis.
"""

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException


class RateLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str = "global") -> None:
        """Raise HTTP 429 if the key has used up its allowance."""
        with self._lock:
            hits = self._prune(key)
            if len(hits) >= self.limit:
                retry_after = int(self.window - (time.monotonic() - hits[0])) + 1
                raise HTTPException(
                    status_code=429,
                    detail="Too many requests. Please wait and try again.",
                    headers={"Retry-After": str(retry_after)},
                )
            if not hits:
                del self._hits[key]

    def record(self, key: str = "global") -> None:
        with self._lock:
            self._prune(key).append(time.monotonic())

    def hit(self, key: str = "global") -> None:
        self.check(key)
        self.record(key)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def _prune(self, key: str) -> deque[float]:
        hits = self._hits[key]
        cutoff = time.monotonic() - self.window
        while hits and hits[0] <= cutoff:
            hits.popleft()
        return hits


# Requests arrive through the Next.js server, so client IPs are not reliable
# keys. Logins are keyed by email and count only failures.
login_failures = RateLimiter(limit=10, window_seconds=15 * 60)
registrations = RateLimiter(limit=60, window_seconds=60 * 60)
demo_sessions = RateLimiter(limit=60, window_seconds=60 * 60)
question_generation = RateLimiter(limit=15, window_seconds=60 * 60)
source_reads = RateLimiter(limit=15, window_seconds=60 * 60)
