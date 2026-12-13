"""The decision log cannot be edited without leaving a trace."""
import pytest

from app import audit, guard
from app.models import CardToken


@pytest.fixture
def card(db):
    row = CardToken(token="tok_sandbox_4242", last4="4242", status="active")
    db.add(row)
    db.commit()
    return row


def _charge(stan):
    return guard.Charge(
        mti="0100", stan=stan, pan_token="tok_sandbox_4242", merchant_id="MRCH-STREAM",
        amount=250_000, currency="NGN", entry_mode="contactless", mit_indicator="CIT",
    )


def test_the_chain_matches_after_a_few_decisions(db, card):
    for stan in ("000001", "000002", "000003"):
        guard.authorise(db, _charge(stan))
    ok, rows = audit.verify(db)
    assert ok is True
    assert rows >= 3


def test_an_edited_row_breaks_the_chain(db, card):
    guard.authorise(db, _charge("000001"))
    guard.authorise(db, _charge("000002"))
    from app.models import DecisionLog

    row = db.query(DecisionLog).order_by(DecisionLog.id).first()
    row.amount = 1
    db.commit()
    ok, _rows = audit.verify(db)
    assert ok is False
