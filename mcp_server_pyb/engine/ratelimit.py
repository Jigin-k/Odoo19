import threading
import time


class Bucket:

    __slots__ = ("capacity", "refill_per_sec", "level", "updated")

    def __init__(self, capacity, refill_per_sec, level=None, updated=None):
        self.capacity = float(capacity)
        self.refill_per_sec = float(refill_per_sec)
        self.level = self.capacity if level is None else float(level)
        self.updated = time.time() if updated is None else float(updated)

    def _refill(self, now):
        if now > self.updated:
            self.level = min(self.capacity,
                             self.level + (now - self.updated) * self.refill_per_sec)
            self.updated = now

    def consume(self, tokens=1.0, now=None):
        now = time.time() if now is None else now
        self._refill(now)
        if self.level >= tokens:
            self.level -= tokens
            return True, 0.0, self.level
        deficit = tokens - self.level
        retry_after = deficit / self.refill_per_sec if self.refill_per_sec else float("inf")
        return False, retry_after, self.level

    def as_state(self):
        return {"level": self.level, "updated": self.updated}


class SlidingWindowLimiter:

    __slots__ = ("_window", "_buckets", "_lock", "_last_sweep")

    def __init__(self, window_seconds):
        self._window = float(window_seconds)
        self._buckets = {}
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def _sweep_locked(self, now, cutoff):
        if now - self._last_sweep < self._window:
            return
        self._last_sweep = now
        self._buckets = {
            key: live
            for key, live in (
                (key, [t for t in stamps if t > cutoff])
                for key, stamps in self._buckets.items()
            )
            if live
        }

    def is_limited(self, key, cap):
        with self._lock:
            now = time.monotonic()
            cutoff = now - self._window
            live = [t for t in self._buckets.get(key, ()) if t > cutoff]
            self._sweep_locked(now, cutoff)
            if len(live) >= cap:
                self._buckets[key] = live
                return True
            live.append(now)
            self._buckets[key] = live
            return False

    def clear(self):
        with self._lock:
            self._buckets.clear()
            self._last_sweep = time.monotonic()


def bucket_from_policy(limit_per_minute, burst=None, state=None):
    per_minute = max(1, int(limit_per_minute or 60))
    capacity = int(burst) if burst else per_minute
    refill = per_minute / 60.0
    state = state or {}
    return Bucket(capacity, refill, state.get("level"), state.get("updated"))
