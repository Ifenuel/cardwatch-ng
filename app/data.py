"""Import the two published data files. Nothing is invented here.

data/bank-redress.csv holds complaint and refund figures from audited
financial statements. data/cases.csv holds documented disputes. Every
number and every date is copied as it appears; a field the source does not
state stays "not stated" in the raw text and null in the table.
"""
from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .consent import default_wording, fingerprint
from .models import Case, ComplaintStat
from .timeutil import utcnow

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _text(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value or value.lower() in {"not stated", "n/a", "na", "-"}:
        return None
    return value


def _decimal(value: str | None) -> Decimal | None:
    value = _text(value)
    if value is None:
        return None
    try:
        return Decimal(value.replace(",", ""))
    except InvalidOperation:
        return None


def _int(value: str | None) -> int | None:
    number = _decimal(value)
    return int(number) if number is not None else None


def _date(value: str | None) -> date | None:
    value = _text(value)
    if value is None:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def load_complaint_stats(db: Session) -> int:
    path = DATA_DIR / "bank-redress.csv"
    if not path.exists():
        return 0
    added = 0
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            existing = db.scalar(
                select(ComplaintStat).where(
                    ComplaintStat.bank == row["bank"].strip(),
                    ComplaintStat.period == row["period"].strip(),
                )
            )
            if existing:
                continue
            db.add(
                ComplaintStat(
                    bank=row["bank"].strip(),
                    period=row["period"].strip(),
                    complaints_received=_int(row.get("complaints_received")),
                    amount_claimed_ngn=_decimal(row.get("amount_claimed_ngn")),
                    complaints_resolved=_int(row.get("complaints_resolved")),
                    amount_refunded_ngn=_decimal(row.get("amount_refunded_ngn")),
                    escalated_to_cbn=_int(row.get("escalated_to_cbn")),
                    unresolved_ngn=_decimal(row.get("unresolved_ngn")),
                    refund_pct_of_claimed=_decimal(row.get("refund_pct_of_claimed")),
                    source_url=row["source_url"].strip(),
                    note=_text(row.get("note")),
                )
            )
            added += 1
    db.commit()
    return added


def load_cases(db: Session) -> int:
    path = DATA_DIR / "cases.csv"
    if not path.exists():
        return 0
    added = 0
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            case_id = row["case_id"].strip()
            existing = db.scalar(select(Case).where(Case.case_id == case_id))
            if existing:
                continue
            refund_days = _text(row.get("days_to_refund"))
            db.add(
                Case(
                    case_id=case_id,
                    person=_text(row.get("person")),
                    bank=row["bank"].strip(),
                    counterparty_or_narration=_text(row.get("counterparty_or_narration")),
                    amount_ngn=_decimal(row.get("amount_ngn")),
                    charged_date=_date(row.get("charged_date")),
                    reported_date=_date(row.get("reported_date")),
                    bank_stated_timeline=_text(row.get("bank_stated_timeline")),
                    outcome=_text(row.get("outcome")),
                    refunded_ngn=_decimal(row.get("refunded_ngn")),
                    days_to_refund=int(refund_days) if refund_days and refund_days.isdigit() else None,
                    dispute_class=row["class"].strip(),
                    confidence=row["confidence"].strip(),
                    publisher=row["publisher"].strip(),
                    published=_date(row.get("published")),
                    source_url=row["source_url"].strip(),
                )
            )
            added += 1
    db.commit()
    return added


def load_all(db: Session) -> tuple[int, int]:
    return load_complaint_stats(db), load_cases(db)


SANDBOX_CARDS = [
    ("tok_sandbox_4242", "4242", "active"),
    ("tok_sandbox_3310", "3310", "active"),
    ("tok_sandbox_1881", "1881", "active"),
    ("tok_sandbox_9090", "9090", "frozen"),
    ("tok_sandbox_7312", "7312", "active"),
    ("tok_sandbox_5501", "5501", "active"),
    ("tok_sandbox_6600", "6600", "active"),
    ("tok_sandbox_0470", "0470", "active"),
]

BLOCKED_MERCHANT = ("MRCH-BLOCKED", "Blocked Merchant", "sandbox: this merchant is on the block list")

SANDBOX_MANDATES = [
    # card, merchant, name, cap in kobo, period, count, days to expiry, status, notice sent
    ("tok_sandbox_4242", "MRCH-STREAM", "Stream NG", 500_000, "monthly", 12, 365, "active", True),
    ("tok_sandbox_3310", "MRCH-STREAM", "Stream NG", 200_000, "monthly", 2, 365, "active", True),
    ("tok_sandbox_7312", "MRCH-STREAM", "Stream NG", 300_000, "monthly", 2, -30, "active", True),
    ("tok_sandbox_5501", "MRCH-STREAM", "Stream NG", 300_000, "monthly", 2, 365, "cancelled", True),
    ("tok_sandbox_6600", "MRCH-STREAM", "Stream NG", 300_000, "monthly", 2, 365, "active", False),
    ("tok_sandbox_0470", "MRCH-BLOCKED", "Blocked Merchant", 200_000, "monthly", 2, 365, "active", True),
]


def ensure_sandbox(db: Session) -> None:
    """Sandbox cards and mandates so every reason code can be seen at once.

    These are sandbox tokens, not customers. Nothing here is a real card and
    no person is named. Each card exists to show one answer from the guard.
    """
    from datetime import timedelta

    from .models import CardToken, Mandate, MerchantBlock

    now = utcnow()

    for token, last4, status in SANDBOX_CARDS:
        card = db.scalar(select(CardToken).where(CardToken.token == token))
        if card is None:
            db.add(
                CardToken(
                    token=token,
                    last4=last4,
                    customer_id="sandbox",
                    status=status,
                    frozen_at=now if status == "frozen" else None,
                )
            )

    merchant_id, merchant_name, reason = BLOCKED_MERCHANT
    if db.scalar(select(MerchantBlock).where(MerchantBlock.merchant_id == merchant_id)) is None:
        db.add(MerchantBlock(merchant_id=merchant_id, reason=reason))

    for token, mid, name, cap, period, count, days, status, notice in SANDBOX_MANDATES:
        existing = db.scalar(
            select(Mandate).where(Mandate.card_token == token, Mandate.merchant_id == mid)
        )
        if existing is not None:
            continue
        db.add(
            Mandate(
                card_token=token,
                merchant_id=mid,
                merchant_name=name,
                max_amount=cap,
                period=period,
                max_count_per_period=count,
                expires_at=now + timedelta(days=days),
                status=status,
                notice_sent_at=now if notice else None,
                cancelled_at=now if status == "cancelled" else None,
                # The demo keeps the wording a cardholder would have seen.
                terms_text=default_wording(name, mid, cap, period, count) if notice else None,
                terms_hash=fingerprint(default_wording(name, mid, cap, period, count)) if notice else None,
                agreed_at=now if notice else None,
                agreed_channel="online" if notice else None,
            )
        )

    db.commit()


if __name__ == "__main__":
    from .db import get_session_factory

    with get_session_factory()() as session:
        stats, cases = load_all(session)
        ensure_sandbox(session)
        print(f"imported {stats} complaint rows and {cases} cases")


def reset_sandbox(db: Session) -> int:
    """Put every demo card and agreement back to its first state.

    A visitor can press buttons on the public demo, so the demo can be left in
    any state. This clears what they did and loads the sandbox rows again.
    """
    from .models import CardMerchantBlock, CardToken, DebitNotice, DecisionLog, Mandate

    tokens = [token for token, _, _ in SANDBOX_CARDS]
    # the decision log points at a mandate, so it goes first or the database refuses
    for row in db.scalars(select(DecisionLog).where(DecisionLog.pan_token.in_(tokens))).all():
        db.delete(row)
    for row in db.scalars(select(DebitNotice).where(DebitNotice.card_token.in_(tokens))).all():
        db.delete(row)
    for row in db.scalars(select(CardMerchantBlock).where(CardMerchantBlock.card_token.in_(tokens))).all():
        db.delete(row)
    db.flush()
    removed = 0
    for row in db.scalars(select(Mandate).where(Mandate.card_token.in_(tokens))).all():
        db.delete(row)
        removed += 1
    # each card goes back to the state it is defined with, frozen or expired included
    for token, _last4, status in SANDBOX_CARDS:
        db.query(CardToken).filter(CardToken.token == token).update({"status": status}, synchronize_session=False)
    db.commit()
    # Removing rows on purpose breaks the chain links after them, so sign the
    # rest again in order. This is the one place the log is sealed again.
    from .audit import reseal

    reseal(db)
    ensure_sandbox(db)
    return removed
