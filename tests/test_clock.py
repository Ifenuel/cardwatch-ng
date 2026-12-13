from datetime import date, datetime, timezone

from app.clock import (
    ESCALATION_DAYS,
    add_working_days,
    annexure_route,
    assess,
    working_days_between,
)
from app.models import Case


def a_case(**overrides):
    values = dict(
        case_id="NG-TEST",
        person="Test Person",
        bank="GTBank",
        counterparty_or_narration="WEB PUR Google",
        amount_ngn=1000,
        charged_date=date(2026, 1, 15),
        reported_date=date(2026, 1, 15),
        dispute_class="card_not_present_web",
        confidence="press",
        publisher="Test",
        source_url="https://example.com",
    )
    values.update(overrides)
    return Case(**values)


def test_working_days_skip_the_weekend():
    # Friday 11 July 2025 plus three working days is Wednesday 16 July.
    assert add_working_days(date(2025, 7, 11), 3) == date(2025, 7, 16)


def test_working_days_skip_public_holidays():
    # 25 and 26 December 2025 are holidays, 27 and 28 are the weekend.
    assert add_working_days(date(2025, 12, 24), 1) == date(2025, 12, 29)
    assert add_working_days(date(2025, 12, 24), 3) == date(2025, 12, 31)


def test_working_days_skip_eid_holiday():
    # 19 and 20 March 2026 are Eid holidays. 18 March plus two working days is 24 March.
    assert add_working_days(date(2026, 3, 18), 2) == date(2026, 3, 24)


def test_working_days_between_counts_business_days_only():
    # Monday 6 April 2026 is Easter Monday, a holiday.
    assert working_days_between(date(2026, 4, 2), date(2026, 4, 8)) == 2
    assert working_days_between(date(2026, 4, 8), date(2026, 4, 2)) == 0


def test_acknowledgement_due_after_24_hours():
    clock = assess(a_case(), datetime(2026, 1, 20, tzinfo=timezone.utc))
    assert clock.ack_due == date(2026, 1, 16)
    assert clock.ack_status == "not_recorded"


def test_refund_due_after_48_hours_for_a_web_charge():
    clock = assess(a_case(), datetime(2026, 1, 20, tzinfo=timezone.utc))
    assert clock.refund_due == date(2026, 1, 17)


def test_refund_is_not_applicable_to_a_transfer():
    clock = assess(
        a_case(dispute_class="mobile_transfer", counterparty_or_narration="Transfer to OPay"),
        datetime(2026, 1, 20, tzinfo=timezone.utc),
    )
    assert clock.refund_due is None
    assert clock.refund_status == "not_applicable"


def test_refund_after_the_window_is_late():
    clock = assess(
        a_case(reported_date=date(2026, 1, 1), days_to_refund=4),
        datetime(2026, 1, 20, tzinfo=timezone.utc),
    )
    assert clock.refunded == date(2026, 1, 5)
    assert clock.refund_status == "late"
    assert "REFUND_LATE" in clock.breaches


def test_refund_inside_the_window_is_on_time():
    clock = assess(
        a_case(reported_date=date(2026, 1, 1), days_to_refund=1),
        datetime(2026, 1, 20, tzinfo=timezone.utc),
    )
    assert clock.refund_status == "on_time"


def test_unrefunded_case_past_the_window_is_overdue():
    clock = assess(
        a_case(reported_date=date(2026, 1, 1)),
        datetime(2026, 1, 20, tzinfo=timezone.utc),
    )
    assert clock.refund_status == "overdue"
    assert clock.overall == "overdue"


def test_escalation_opens_after_two_weeks():
    clock = assess(a_case(reported_date=date(2026, 1, 1)))
    assert (clock.escalation_opens - date(2026, 1, 1)).days == ESCALATION_DAYS


def test_missing_report_date_is_not_stated():
    clock = assess(a_case(reported_date=None))
    assert clock.overall == "not_stated"
    assert clock.refund_due is None


def test_annexure_route_for_international_card_charge():
    route, first, second, _ = annexure_route(a_case())
    assert route == "international_not_on_us"
    assert (first, second) == (60, 30)


def test_annexure_route_for_local_card_charge():
    route, first, second, _ = annexure_route(a_case(counterparty_or_narration="POS PURCHASE LAGOS"))
    assert route == "local_not_on_us"
    assert (first, second) == (5, 3)


def test_annexure_route_for_a_transfer_complaint():
    route, first, second, _ = annexure_route(a_case(dispute_class="mobile_transfer"))
    assert route == "card_complaint"
    assert (first, second) == (3, 2)
