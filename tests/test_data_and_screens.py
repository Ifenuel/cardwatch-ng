from decimal import Decimal

from sqlalchemy import select

from app.clock import assess
from app.letters import build_letter
from app.models import Case, ComplaintStat


def test_complaint_rows_are_imported_once(loaded):
    with loaded() as session:
        rows = session.scalars(select(ComplaintStat)).all()
        assert len(rows) == 11
        access = [row for row in rows if row.bank == "Access Bank Plc" and row.period == "FY2025"][0]
        assert access.complaints_received == 3055829
        assert access.amount_claimed_ngn == Decimal("424095956059")
        assert access.amount_refunded_ngn == Decimal("1034745146")
        assert float(access.refund_pct_of_claimed) == 0.24
        assert access.source_url.startswith("https://www.accessbankplc.com")


def test_case_rows_are_imported_without_filling_gaps(loaded):
    with loaded() as session:
        rows = session.scalars(select(Case).order_by(Case.case_id)).all()
        assert len(rows) == 13
        by_id = {row.case_id: row for row in rows}
        assert by_id["NG-009"].reported_date is None
        assert by_id["NG-010"].person == "not named"
        assert by_id["NG-004"].days_to_refund == 31
        assert by_id["NG-001"].amount_ngn == Decimal("126277.72")
        assert by_id["NG-002"].refunded_ngn == Decimal("0")


def test_clock_marks_a_refunded_late_case(loaded):
    with loaded() as session:
        case = session.scalar(select(Case).where(Case.case_id == "NG-004"))
        clock = assess(case)
        assert clock.overall in {"late", "overdue"}
        assert clock.review_status in {"late", "overdue"}
        assert clock.refund_status == "not_applicable"


def test_letter_contains_the_record_and_the_rule(loaded):
    with loaded() as session:
        case = session.scalar(select(Case).where(Case.case_id == "NG-001"))
        text = build_letter(case)
        assert "NG-001" in text
        assert "126,277.72" in text
        assert "48 hours" in text
        assert "24 hours" in text
        assert "11 July 2025" in text
        assert "Consumer Protection Department" in text


def test_desk_screen_renders_real_figures(browser):
    response = browser.get("/desk")
    assert response.status_code == 200
    assert "Access Bank" in response.text
    assert "3,055,829" in response.text
    assert "0.24%" in response.text
    assert "75.59%" in response.text


def test_dispute_screen_renders(browser):
    response = browser.get("/disputes/NG-001")
    assert response.status_code == 200
    assert "Facebook Ads" in response.text
    assert "48 hours" in response.text


def test_missing_dispute_is_404(browser):
    assert browser.get("/disputes/NG-999").status_code == 404


def test_guard_screen_renders(browser):
    response = browser.get("/guard")
    assert response.status_code == 200
    assert "Send a charge" in response.text
    assert "tok_sandbox_4242" in response.text


def test_guard_form_makes_a_decision(browser):
    response = browser.post(
        "/guard",
        data={"pan_token": "tok_sandbox_4242", "merchant_id": "MRCH-UNKNOWN", "amount": "2500", "mit_indicator": "MIT", "entry_mode": "ecom"},
    )
    assert response.status_code == 200
    assert "DECLINE" in response.text
    assert "NO_MANDATE" in response.text


def test_cards_screen_renders(browser):
    response = browser.get("/cards")
    assert response.status_code == 200
    assert "tok_sandbox_4242" in response.text
    assert "Stream NG" in response.text


def test_sandbox_issues_a_key(browser):
    response = browser.post("/sandbox", data={"label": "recording"})
    assert response.status_code == 200
    assert "cw_live_" in response.text


def test_no_screen_scrolls_sideways_markup(browser):
    css = browser.get("/static/style.css").text
    assert "width: 100vw" not in css
    assert "min-width: 1080" not in css
    assert "overflow-x: hidden" not in css
