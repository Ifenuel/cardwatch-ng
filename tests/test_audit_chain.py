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


def test_a_broken_chain_names_the_row_and_says_where(db, card):
    from app import readiness
    from app.models import DecisionLog

    for stan in ("000001", "000002", "000003"):
        guard.authorise(db, _charge(stan))
    row = db.query(DecisionLog).order_by(DecisionLog.id).all()[1]
    row.amount = 1
    db.commit()

    ok, _walked, broken = audit.walk(db)
    assert ok is False
    assert broken == row.id

    chain = [c for c in readiness.run(db) if c["name"] == "Decision log chain"][0]
    assert chain["ok"] is False
    assert f"decision {row.id}" in chain["detail"]


def test_signing_the_log_again_repairs_a_chain_whose_rows_were_removed(db, card):
    from app.models import DecisionLog

    for stan in ("000001", "000002", "000003"):
        guard.authorise(db, _charge(stan))
    middle = db.query(DecisionLog).order_by(DecisionLog.id).all()[1]
    db.delete(middle)
    db.commit()
    assert audit.verify(db)[0] is False

    audit.reseal(db)
    ok, rows = audit.verify(db)
    assert ok is True
    assert rows == 2


def test_a_card_the_host_does_not_know_still_lands_on_the_host_chain(db, card):
    from app.models import Bank

    bank = Bank(name="Chain Test Bank")
    db.add(bank)
    db.commit()
    card.bank_id = bank.id
    db.commit()

    guard.authorise(db, _charge("000001"), bank_id=bank.id)
    unknown = guard.Charge(
        mti="0100", stan="000002", pan_token="tok_not_here", merchant_id="MRCH-STREAM",
        amount=250_000, currency="NGN", entry_mode="contactless", mit_indicator="CIT",
    )
    decision = guard.authorise(db, unknown, bank_id=bank.id)
    assert decision.reason_codes == ["CARD_NOT_FOUND"]
    guard.authorise(db, _charge("000003"), bank_id=bank.id)

    ok, rows = audit.verify(db, bank.id)
    assert ok is True
    assert rows == 3


def test_the_checks_page_follows_the_only_bank_it_serves(db, card):
    from app import readiness
    from app.models import Bank

    bank = Bank(name="Only Bank")
    db.add(bank)
    db.commit()
    card.bank_id = bank.id
    db.commit()
    guard.authorise(db, _charge("000001"), bank_id=bank.id)

    ok, rows, _broken = audit.walk(db, bank.id)
    assert (ok, rows) == (True, 1)
    chain = [c for c in readiness.run(db) if c["name"] == "Decision log chain"][0]
    assert chain["ok"] is True
    assert "1 decision walked" in chain["detail"]
