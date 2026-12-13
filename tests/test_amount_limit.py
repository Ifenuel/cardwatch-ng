"""The amount limit holds at the guard, not only in a form."""

from app import guard
from app.data import ensure_sandbox
from app.models import CardToken

from sqlalchemy import select


def charge(**overrides):
    values = dict(
        mti="0100",
        stan="000001",
        pan_token="tok_sandbox_4242",
        merchant_id="MRCH-STREAM",
        amount=250_000,
        currency="NGN",
        entry_mode="ecom",
        mit_indicator="CIT",
    )
    values.update(overrides)
    return guard.Charge(**values)


def test_amount_above_the_limit_is_declined_not_crashed(db):
    ensure_sandbox(db)
    decision = guard.authorise(db, charge(amount=guard.MAX_AMOUNT_KOBO + 1))
    assert decision.decision == "DECLINE"
    assert decision.reason_codes == [guard.AMOUNT_OVER_LIMIT]
    assert decision.decision_id is not None


def test_amount_at_the_limit_uses_the_normal_rules(db):
    ensure_sandbox(db)
    decision = guard.authorise(db, charge(amount=guard.MAX_AMOUNT_KOBO))
    assert decision.decision == "APPROVE"


def test_an_absurd_amount_is_recorded_without_overflow(db):
    ensure_sandbox(db)
    decision = guard.authorise(db, charge(amount=99_999_999_999_900))
    assert decision.decision == "DECLINE"
    assert decision.reason_codes == [guard.AMOUNT_OVER_LIMIT]
