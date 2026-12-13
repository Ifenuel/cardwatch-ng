"""The dispute clock.

Four deadlines are computed for every documented dispute:

1. Acknowledgement: 24 hours from the report. CBN Consumer Protection
   Regulations 2019, clause 6.3.2.
2. First review and second review: the Annexure D working day codes for
   the dispute category.
3. Refund: 48 hours from the report for a disputed web or POS card charge.
   CBN circular on chargeback periods, effective 8 June 2020.
4. The date the customer may escalate to the CBN Consumer Protection
   Department: two weeks after the report.

Working days skip weekends and Nigeria public holidays for 2025 and 2026.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .holidays import is_working_day, holiday_name
from .models import Case
from .timeutil import as_utc, utcnow

ACK_HOURS = 24
REFUND_HOURS = 48
ESCALATION_DAYS = 14

# Annexure D, first and second review in working days.
ANNEXURE_D = {
    "local_on_us": (3, 2, "local card chargeback, on us"),
    "local_not_on_us": (5, 3, "local card chargeback, not on us"),
    "international_on_us": (50, 25, "international card chargeback, on us"),
    "international_not_on_us": (60, 30, "international card chargeback, not on us"),
    "card_complaint": (3, 2, "card complaint"),
}

FOREIGN_HINTS = ("facebook", "google", "tiktok", "g.co", "proxima", "playstlang")


def add_working_days(start: date, days: int) -> date:
    current = start
    remaining = days
    while remaining > 0:
        current += timedelta(days=1)
        if is_working_day(current):
            remaining -= 1
    return current


def working_days_between(start: date, end: date) -> int:
    if end <= start:
        return 0
    count = 0
    current = start
    while current < end:
        current += timedelta(days=1)
        if is_working_day(current):
            count += 1
    return count


def annexure_route(case: Case) -> tuple[str, int, int, str]:
    narration = (case.counterparty_or_narration or "").lower()
    if case.dispute_class == "card_not_present_web":
        if any(hint in narration for hint in FOREIGN_HINTS):
            key = "international_not_on_us"
        else:
            key = "local_not_on_us"
        first, second, label = ANNEXURE_D[key]
        return key, first, second, label
    first, second, label = ANNEXURE_D["card_complaint"]
    return "card_complaint", first, second, label


def _status(due: date | None, done: date | None, today: date) -> str:
    if due is None:
        return "not_stated"
    if done is not None:
        return "late" if done > due else "on_time"
    return "overdue" if today > due else "pending"


@dataclass
class Clock:
    reported: date | None
    ack_due: date | None
    first_review_due: date | None
    second_review_due: date | None
    refund_due: date | None
    escalation_opens: date | None
    reviewed: date | None
    refunded: date | None
    ack_status: str
    review_status: str
    refund_status: str
    overall: str
    route: str
    route_label: str
    first_days: int
    second_days: int
    breaches: list[str] = field(default_factory=list)


def assess(case: Case, now: datetime | None = None) -> Clock:
    now = as_utc(now) or utcnow()
    today = now.date()
    reported = case.reported_date
    route, first_days, second_days, label = annexure_route(case)

    if reported is None:
        return Clock(
            reported=None,
            ack_due=None,
            first_review_due=None,
            second_review_due=None,
            refund_due=None,
            escalation_opens=None,
            reviewed=None,
            refunded=None,
            ack_status="not_stated",
            review_status="not_stated",
            refund_status="not_stated",
            overall="not_stated",
            route=route,
            route_label=label,
            first_days=first_days,
            second_days=second_days,
            breaches=[],
        )

    ack_due = reported + timedelta(days=1)
    refund_due = reported + timedelta(days=2) if case.dispute_class == "card_not_present_web" else None
    first_review_due = add_working_days(reported, first_days)
    second_review_due = add_working_days(reported, second_days)
    escalation_opens = reported + timedelta(days=ESCALATION_DAYS)

    refunded = None
    if reported and case.days_to_refund is not None:
        refunded = reported + timedelta(days=case.days_to_refund)
    reviewed = refunded

    ack_status = "not_recorded"  # no source states an acknowledgement date
    refund_status = _status(refund_due, refunded, today) if refund_due else "not_applicable"
    review_status = _status(first_review_due, reviewed, today)

    breaches: list[str] = []
    if refund_status == "late":
        breaches.append("REFUND_LATE")
    elif refund_status == "overdue":
        breaches.append("REFUND_OVERDUE")
    if review_status == "late":
        breaches.append("REVIEW_LATE")
    elif review_status == "overdue":
        breaches.append("REVIEW_OVERDUE")

    if refund_status == "overdue" or review_status == "overdue":
        overall = "overdue"
    elif refund_status == "late" or review_status == "late":
        overall = "late"
    elif refund_status in {"on_time"} or review_status in {"on_time"}:
        overall = "on_time"
    elif refund_status == "not_applicable":
        overall = "on_time" if review_status == "on_time" else "pending"
    else:
        overall = "pending"

    return Clock(
        reported=reported,
        ack_due=ack_due,
        first_review_due=first_review_due,
        second_review_due=second_review_due,
        refund_due=refund_due,
        escalation_opens=escalation_opens,
        reviewed=reviewed,
        refunded=refunded,
        ack_status=ack_status,
        review_status=review_status,
        refund_status=refund_status,
        overall=overall,
        route=route,
        route_label=label,
        first_days=first_days,
        second_days=second_days,
        breaches=breaches,
    )


def breach_count(cases: list[Case], now: datetime | None = None) -> int:
    total = 0
    for case in cases:
        clock = assess(case, now)
        if clock.overall in {"late", "overdue"}:
            total += 1
    return total


def holiday_note(day: date) -> str | None:
    name = holiday_name(day)
    return f"{name} ({day.isoformat()})" if name else None
