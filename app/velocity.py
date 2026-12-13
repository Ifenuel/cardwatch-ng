"""Velocity counters.

Redis holds the windows when it is configured. When Redis is configured
but unreachable, the store reports itself unavailable and the guard fails
closed for merchant initiated charges. When REDIS_URL is "memory://" the
counters live in this process, which is a development option only.
"""
from __future__ import annotations

import secrets
import threading
import time
from collections import deque

# Counter keys that belong to the lab. A replay clears these so the same
# seed gives the same numbers, and leaves every other key alone.
LAB_MARKERS = (
    "_lab_",
    "_probe_",
    "_bin_",
    "_3ds_",
    "MRCH-LAB",
    "MRCH-TEST",
    "MRCH-BIN",
    "MRCH-3DS",
    "MRCH-SUB",
)


class UnavailableStore:
    available = False

    def hit(self, key: str, window_seconds: int, now: float) -> int:
        raise RuntimeError("counter store unavailable")

    def distinct(self, key: str, member: str, window_seconds: int, now: float) -> int:
        raise RuntimeError("counter store unavailable")

    def reset_lab(self) -> None:
        return None

    def close(self) -> None:
        return None


class MemoryStore:
    available = True

    def __init__(self) -> None:
        self._events: dict[str, deque] = {}
        self._distinct: dict[str, dict[str, float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, window_seconds: int, now: float) -> int:
        cutoff = now - window_seconds
        with self._lock:
            queue = self._events.setdefault(key, deque())
            while queue and queue[0] <= cutoff:
                queue.popleft()
            queue.append(now)
            return len(queue)

    def distinct(self, key: str, member: str, window_seconds: int, now: float) -> int:
        cutoff = now - window_seconds
        with self._lock:
            seen = self._distinct.setdefault(key, {})
            for old in [m for m, ts in seen.items() if ts <= cutoff]:
                del seen[old]
            seen[member] = now
            return len(seen)

    def reset_lab(self) -> None:
        with self._lock:
            for table in (self._events, self._distinct):
                for key in [key for key in table if any(marker in key for marker in LAB_MARKERS)]:
                    del table[key]

    def close(self) -> None:
        return None


class RedisStore:
    def __init__(self, url: str) -> None:
        import redis

        self.client = redis.from_url(url, socket_connect_timeout=0.3, socket_timeout=0.3)
        self.client.ping()
        self.available = True

    def _mark_down(self, exc: Exception) -> None:
        self.available = False
        raise RuntimeError("redis unavailable") from exc

    def hit(self, key: str, window_seconds: int, now: float) -> int:
        cutoff = now - window_seconds
        member = f"{now:.6f}:{secrets.token_hex(4)}"
        try:
            pipe = self.client.pipeline()
            pipe.zremrangebyscore(key, 0, cutoff)
            pipe.zadd(key, {member: now})
            pipe.zcard(key)
            pipe.expire(key, window_seconds + 60)
            return int(pipe.execute()[2])
        except Exception as exc:
            self.available = False
            raise RuntimeError("redis unavailable") from exc

    def distinct(self, key: str, member: str, window_seconds: int, now: float) -> int:
        cutoff = now - window_seconds
        try:
            pipe = self.client.pipeline()
            pipe.zremrangebyscore(key, 0, cutoff)
            pipe.zadd(key, {member: now})
            pipe.zcard(key)
            pipe.expire(key, window_seconds + 60)
            return int(pipe.execute()[2])
        except Exception as exc:
            self.available = False
            raise RuntimeError("redis unavailable") from exc

    def reset_lab(self) -> None:
        try:
            for key in self.client.scan_iter("vel:*"):
                name = key.decode() if isinstance(key, bytes) else key
                if any(marker in name for marker in LAB_MARKERS):
                    self.client.delete(key)
        except Exception as exc:
            self.available = False
            raise RuntimeError("redis unavailable") from exc

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass


_store = None
_store_lock = threading.Lock()


def get_store():
    global _store
    from .config import get_settings

    with _store_lock:
        if _store is None:
            url = get_settings().redis_url
            if url == "memory://":
                _store = MemoryStore()
            elif url:
                try:
                    _store = RedisStore(url)
                except Exception:
                    _store = UnavailableStore()
            else:
                _store = UnavailableStore()
        if isinstance(_store, RedisStore) and not _store.available:
            # The store went down earlier. Try it again before failing closed,
            # so the service recovers when Redis comes back.
            try:
                _store.client.ping()
                _store.available = True
            except Exception:
                pass
        return _store


def reset_store() -> None:
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
        _store = None


class InMemoryRateLimiter:
    """Used only when the counter store is not available."""

    def __init__(self) -> None:
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window: int = 60) -> bool:
        now = time.monotonic()
        with self._lock:
            queue = self._hits.setdefault(key, deque())
            while queue and queue[0] <= now - window:
                queue.popleft()
            if len(queue) >= limit:
                return False
            queue.append(now)
            return True


local_limiter = InMemoryRateLimiter()
