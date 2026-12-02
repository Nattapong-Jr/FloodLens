"""Small in-memory limiter for public submissions.

The server listens on 127.0.0.1, so every browser reaches it from the same
address and the limit works as a whole-server cap against runaway scripts,
not as fairness between people.
"""
import threading
import time
from collections import deque


class RateLimiter:
    def __init__(self, limit, window_seconds, clock=time.monotonic):
        if limit < 1 or window_seconds <= 0:
            raise ValueError('limit and window must be positive')
        self.limit, self.window, self.clock = limit, window_seconds, clock
        self.hits = {}
        self.lock = threading.Lock()

    def allow(self, key):
        """Record one attempt. Return (allowed, seconds until the next slot)."""
        now = self.clock()
        with self.lock:
            hits = self.hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False, max(1, int(hits[0] + self.window - now + 0.999))
            hits.append(now)
            # Forget idle clients so the table cannot grow without bound.
            if len(self.hits) > 10000:
                self.hits = {k: v for k, v in self.hits.items() if v and v[-1] > now - self.window}
            return True, 0
