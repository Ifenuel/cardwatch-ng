"""One bank never sees the cards of another bank."""
import pytest

from app.config import reset_settings_cache
from app.models import Bank, BankUser, CardToken
from app.security import hash_password

PASSWORD = "Str0ngPass2026!"


@pytest.fixture
def two_banks(monkeypatch, session_factory):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("PUBLIC_DEMO", "0")
    reset_settings_cache()
    with session_factory() as db:
        first = Bank(name="First Bank")
        second = Bank(name="Second Bank")
        db.add_all([first, second])
        db.commit()
        db.add_all(
            [
                BankUser(bank_id=first.id, email="one@first.ng", password_hash=hash_password(PASSWORD), role="admin"),
                BankUser(bank_id=second.id, email="two@second.ng", password_hash=hash_password(PASSWORD), role="admin"),
                CardToken(bank_id=first.id, token="tok_first_bank", last4="1111", status="active"),
                CardToken(bank_id=second.id, token="tok_second_bank", last4="2222", status="active"),
            ]
        )
        db.commit()
    yield {"first": "one@first.ng", "second": "two@second.ng"}
    reset_settings_cache()


def _sign_in(client, email):
    answer = client.post("/login", data={"email": email, "password": PASSWORD}, follow_redirects=False)
    assert answer.status_code == 303


def test_the_card_list_shows_only_this_banks_cards(client, two_banks):
    _sign_in(client, two_banks["first"])
    page = client.get("/cards").text
    assert "tok_first_bank" in page
    assert "tok_second_bank" not in page


def test_a_card_of_another_bank_cannot_be_frozen(client, two_banks, session_factory):
    _sign_in(client, two_banks["first"])
    client.post("/cards/tok_second_bank/freeze", follow_redirects=False)
    with session_factory() as db:
        other = db.query(CardToken).filter(CardToken.token == "tok_second_bank").one()
        assert other.status == "active"


def test_the_guard_screen_shows_only_this_banks_cards(client, two_banks):
    _sign_in(client, two_banks["second"])
    page = client.get("/guard").text
    assert "2222" in page
    assert "1111" not in page
