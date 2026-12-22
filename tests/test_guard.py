from datetime import timedelta

import pytest
from sqlalchemy import select

from app import guard
from app.data import ensure_sandbox
from app.models import CardToken, DecisionLog, Mandate, MerchantBlock
from app.timeutil import utcnow
from app.velocity import UnavailableStore

TOKEN = "tok_sandbox_4242"


@pytest.fixture
def card(db):
    ensure_sandbox(db)
    return db.scalar(select(CardToken).where(CardToken.token == TOKEN))


def charge(**overrides):
    values = dict(
        mti="0100",
        stan="000001",
        pan_token=TOKEN,
        merchant_id="MRCH-STREAM",
        amount=250_000,
        currency="NGN",
        entry_mode="ecom",
        mit_indicator="MIT",
    )
    values.update(overrides)
    return guard.Charge(**values)


def new_mandate(db, **overrides):
    values = dict(
        card_token=TOKEN,
        merchant_id="MRCH-MANDATE",
        merchant_name="Stream NG",
        max_amount=500_000,
        period="monthly",
        max_count_per_period=5,
        expires_at=utcnow() + timedelta(days=30),
        status="active",
        notice_sent_at=utcnow() - timedelta(hours=30),
        terms_text="I agree that Stream NG may charge my card up to NGN 5,000 monthly, once.",
        terms_hash="a" * 64,
        agreed_at=utcnow() - timedelta(days=1),
        agreed_channel="online",
    )
    values.update(overrides)
    mandate = Mandate(**values)
    db.add(mandate)
    db.commit()
    db.refresh(mandate)
    return mandate


def test_cardholder_charge_with_a_live_token_is_approved(db, card):
    decision = guard.authorise(db, charge(mit_indicator="CIT", three_ds="Y"))
    assert decision.decision == "APPROVE"
    assert decision.reason_codes == []
    assert decision.latency_ms >= 0


def test_card_not_found_is_declined(db, card):
    decision = guard.authorise(db, charge(pan_token="tok_missing"))
    assert decision.decision == "DECLINE"
    assert decision.reason_codes == [guard.CARD_NOT_FOUND]


def test_frozen_card_is_declined(db, card):
    card.status = "frozen"
    db.commit()
    decision = guard.authorise(db, charge(mit_indicator="CIT"))
    assert decision.reason_codes == [guard.CARD_FROZEN]


def test_blocked_merchant_is_declined(db, card):
    db.add(MerchantBlock(merchant_id="MRCH-STREAM", reason="test"))
    db.commit()
    decision = guard.authorise(db, charge(mit_indicator="CIT"))
    assert decision.reason_codes == [guard.MERCHANT_BLOCKED]


def test_merchant_initiated_charge_without_a_mandate_is_declined(db, card):
    decision = guard.authorise(db, charge(merchant_id="MRCH-NONE"))
    assert decision.decision == "DECLINE"
    assert decision.reason_codes == [guard.NO_MANDATE]


def test_merchant_initiated_charge_with_a_live_mandate_is_approved(db, card):
    mandate = new_mandate(db)
    decision = guard.authorise(db, charge(merchant_id="MRCH-MANDATE"))
    assert decision.decision == "APPROVE"
    assert decision.matched_mandate_id == mandate.id


def test_cancelled_mandate_is_declined(db, card):
    mandate = new_mandate(db)
    mandate.status = "cancelled"
    mandate.cancelled_at = utcnow()
    db.commit()
    decision = guard.authorise(db, charge(merchant_id="MRCH-MANDATE"))
    assert decision.decision == "DECLINE"
    assert guard.MANDATE_CANCELLED in decision.reason_codes


def test_expired_mandate_is_declined(db, card):
    new_mandate(db, expires_at=utcnow() - timedelta(days=1))
    decision = guard.authorise(db, charge(merchant_id="MRCH-MANDATE"))
    assert decision.reason_codes == [guard.MANDATE_EXPIRED]


def test_amount_over_cap_is_declined(db, card):
    new_mandate(db, max_amount=100_000)
    decision = guard.authorise(db, charge(merchant_id="MRCH-MANDATE", amount=100_001))
    assert decision.reason_codes == [guard.AMOUNT_OVER_CAP]


