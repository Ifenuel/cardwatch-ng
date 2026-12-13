import os

os.environ["APP_ENV"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-only-for-tests"
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["REDIS_URL"] = "memory://"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.data import ensure_sandbox, load_all
from app.db import Base, get_db
from app.csrf import token_for
from app.main import app
from app.velocity import reset_store


@pytest.fixture(autouse=True)
def _fresh_counters():
    reset_store()
    yield
    reset_store()


@pytest.fixture
def engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def db(session_factory):
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def loaded(session_factory):
    reset_store()
    with session_factory() as session:
        load_all(session)
        ensure_sandbox(session)
    return session_factory


class FormClient(TestClient):
    """A client that sends the form token, as a real page does."""

    def post(self, url, **kwargs):
        if kwargs.get("json") is None:
            data = kwargs.get("data")
            data = dict(data) if isinstance(data, dict) else {}
            data.setdefault("csrf_token", token_for(self.cookies.get("cw_session")))
            kwargs["data"] = data
        return super().post(url, **kwargs)


@pytest.fixture
def client(session_factory):
    def override():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override
    reset_store()
    with FormClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    reset_store()


@pytest.fixture
def browser(client, loaded):
    """A client with an anonymous session cookie, as the screens issue it."""
    client.get("/")
    return client
