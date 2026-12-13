"""Velocity counters.

Redis keeps the windows when it is reachable. When it is not, the same
interface falls back to process memory so tests and local runs still work.
The caller always passes the event time, so a replay gives the same result.
"""
from __future__ import annotations

import secrets
import threading
from collections import deque


class MemoryVelocityStore:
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
            for old_member in [m for m, ts in seen.items() if ts <= cutoff]:
                del seen[old_member]
            seen[member] = now
            return len(seen)

    def close(self) -> None:
        return None


class RedisVelocityStore:
    def __init__(self, url: str) -> None:
        import redis

        self.client = redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)
        self.client.ping()

    def hit(self, key: str, window_seconds: int, now: float) -> int:
        cutoff = now - window_seconds
        member = f"{now:.6f}:{secrets.token_hex(4)}"
        pipe = self.client.pipeline()
        pipe.zremrangebyscore(key, 0, cutoff)
        pipe.zadd(key, {member: now})
        pipe.zcard(key)
        pipe.expire(key, window_seconds + 60)
        return int(pipe.execute()[2])

    def distinct(self, key: str, member: str, window_seconds: int, now: float) -> int:
        cutoff = now - window_seconds
        pipe = self.client.pipeline()
        pipe.zremrangebyscore(key, 0, cutoff)
        pipe.zadd(key, {member: now})
        pipe.zcard(key)
        pipe.expire(key, window_seconds + 60)
        return int(pipe.execute()[2])

    def close(self) -> None:
        self.client.close()


_store = None
_store_lock = threading.Lock()


def get_store():
    """One store per process. Redis if it answers, memory if it does not."""
    global _store
    with _store_lock:
        if _store is None:
            from .config import get_settings

            url = get_settings().redis_url
            if url:
                try:
                    _store = RedisVelocityStore(url)
                except Exception:
                    print("redis not reachable, using in-process velocity counters")
                    _store = MemoryVelocityStore()
            else:
                _store = MemoryVelocityStore()
        return _store


def reset_store() -> None:
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
        _store = None
