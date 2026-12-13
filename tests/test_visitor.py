"""A visitor can put a card in, and the number never reaches the database."""

from sqlalchemy import select

from app.models import CardToken
from app.visitor import luhn_ok, network_of

VISA_TEST = "4111111111111111"


def test_luhn_accepts_a_test_number():
    assert luhn_ok(VISA_TEST)
    assert not luhn_ok("4111111111111112")


def test_networks_are_named():
    assert network_of(VISA_TEST) == "Visa"
    assert network_of("5555555555554444") == "Mastercard"
    assert network_of("5061000000000000") == "Verve"


def test_bad_number_is_refused_and_nothing_is_saved(client, db):
    response = client.post(
        "/try",
        data={"card_number": "4111111111111112", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "CIT", "entry_mode": "token"},
    )
    assert response.status_code == 422
    assert "check digit" in response.text
    assert db.scalars(select(CardToken)).all() == []


def test_cardholder_charge_on_a_visitor_card_is_approved(client, db):
    response = client.post(
        "/try",
        data={"card_number": VISA_TEST, "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "CIT", "entry_mode": "contactless"},
    )
    assert response.status_code == 200
    assert "APPROVE" in response.text
    assert VISA_TEST not in response.text
    assert "1111" in response.text

    card = db.scalar(select(CardToken).where(CardToken.token == "tok_visit_1111"))
    assert card is not None and card.last4 == "1111"


def test_merchant_charge_on_a_visitor_card_has_no_mandate(client, db):
    response = client.post(
        "/try",
        data={"card_number": VISA_TEST, "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "MIT", "entry_mode": "token"},
    )
    assert "DECLINE" in response.text
    assert "NO_MANDATE" in response.text
