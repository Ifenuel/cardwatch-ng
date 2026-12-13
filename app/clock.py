"""CBN dispute clock.

The rules come from two public CBN documents:

1. Circular PSM/DIR/CON/CWO/07/127 of 29 May 2020, effective 8 June 2020.
   Item 3: refunds on disputed or failed POS/Web transactions shall be
   treated within 48 hours. Items 1 and 2 cover ATM, 24 hours on-us and
   48 hours not-on-us.
2. The CBN complaint guide. A bank must acknowledge a complaint within
   3 days and issue a tracking number. After two weeks the customer can
   take the case to the Consumer Protection Department.

Every deadline is counted from the moment the customer reported the debit,
except the refund deadline which is also measured from the report. The
charged_at date is kept for the letter and for the chargeback window.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Alert, Dispute
from .timeutil import as_utc, utcnow

ACK_HOURS = 72
ESCALATION_DAYS = 14
DEFAULT_RESOLUTION_HOURS = 48
RESOLUTION_HOURS = {
    "web": 48,
    "mobile": 48,
    "pos": 48,
    "atm": 48,
}

CIRCULAR_REF = "PSM/DIR/CON/CWO/07/127"
CIRCULAR_DATE = "29 May 2020"
CIRCULAR_EFFECTIVE = "8 June 2020"


@dataclass
class Clock:
    ack_due: datetime
    resolution_due: datetime
    escalation_due: datetime
    ack_status: str
    resolution_status: str
    overall: str
    breaches: list[str] = field(default_factory=list)
    escalation_eligible: bool = False
    hours_to_resolution: float = 0.0
    days_since_report: float = 0.0


def resolution_hours(channel: str) -> int:
    return RESOLUTION_HOURS.get(channel, DEFAULT_RESOLUTION_HOURS)


def _status(due: datetime, done: datetime | None, now: datetime) -> str:
    if done is not None:
        return "late" if done > due else "on_time"
    return "overdue" if now > due else "on_time"


def assess(dispute: Dispute, now: datetime | None = None) -> Clock:
    now = as_utc(now) or utcnow()
    reported = as_utc(dispute.reported_at)
    if reported is None:
        reported = as_utc(dispute.charged_at)
    acked = as_utc(dispute.acknowledged_at)
    resolved = as_utc(dispute.resolved_at) or as_utc(dispute.refunded_at)

    ack_due = reported + timedelta(hours=ACK_HOURS)
    resolution_due = reported + timedelta(hours=resolution_hours(dispute.channel))
    escalation_due = reported + timedelta(days=ESCALATION_DAYS)

    ack_status = _status(ack_due, acked, now)
    resolution_status = _status(resolution_due, resolved, now)

    breaches: list[str] = []
    if ack_status == "late":
        breaches.append("DISPUTE_ACK_LATE")
    elif ack_status == "overdue":
        breaches.append("DISPUTE_ACK_OVERDUE")
    if resolution_status == "late":
        breaches.append("DISPUTE_REFUND_LATE")
    elif resolution_status == "overdue":
        breaches.append("DISPUTE_REFUND_OVERDUE")

    if "DISPUTE_REFUND_OVERDUE" in breaches or "DISPUTE_ACK_OVERDUE" in breaches:
        overall = "overdue"
    elif "DISPUTE_REFUND_LATE" in breaches or "DISPUTE_ACK_LATE" in breaches:
        overall = "late"
    else:
        overall = "on_time"

    eligible = now >= escalation_due and resolved is None
    if eligible:
        breaches.append("DISPUTE_ESCALATION_ELIGIBLE")

    return Clock(
        ack_due=ack_due,
        resolution_due=resolution_due,
        escalation_due=escalation_due,
        ack_status=ack_status,
        resolution_status=resolution_status,
        overall=overall,
        breaches=breaches,
        escalation_eligible=eligible,
        hours_to_resolution=(resolution_due - now).total_seconds() / 3600,
        days_since_report=(now - reported).total_seconds() / 86_400,
    )


def days_between(start: datetime | None, end: datetime | None) -> float | None:
    start, end = as_utc(start), as_utc(end)
    if start is None or end is None:
        return None
    return (end - start).total_seconds() / 86_400


def check_disputes(db: Session, now: datetime | None = None) -> list[Alert]:
    """Raise one alert per breach, and do not repeat an alert already open."""
    now = as_utc(now) or utcnow()
    raised: list[Alert] = []
    disputes = db.scalars(select(Dispute)).all()
    for dispute in disputes:
        clock = assess(dispute, now)
        for code in clock.breaches:
            if code == "DISPUTE_ESCALATION_ELIGIBLE":
                continue
            existing = db.scalar(
                select(Alert).where(
                    Alert.kind == "dispute",
                    Alert.dispute_id == dispute.id,
                    Alert.message.contains(code),
                )
            )
            if existing:
                continue
            alert = Alert(
                kind="dispute",
                dispute_id=dispute.id,
                reason_codes=[code],
                message=f"{code} | {dispute.reference} | {dispute.bank_name} | NGN {dispute.amount_kobo / 100:,.2f}",
                status="open",
            )
            db.add(alert)
            raised.append(alert)
    if raised:
        db.commit()
    return raised


if __name__ == "__main__":
    import argparse

    from .db import get_session_factory

    parser = argparse.ArgumentParser(description="Check the CBN clock on every dispute")
    parser.add_argument("--check", action="store_true", help="scan disputes and raise alerts")
    args = parser.parse_args()

    if args.check:
        with get_session_factory()() as session:
            new_alerts = check_disputes(session)
            print(f"raised {len(new_alerts)} new dispute alerts")
