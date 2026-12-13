"""Database engine and session helpers.

The hosted database allows twenty connections in total and the host runs
several short lived instances of this service. Holding a pool of connections
per instance uses that allowance up and then refuses everything, so a
connection is opened for one request and closed the moment the request ends.
Concurrent requests, not instances, are what count against the limit.

Every statement is capped at eight seconds. A slow query gives up rather than
holding a connection until the platform kills the worker. If the database
refuses a connection the service answers 503 and says nothing was charged.
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import NullPool

from .config import get_settings

Base = declarative_base()

_engine = None
_session_factory = None

STATEMENT_TIMEOUT_MS = 8000
CONNECT_TIMEOUT_S = 5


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
                poolclass=NullPool,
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
