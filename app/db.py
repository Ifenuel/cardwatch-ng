"""Database engine and session helpers.

On a serverless host each instance is short lived and there may be many of
them, so a fixed pool per instance soon runs the database out of connections.
Postgres is therefore used with one connection per request, closed straight
away, and every statement is capped at eight seconds so one slow query cannot
hold a worker until the platform kills it. SQLite keeps a small pool because
it is a single file on one machine.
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
                connect_args={
                    "connect_timeout": CONNECT_TIMEOUT_S,
                    "options": f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
                },
            )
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
