from datetime import timedelta

from sqlalchemy import select

from app.models import CardToken, DecisionLog, Mandate
from app.timeutil import utcnow


def issue_key(browser):
    response = browser.post("/v1/keys", json={"label": "test"})
    assert response.status_code == 201
    return response.json()["key"]


def test_authorise_needs_a_key_or_session(client, loaded):
    response = client.post(
        "/v1/authorise",
        json={"stan": "000001", "pan_token": "tok_sandbox_4242", "merchant_id": "MRCH-STREAM", "amount": 1000},
    )
    assert response.status_code == 401


def test_key_is_shown_once_and_works(browser):
    key = issue_key(browser)
    assert key.startswith("cw_live_")
    response = browser.post(
        "/v1/authorise",
        headers={"X-API-Key": key},
        json={
            "mti": "0100",
            "stan": "000001",
            "pan_token": "tok_sandbox_4242",
            "merchant_id": "MRCH-STREAM",
            "amount": 250000,
            "entry_mode": "ecom",
            "mit_indicator": "MIT",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "APPROVE"
    assert body["reason_codes"] == []
    assert body["mandate_id"] is not None
    assert body["latency_ms"] >= 0


def test_bad_key_is_rejected(browser):
    response = browser.post(
        "/v1/authorise",
        headers={"X-API-Key": "cw_live_wrong"},
        json={"stan": "000001", "pan_token": "tok_sandbox_4242", "merchant_id": "MRCH-STREAM", "amount": 1000},
    )
    assert response.status_code == 401


def test_mandate_lifecycle_over_the_api(browser):
    card_token = "tok_api_lifecycle"
    missing = browser.post(
        "/v1/mandates",
        json={
            "card_token": card_token,
            "merchant_id": "MRCH-NETFLIX",
            "merchant_name": "Netflix NG",
            "max_amount": 500000,
            "expires_at": (utcnow() + timedelta(days=30)).isoformat(),
        },
    )
    assert missing.status_code == 404


def test_create_list_and_cancel_a_mandate(browser, loaded):
    with loaded() as session:
        session.add(CardToken(token="tok_api_card", last4="1111", customer_id="sandbox", status="active"))
        session.commit()

    created = browser.post(
        "/v1/mandates",
        json={
            "card_token": "tok_api_card",
            "merchant_id": "MRCH-NETFLIX",
            "merchant_name": "Netflix NG",
            "max_amount": 500000,
            "period": "monthly",
            "max_count_per_period": 2,
            "expires_at": (utcnow() + timedelta(days=30)).isoformat(),
            "notice_sent_at": utcnow().isoformat(),
        },
    )
    assert created.status_code == 201
    mandate_id = created.json()["id"]

    listed = browser.get("/v1/mandates")
    assert any(row["id"] == mandate_id for row in listed.json()["mandates"])

    cancelled = browser.post(f"/v1/mandates/{mandate_id}/cancel")
    assert cancelled.json()["status"] == "cancelled"


def test_cards_endpoint_lists_tokens_and_merchants(browser):
    response = browser.get("/v1/cards")
    assert response.status_code == 200
    cards = response.json()["cards"]
    sandbox = [card for card in cards if card["token"] == "tok_sandbox_4242"][0]
    assert sandbox["last4"] == "4242"
    assert sandbox["merchants"][0]["merchant_id"] == "MRCH-STREAM"


def test_freeze_a_card(browser):
    response = browser.post("/v1/cards/tok_sandbox_4242/freeze")
    assert response.status_code == 200
    assert response.json()["status"] == "frozen"
    assert browser.get("/v1/cards").json()["cards"][0]["status"] == "frozen"


def test_block_a_merchant(browser):
    response = browser.post("/v1/merchants/MRCH-BLOCKED/block", json={"reason": "test"})
    assert response.status_code == 200
    assert response.json()["blocked"] is True


def test_letter_endpoint(browser):
    response = browser.get("/v1/disputes/NG-001/letter")
    assert response.status_code == 200
    assert "NG-001" in response.text
    assert "48 hours" in response.text
    assert "Consumer Protection" in response.text


def test_unknown_dispute_letter_is_404(browser):
    assert browser.get("/v1/disputes/NG-999/letter").status_code == 404


def test_e2e_charge_mandate_cancel_letter(browser, loaded):
    key = issue_key(browser)
    headers = {"X-API-Key": key}
    payload = {
        "mti": "0100",
        "stan": "000123",
        "pan_token": "tok_sandbox_4242",
        "merchant_id": "MRCH-E2E",
        "amount": 300000,
        "entry_mode": "ecom",
        "mit_indicator": "MIT",
    }
    first = browser.post("/v1/authorise", headers=headers, json=payload)
    assert first.json()["decision"] == "DECLINE"
    assert first.json()["reason_codes"] == ["NO_MANDATE"]

    created = browser.post(
        "/v1/mandates",
        headers=headers,
        json={
            "card_token": "tok_sandbox_4242",
            "merchant_id": "MRCH-E2E",
            "merchant_name": "E2E Merchant",
            "max_amount": 500000,
            "period": "monthly",
            "max_count_per_period": 2,
            "expires_at": (utcnow() + timedelta(days=30)).isoformat(),
            "notice_sent_at": utcnow().isoformat(),
        },
    )
    assert created.status_code == 201
    mandate_id = created.json()["id"]

    second = browser.post("/v1/authorise", headers=headers, json={**payload, "stan": "000124"})
    assert second.json()["decision"] == "APPROVE"
    assert second.json()["mandate_id"] == mandate_id

    browser.post(f"/v1/mandates/{mandate_id}/cancel", headers=headers)
    third = browser.post("/v1/authorise", headers=headers, json={**payload, "stan": "000125"})
    assert third.json()["decision"] == "DECLINE"
    assert "MANDATE_CANCELLED" in third.json()["reason_codes"]

    letter = browser.get("/v1/disputes/NG-001/letter")
    assert "NG-001" in letter.text
    assert "11 July 2025" in letter.text

    with loaded() as session:
        decisions = session.scalars(select(DecisionLog)).all()
        assert [row.decision for row in decisions] == ["DECLINE", "APPROVE", "DECLINE"]


def test_disputes_endpoint(browser):
    response = browser.get("/v1/disputes")
    assert response.status_code == 200
    assert len(response.json()["disputes"]) == 13
