"""The plain pages a visitor sees: the 404 page, the reason sentences, the language."""
from pathlib import Path

REASON = "The amount is above the largest charge this service accepts."


def test_unknown_address_gets_the_plain_page(browser):
    response = browser.get("/a-page-that-does-not-exist")
    assert response.status_code == 404
    assert "text/html" in response.headers["content-type"]
    assert "This page is not here." in response.text


def test_unknown_api_path_stays_json(browser):
    response = browser.get("/v1/no-such-endpoint")
    assert response.status_code in (404, 405)
    assert "application/json" in response.headers["content-type"]


def test_unknown_dispute_still_names_the_reference(browser):
    response = browser.get("/dispute/NG-999")
    assert response.status_code == 404
    assert "No dispute with that reference." in response.text
    assert "NG-999" in response.text


def test_guard_screen_explains_the_amount_limit(browser, loaded):
    response = browser.post(
        "/guard",
        data={
            "pan_token": "tok_sandbox_4242",
            "merchant_id": "MRCH-STREAM",
            "amount": "999999999999",
            "mit_indicator": "MIT",
            "entry_mode": "ecom",
        },
    )
    assert response.status_code == 200
    assert "AMOUNT_OVER_LIMIT" in response.text
    assert REASON in response.text


def test_try_screen_explains_the_amount_limit(browser, loaded):
    response = browser.post(
        "/try",
        data={
            "card_number": "5555555555554444",
            "merchant_id": "MRCH-STREAM",
            "amount": "999999999999",
            "mit_indicator": "MIT",
            "entry_mode": "token",
        },
    )
    assert response.status_code == 200
    assert "AMOUNT_OVER_LIMIT" in response.text
    assert REASON in response.text


def test_front_page_declares_its_language():
    page = Path(__file__).resolve().parents[1] / "index.html"
    assert 'lang="en"' in page.read_text(encoding="utf-8")
