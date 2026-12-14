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

    card = db.scalar(select(CardToken).where(CardToken.customer_id == "visitor"))
    assert card is not None
    # nothing of the number is kept in the row, not even the last four
    assert card.last4 == "----"
    assert "1111" not in card.token
    assert card.token.startswith("tok_visit_")


def test_merchant_charge_on_a_visitor_card_has_no_mandate(client, db):
    response = client.post(
        "/try",
        data={"card_number": VISA_TEST, "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "MIT", "entry_mode": "token"},
    )
    assert "DECLINE" in response.text
    assert "NO_MANDATE" in response.text


def test_two_strangers_get_two_names_for_the_same_test_card(client, db):
    """Two people testing the same number must not look like one card."""
    for _ in range(2):
        answer = client.post(
            "/try",
            data={"card_number": "4111111111111111", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "CIT", "entry_mode": "contactless"},
        )
        assert answer.status_code == 200
        client.cookies.clear()
    tokens = {row.token for row in db.scalars(select(CardToken).where(CardToken.customer_id == "visitor")).all()}
    assert len(tokens) == 2


def test_one_visitor_keeps_the_same_name_for_a_second_test(client, db):
    for _ in range(2):
        answer = client.post(
            "/try",
            data={"card_number": "4111111111111111", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "CIT", "entry_mode": "contactless"},
        )
        assert answer.status_code == 200
    assert db.query(CardToken).filter(CardToken.customer_id == "visitor").count() == 1


def test_a_visitor_card_never_appears_on_a_list_page(client, loaded, db):
    client.post(
        "/try",
        data={"card_number": "4111111111111111", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "CIT", "entry_mode": "contactless"},
    )
    token = db.scalar(select(CardToken).where(CardToken.customer_id == "visitor")).token
    for page in ["/cards", "/guard", "/sandbox"]:
        body = client.get(page).text
        assert token not in body, f"{token} listed on {page}"
        assert "tok_visit_" not in body, f"a visitor token shape is listed on {page}"
