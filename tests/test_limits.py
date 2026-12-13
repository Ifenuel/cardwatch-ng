"""Long lists stay small: every list endpoint and screen has a hard cap."""
from datetime import timedelta

from app.models import CardToken, Mandate
from app.timeutil import utcnow


def _add_cards(session_factory, count):
    with session_factory() as session:
        for i in range(count):
            session.add(
                CardToken(
                    token=f"tok_bulk_{i:04d}",
                    last4=f"{i % 10000:04d}",
                    customer_id=None,
                    status="active",
                )
            )
        session.commit()


def _add_mandates(session_factory, token, count):
    with session_factory() as session:
        for i in range(count):
            session.add(
                Mandate(
                    card_token=token,
                    merchant_id=f"MRCH-BULK-{i:03d}",
                    merchant_name=f"Bulk shop {i:03d}",
                    max_amount=100_00,
                    period="monthly",
                    max_count_per_period=1,
                    expires_at=utcnow() + timedelta(days=365),
                    status="active",
                    notice_sent_at=utcnow(),
                )
            )
        session.commit()


def test_cards_endpoint_takes_a_limit_and_reports_the_total(browser):
    response = browser.get("/v1/cards", params={"limit": 2})
    assert response.status_code == 200
    body = response.json()
    assert len(body["cards"]) == 2
    assert body["total"] > 2
    assert body["limit"] == 2


def test_cards_endpoint_skips_with_offset(browser):
    first = browser.get("/v1/cards", params={"limit": 2, "offset": 0}).json()["cards"]
    second = browser.get("/v1/cards", params={"limit": 2, "offset": 2}).json()["cards"]
    assert [card["token"] for card in first] != [card["token"] for card in second]


def test_cards_endpoint_refuses_a_limit_above_the_cap(browser):
    assert browser.get("/v1/cards", params={"limit": 500}).status_code == 422
    assert browser.get("/v1/cards", params={"limit": 0}).status_code == 422


def test_mandates_endpoint_is_capped(browser, loaded):
    _add_mandates(loaded, "tok_sandbox_4242", 30)
    body = browser.get("/v1/mandates", params={"limit": 5}).json()
    assert len(body["mandates"]) == 5
    assert body["total"] >= 30


def test_decisions_endpoint_is_capped_and_paged(browser, loaded):
    for _ in range(5):
        browser.post(
            "/v1/authorise",
            json={
                "mti": "0100",
                "stan": "000001",
                "pan_token": "tok_sandbox_4242",
                "merchant_id": "MRCH-STREAM",
                "amount": 250000,
                "currency": "NGN",
                "entry_mode": "contactless",
                "mit_indicator": "CIT",
            },
        )
    first = browser.get("/v1/decisions", params={"limit": 1, "offset": 0}).json()
    second = browser.get("/v1/decisions", params={"limit": 1, "offset": 1}).json()
    assert len(first["decisions"]) == 1
    assert first["decisions"][0]["id"] != second["decisions"][0]["id"]
    assert first["total"] >= 5
    assert browser.get("/v1/decisions", params={"limit": 999}).status_code == 422


def test_disputes_endpoint_is_capped(browser):
    body = browser.get("/v1/disputes", params={"limit": 3}).json()
    cases = body.get("disputes", body if isinstance(body, list) else [])
    assert len(cases) == 3


def test_cards_screen_pages_and_caps_mandates_per_card(browser, loaded):
    _add_cards(loaded, 30)
    _add_mandates(loaded, "tok_sandbox_4242", 12)
    page = browser.get("/cards")
    assert page.status_code == 200
    assert "Page 1 of" in page.text
    assert "Newest 8 of " in page.text
    assert "on this card." in page.text
    first = browser.get("/cards", params={"page": 2})
    assert first.status_code == 200
    assert "tok_bulk_0024" in first.text or "0024" in first.text


def test_guard_screen_caps_the_mandate_list(browser, loaded):
    _add_mandates(loaded, "tok_sandbox_4242", 25)
    page = browser.get("/guard")
    assert page.status_code == 200
    assert "Newest 20 of" in page.text
    assert "mandates" in page.text