def test_notice_not_sent_is_declined(db, card):
    new_mandate(db, notice_sent_at=None)
    decision = guard.authorise(db, charge(merchant_id="MRCH-MANDATE"))
    assert decision.reason_codes == [guard.NOTICE_NOT_SENT]


def test_frequency_is_enforced(db, card):
    new_mandate(db, max_count_per_period=1)
    first = guard.authorise(db, charge(merchant_id="MRCH-MANDATE"))
    second = guard.authorise(db, charge(merchant_id="MRCH-MANDATE", stan="000002"))
    assert first.decision == "APPROVE"
    assert second.decision == "DECLINE"
    assert second.reason_codes == [guard.FREQUENCY_EXCEEDED]


def test_token_velocity_is_declined(db, card):
    """A real card token, not a sandbox one, trips the limit on the sixth try."""
    from app.models import CardToken

    db.add(CardToken(token="tok_bank_velocity", last4="7788", status="active"))
    db.commit()
    for index in range(6):
        last = guard.authorise(
            db, charge(stan=f"{index:06d}", mit_indicator="CIT", pan_token="tok_bank_velocity", three_ds="Y")
        )
    assert last.decision == "DECLINE"
    assert guard.VELOCITY_EXCEEDED in last.reason_codes


def test_a_live_mandate_is_not_blocked_by_card_velocity(db, card):
    new_mandate(db, max_count_per_period=8)
    decisions = [
        guard.authorise(db, charge(merchant_id="MRCH-MANDATE", stan=f"{index:06d}"))
        for index in range(7)
    ]
    assert all(row.decision == "APPROVE" for row in decisions)


def test_many_cards_at_one_merchant_is_card_testing(db, card):
    for index in range(6):
        token = f"tok_probe_{index}"
        db.add(CardToken(token=token, last4="4242", customer_id="lab", status="active"))
        db.commit()
        last = guard.authorise(
            db,
            charge(pan_token=token, merchant_id="MRCH-TEST", stan=f"{index:06d}", amount=2_000, mit_indicator="CIT", three_ds="Y"),
        )
    assert last.decision == "DECLINE"
    assert guard.SUSPECTED_CARD_TESTING in last.reason_codes


def test_decisions_are_logged_with_latency_and_reasons(db, card):
    guard.authorise(db, charge(merchant_id="MRCH-NONE"))
    row = db.scalars(select(DecisionLog)).one()
    assert row.decision == "DECLINE"
    assert row.reason_codes == [guard.NO_MANDATE]
    assert float(row.latency_ms) >= 0
    assert row.mit_indicator == "MIT"


def test_fail_closed_when_the_counter_store_is_unavailable(db, card, monkeypatch):
    monkeypatch.setattr(guard, "get_store", lambda: UnavailableStore())
    merchant_charge = guard.authorise(db, charge())
    cardholder_charge = guard.authorise(db, charge(mit_indicator="CIT", stan="000002", three_ds="Y"))
    assert merchant_charge.decision == "DECLINE"
    assert merchant_charge.reason_codes == [guard.VELOCITY_EXCEEDED]
    assert cardholder_charge.decision == "APPROVE"
    assert "counter store unavailable" in (cardholder_charge.note or "")


def test_a_mandate_without_the_wording_is_refused(db, card):
    """No record of the words the cardholder agreed to means no charge."""
    new_mandate(db, terms_hash=None, terms_text=None)
    answer = guard.authorise(db, charge(merchant_id="MRCH-MANDATE"))
    assert answer.decision == "DECLINE"
    assert "NO_CONSENT_RECORD" in answer.reason_codes


def test_a_failed_check_with_the_bank_is_declined(db, card):
    answer = guard.authorise(db, charge(three_ds="N"))
    assert answer.decision == "DECLINE"
    assert "AUTH_FAILED" in answer.reason_codes


def test_a_card_never_checked_with_the_bank_is_declined(db, card):
    answer = guard.authorise(db, charge(three_ds="U"))
    assert answer.decision == "DECLINE"
    assert "AUTH_NOT_ATTEMPTED" in answer.reason_codes


def test_a_passed_check_with_the_bank_is_allowed(db, card):
    answer = guard.authorise(db, charge(three_ds="Y"))
    assert answer.decision == "APPROVE"
