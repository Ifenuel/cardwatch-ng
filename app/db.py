"""Database engine and session helpers.

The hosted database allows twenty connections in total, and a serverless host
runs several short lived instances of this service. Each instance keeps two
connections open and may open two more under load, so four instances use
sixteen of the twenty and there is room to spare. A request waits up to six
seconds for a free connection; if none comes free the service answers 503 and
says the charge was not made, which a client can retry.

Every statement is capped at eight seconds. A slow query gives up rather than
holding a connection until the platform kills the worker.
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import get_settings

Base = declarative_base()

_engine = None
_session_factory = None

STATEMENT_TIMEOUT_MS = 8000
CONNECT_TIMEOUT_S = 5
POOL_SIZE = 2
MAX_OVERFLOW = 2
POOL_TIMEOUT_S = 6
POOL_RECYCLE_S = 280


def get_engine():
    global _engine
    if _engine is None:
        url = get_settings().database_url
        if url.startswith("sqlite"):
            _engine = create_engine(
                url,
                future=True,
                pool_pre_ping=True,
                connect_args={"check_same_thread": False, "timeout": 10},
            )

            @event.listens_for(_engine, "connect")
            def _sqlite_pragmas(connection, _record):
                cursor = connection.cursor()
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
                cursor.execute("PRAGMA busy_timeout=10000")
                cursor.close()
        else:
            _engine = create_engine(
                url,
                future=True,
                pool_pre_ping=True,
                pool_size=POOL_SIZE,
                max_overflow=MAX_OVERFLOW,
                pool_timeout=POOL_TIMEOUT_S,
                pool_recycle=POOL_RECYCLE_S,
                connect_args={"connect_timeout": CONNECT_TIMEOUT_S},
            )

            @event.listens_for(_engine, "connect")
            def _postgres_timeout(connection, _record):
                cursor = connection.cursor()
                cursor.execute(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}")
                cursor.close()
    return _engine


def get_session_factory():
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _session_factory


def get_db():
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def reset_engine() -> None:
    """Tests point the engine at a new database."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
