"""A bank install keeps its screens behind an officer sign in."""
import pytest

from app.config import reset_settings_cache
from app.models import Bank, BankUser
from app.security import hash_password

PASSWORD = "Str0ngPass2026!"


@pytest.fixture
def bank_install(monkeypatch, session_factory):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("PUBLIC_DEMO", "0")
    reset_settings_cache()
    with session_factory() as db:
        bank = Bank(name="Test Microfinance Bank")
        db.add(bank)
        db.commit()
        db.add(
            BankUser(
                bank_id=bank.id,
                email="ops@testbank.ng",
                password_hash=hash_password(PASSWORD),
                role="admin",
            )
        )
        db.commit()
    yield
    reset_settings_cache()


def test_a_stranger_is_sent_to_the_sign_in_page(client, bank_install):
    answer = client.get("/desk", follow_redirects=False)
    assert answer.status_code == 303
    assert answer.headers["location"] == "/login"


def test_a_wrong_password_is_refused(client, bank_install):
    answer = client.post("/login", data={"email": "ops@testbank.ng", "password": "wrong-one"})
    assert answer.status_code == 401
    assert "not correct" in answer.text
    assert client.get("/desk", follow_redirects=False).status_code == 303


def test_the_officer_gets_in_and_can_sign_out(client, bank_install):
    answer = client.post("/login", data={"email": "ops@testbank.ng", "password": PASSWORD}, follow_redirects=False)
    assert answer.status_code == 303
    assert answer.headers["location"] == "/desk"
    assert client.get("/desk").status_code == 200
    assert client.get("/cards").status_code == 200

    page = client.get("/desk").text
    token = page.split('name="csrf_token" value="')[1].split('"')[0]
    client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
    assert client.get("/desk", follow_redirects=False).status_code == 303


def test_the_public_demo_needs_no_sign_in(client):
    assert client.get("/desk").status_code == 200
