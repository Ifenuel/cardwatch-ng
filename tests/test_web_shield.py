"""The web purchase shield: second factor, new merchant cap, and per card block."""
import pytest
from sqlalchemy import select

from app import guard
from app.data import ensure_sandbox
from app.models import CardMerchantBlock, CardToken

TOKEN = "tok_sandbox_1881"


@pytest.fixture
def card(db):
    ensure_sandbox(db)
    return db.scalar(select(CardToken).where(CardToken.token == TOKEN))


def charge(**overrides):
    values = dict(
        mti="0100",
        stan="000001",
        pan_token=TOKEN,
        merchant_id="MRCH-WEB-NEW",
        amount=250_000,
        currency="NGN",
        entry_mode="ecom",
        mit_indicator="CIT",
    )
    values.update(overrides)
    return guard.Charge(**values)


def test_a_web_charge_with_no_bank_check_is_declined(db, card):
    answer = guard.authorise(db, charge())
    assert answer.decision == "DECLINE"
    assert answer.reason_codes == [guard.SECOND_FACTOR_MISSING]


def test_a_web_charge_with_a_passed_bank_check_is_approved(db, card):
    answer = guard.authorise(db, charge(three_ds="Y"))
    assert answer.decision == "APPROVE"
    assert answer.reason_codes == []


def test_web_check_accepts_verified_values(db, card):
    for value, index in (("5", "000010"), ("2", "000011")):
        answer = guard.authorise(db, charge(three_ds=value, stan=index))
        assert answer.decision == "APPROVE", value


def test_a_web_charge_with_a_failed_bank_check_is_declined(db, card):
    answer = guard.authorise(db, charge(three_ds="N"))
    assert answer.decision == "DECLINE"
    assert guard.AUTH_FAILED in answer.reason_codes


def test_a_tap_without_three_ds_is_not_treated_as_a_web_charge(db, card):
    answer = guard.authorise(db, charge(entry_mode="contactless", pan_token="tok_sandbox_4242"))
    assert answer.decision == "APPROVE"


def test_first_web_payment_above_the_new_merchant_limit_is_declined(db, card):
    answer = guard.authorise(
        db,
        charge(pan_token="tok_sandbox_4242", merchant_id="MRCH-BIG-NEW", amount=5_000_001, three_ds="Y"),
    )
    assert answer.decision == "DECLINE"
    assert answer.reason_codes == [guard.NEW_MERCHANT_LIMIT]


def test_first_web_payment_at_the_new_merchant_limit_is_approved(db, card):
    answer = guard.authorise(
        db,
        charge(pan_token="tok_sandbox_4242", merchant_id="MRCH-AT-CAP", amount=5_000_000, three_ds="Y"),
    )
    assert answer.decision == "APPROVE"


def test_a_known_merchant_can_be_charged_more_after_a_first_payment(db, card):
    first = guard.authorise(
        db,
        charge(pan_token="tok_sandbox_4242", merchant_id="MRCH-KNOWN", amount=100_000, three_ds="Y", stan="000020"),
    )
    second = guard.authorise(
        db,
        charge(pan_token="tok_sandbox_4242", merchant_id="MRCH-KNOWN", amount=7_000_000, three_ds="Y", stan="000021"),
    )
    assert first.decision == "APPROVE"
    assert second.decision == "APPROVE"


def test_a_merchant_blocked_on_one_card_stays_open_on_another(db, card):
    db.add(CardMerchantBlock(card_token="tok_sandbox_4242", merchant_id="MRCH-STREAM", reason="test"))
    db.commit()
    blocked = guard.authorise(db, charge(pan_token="tok_sandbox_4242", merchant_id="MRCH-STREAM", amount=5_000, three_ds="Y"))
    other = guard.authorise(db, charge(pan_token=TOKEN, merchant_id="MRCH-STREAM", amount=5_000, three_ds="Y", stan="000030"))
    assert blocked.decision == "DECLINE"
    assert blocked.reason_codes == [guard.MERCHANT_BLOCKED]
    assert other.decision == "APPROVE"


def test_block_merchant_on_card_over_the_api(browser, loaded):
    response = browser.post(
        "/v1/cards/tok_sandbox_4242/merchants/MRCH-WEB-PUR/block", json={"reason": "customer did not buy this"}
    )
    assert response.status_code == 200
    assert response.json() == {"card_token": "tok_sandbox_4242", "merchant_id": "MRCH-WEB-PUR", "blocked": True}
    answer = browser.post(
        "/v1/authorise",
        json={
            "stan": "000040",
            "pan_token": "tok_sandbox_4242",
            "merchant_id": "MRCH-WEB-PUR",
            "amount": 5_000,
            "entry_mode": "ecom",
            "mit_indicator": "CIT",
            "three_ds": "Y",
        },
    )
    assert answer.json()["decision"] == "DECLINE"
    assert answer.json()["reason_codes"] == ["MERCHANT_BLOCKED"]


def test_block_merchant_on_missing_card_is_404(browser, loaded):
    response = browser.post("/v1/cards/tok_missing/merchants/MRCH-X/block", json={})
    assert response.status_code == 404
