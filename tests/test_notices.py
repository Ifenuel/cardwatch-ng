"""A named debit notice, sent at least 24 hours before a saved card charge."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app import guard
from app.data import ensure_sandbox
from app.models import CardToken, DebitNotice, Mandate
from app.timeutil import utcnow


def setup_card_and_mandate(db, merchant_id="MRCH-NOTICE"):
    ensure_sandbox(db)
    token = "tok_sandbox_1881"
    db.add(
        Mandate(
            card_token=token,
            merchant_id=merchant_id,
            merchant_name="Notice Shop",
            max_amount=1_000_000,
            period="monthly",
            max_count_per_period=5,
            expires_at=utcnow() + timedelta(days=30),
            status="active",
            notice_sent_at=None,
            terms_text="I agree that Notice Shop may charge my card.",
            terms_hash="b" * 64,
            agreed_at=utcnow(),
            agreed_channel="api",
        )
    )
    db.commit()
    return token


def charge(token, merchant_id="MRCH-NOTICE", amount=100_000, stan="000001"):
    return guard.Charge(
        mti="0100",
        stan=stan,
        pan_token=token,
        merchant_id=merchant_id,
        amount=amount,
        currency="NGN",
        entry_mode="ecom",
        mit_indicator="MIT",
    )


def test_create_list_and_cancel_a_notice_over_the_api(browser, loaded):
    with loaded() as session:
        ensure_sandbox(session)
    created = browser.post(
        "/v1/notices",
        json={
            "card_token": "tok_sandbox_1881",
            "merchant_id": "MRCH-NOTICE",
            "merchant_name": "Notice Shop",
            "amount": 100_000,
            "due_at": (utcnow() + timedelta(hours=48)).isoformat(),
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "sent"
    assert body["amount"] == 100_000

    listed = browser.get("/v1/notices?card_token=tok_sandbox_1881")
    assert listed.status_code == 200
    assert any(row["id"] == body["id"] for row in listed.json()["notices"])

    cancelled = browser.post(f"/v1/notices/{body['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancelled_at"] is not None


def test_a_notice_needs_24_hours_before_the_debit(browser, loaded):
    with loaded() as session:
        ensure_sandbox(session)
    too_soon = browser.post(
        "/v1/notices",
        json={
            "card_token": "tok_sandbox_1881",
            "merchant_id": "MRCH-NOTICE",
            "merchant_name": "Notice Shop",
            "amount": 100_000,
            "due_at": (utcnow() + timedelta(hours=12)).isoformat(),
        },
    )
    assert too_soon.status_code == 422
    assert "24 hours" in too_soon.json()["detail"]


def test_a_notice_for_a_missing_card_is_404(browser, loaded):
    response = browser.post(
        "/v1/notices",
        json={
            "card_token": "tok_missing",
            "merchant_id": "MRCH-NOTICE",
            "merchant_name": "Notice Shop",
            "amount": 100_000,
            "due_at": (utcnow() + timedelta(hours=48)).isoformat(),
        },
    )
    assert response.status_code == 404


def _add_notice(db, token, amount=100_000, hours_ago=30, status="sent"):
    now = utcnow()
    notice = DebitNotice(
        card_token=token,
        merchant_id="MRCH-NOTICE",
        merchant_name="Notice Shop",
        amount=amount,
        currency="NGN",
        due_at=now + timedelta(hours=48),
        sent_at=now - timedelta(hours=hours_ago),
        status=status,
        cancelled_at=now if status == "cancelled" else None,
    )
    db.add(notice)
    db.commit()
    return notice


def test_a_valid_notice_lets_the_exact_charge_through(db):
    token = setup_card_and_mandate(db)
    _add_notice(db, token, amount=100_000)
    answer = guard.authorise(db, charge(token, amount=100_000))
    assert answer.decision == "APPROVE"


def test_a_charge_for_a_different_amount_is_declined(db):
    token = setup_card_and_mandate(db)
    _add_notice(db, token, amount=100_000)
    answer = guard.authorise(db, charge(token, amount=120_000))
    assert answer.decision == "DECLINE"
    assert answer.reason_codes == [guard.NOTICE_AMOUNT_MISMATCH]


def test_a_cancelled_notice_blocks_the_charge(db):
    token = setup_card_and_mandate(db)
    _add_notice(db, token, amount=100_000, status="cancelled")
    answer = guard.authorise(db, charge(token, amount=100_000))
    assert answer.decision == "DECLINE"
    assert answer.reason_codes == [guard.NOTICE_CANCELLED]


def test_a_notice_sent_less_than_24_hours_ago_is_too_late(db):
    token = setup_card_and_mandate(db)
    _add_notice(db, token, amount=100_000, hours_ago=2)
    answer = guard.authorise(db, charge(token, amount=100_000))
    assert answer.decision == "DECLINE"
    assert answer.reason_codes == [guard.NOTICE_TOO_LATE]


def test_without_a_notice_the_mandate_notice_timestamp_still_applies(db):
    token = setup_card_and_mandate(db)
    answer = guard.authorise(db, charge(token, amount=100_000))
    assert answer.decision == "DECLINE"
    assert answer.reason_codes == [guard.NOTICE_NOT_SENT]


def test_the_cards_screen_shows_a_notice_and_can_cancel_it(browser, loaded):
    with loaded() as session:
        setup_card_and_mandate(session, merchant_id="MRCH-SCREEN")
        session.add(
            DebitNotice(
                card_token="tok_sandbox_1881",
                merchant_id="MRCH-SCREEN",
                merchant_name="Screen Shop",
                amount=50_000,
                currency="NGN",
                due_at=utcnow() + timedelta(hours=48),
                sent_at=utcnow() - timedelta(hours=30),
                status="sent",
            )
        )
        session.commit()
    page = browser.get("/cards")
    assert page.status_code == 200
    assert "Screen Shop" in page.text
    assert "Cancel this debit" in page.text
