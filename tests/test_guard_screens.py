"""The guard screen must answer every scenario with its named reason code."""

import pytest

from app.data import ensure_sandbox

SCENES = [
    ("tok_sandbox_4242", "MRCH-STREAM", "2500", "CIT", "contactless", "APPROVE", []),
    ("tok_sandbox_3310", "MRCH-STREAM", "5025", "MIT", "token", "DECLINE", ["AMOUNT_OVER_CAP"]),
    ("tok_sandbox_1881", "MRCH-STREAM", "2500", "MIT", "token", "DECLINE", ["NO_MANDATE"]),
    ("tok_sandbox_9090", "MRCH-STREAM", "2500", "CIT", "chip", "DECLINE", ["CARD_FROZEN"]),
    ("tok_sandbox_7312", "MRCH-STREAM", "2500", "MIT", "ecom", "DECLINE", ["MANDATE_EXPIRED"]),
    ("tok_sandbox_5501", "MRCH-STREAM", "2500", "MIT", "ecom", "DECLINE", ["MANDATE_CANCELLED"]),
    ("tok_sandbox_6600", "MRCH-STREAM", "2500", "MIT", "ecom", "DECLINE", ["NOTICE_NOT_SENT"]),
    ("tok_sandbox_0470", "MRCH-BLOCKED", "2500", "MIT", "ecom", "DECLINE", ["MERCHANT_BLOCKED"]),
]


@pytest.fixture
def browser(client, db):
    ensure_sandbox(db)
    return client


def test_every_scenario_answers_with_its_code(browser):
    for token, merchant, amount, mit, entry, decision, codes in SCENES:
        response = browser.post(
            "/guard",
            data={
                "pan_token": token,
                "merchant_id": merchant,
                "amount": amount,
                "mit_indicator": mit,
                "entry_mode": entry,
            },
        )
        assert response.status_code == 200, token
        assert decision in response.text, token
        for code in codes:
            assert code in response.text, (token, code)


def test_cardholder_tap_is_approved_without_a_mandate(browser):
    response = browser.post(
        "/guard",
        data={
            "pan_token": "tok_sandbox_1881",
            "merchant_id": "MRCH-STREAM",
            "amount": "2500",
            "mit_indicator": "CIT",
            "entry_mode": "contactless",
        },
    )
    assert "APPROVE" in response.text


def test_every_reason_code_has_a_sentence(browser):
    response = browser.get("/guard")
    assert "Entry mode alone does not decide the answer" in response.text
    for token, merchant, amount, mit, entry, decision, codes in SCENES:
        for code in codes:
            assert code in response.text
