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


def ensure_sandbox(db: Session) -> None:
    """One card token and one mandate so the guard can be tried immediately.

    This is a sandbox token, not a customer. It is labelled as sandbox
    everywhere it appears.
    """
    from datetime import timedelta

    from .models import CardToken, Mandate

    card = db.scalar(select(CardToken).where(CardToken.token == "tok_sandbox_4242"))
    if card is None:
        db.add(
            CardToken(
                token="tok_sandbox_4242",
                last4="4242",
                customer_id="sandbox",
                status="active",
            )
        )
    mandate = db.scalar(select(Mandate).where(Mandate.card_token == "tok_sandbox_4242"))
    if mandate is None:
        now = utcnow()
        db.add(
            Mandate(
                card_token="tok_sandbox_4242",
                merchant_id="MRCH-STREAM",
                merchant_name="Stream NG",
                max_amount=500_000,
                period="monthly",
                max_count_per_period=3,
                expires_at=now + timedelta(days=365),
                status="active",
                notice_sent_at=now,
            )
        )
    db.commit()


if __name__ == "__main__":
    from .db import get_session_factory

    with get_session_factory()() as session:
        stats, cases = load_all(session)
        ensure_sandbox(session)
        print(f"imported {stats} complaint rows and {cases} cases")
