"""Cold start for a serverless host.

Vercel gives the function a writable /tmp and nothing else, so the app
builds a SQLite file there and loads the two CSV files. On Docker and CI
Alembic owns the schema instead, and this is a no-op when tables exist.
"""
from __future__ import annotations

import threading

from .seed import ensure_schema, seed

_lock = threading.Lock()
_done = False


def ready() -> None:
    global _done
    with _lock:
        if _done:
            return
        ensure_schema()
        try:
            seed()
        except Exception as exc:  # the data may already be loaded
            print(f"bootstrap seed skipped: {type(exc).__name__}: {exc}")
        _done = True
