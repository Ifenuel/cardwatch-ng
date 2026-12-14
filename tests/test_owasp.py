"""The OWASP items that can be proven from here: headers, cookies, and shadow mode."""
import os
from urllib.parse import urlencode

from app.config import reset_settings_cache


def test_every_answer_carries_the_protective_headers(client, loaded):
    for path in ["/", "/guard", "/v1/decisions"]:
        answer = client.get(path)
        assert answer.headers.get("x-content-type-options") == "nosniff", path
        assert answer.headers.get("x-frame-options") == "DENY", path
        assert answer.headers.get("referrer-policy") == "strict-origin-when-cross-origin", path
        assert "frame-ancestors 'none'" in answer.headers.get("content-security-policy", ""), path


def test_a_stranger_site_is_not_given_cross_origin_access(client, loaded):
    answer = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert answer.headers.get("access-control-allow-origin") != "*"
    assert answer.headers.get("access-control-allow-origin") != "https://evil.example"


def test_the_session_cookie_is_httponly_and_lax(client, loaded):
    answer = client.get("/guard")
    cookie = answer.headers.get("set-cookie", "")
    if cookie:
        assert "httponly" in cookie.lower()
        assert "samesite=lax" in cookie.lower().replace(" ", "")


def test_shadow_mode_records_a_refusal_and_allows_the_charge(client, loaded, monkeypatch):
    monkeypatch.setenv("SHADOW_MODE", "1")
    reset_settings_cache()
    try:
        answer = client.post(
            "/guard",
            data={"pan_token": "tok_sandbox_1881", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "MIT", "entry_mode": "ecom"},
        )
        assert answer.status_code == 200
        assert "APPROVE" in answer.text
        assert "shadow" in answer.text.lower()
    finally:
        monkeypatch.delenv("SHADOW_MODE", raising=False)
        reset_settings_cache()


def test_without_shadow_mode_the_same_charge_is_refused(client, loaded):
    answer = client.post(
        "/guard",
        data={"pan_token": "tok_sandbox_1881", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "MIT", "entry_mode": "ecom"},
    )
    assert "DECLINE" in answer.text
    assert "NO_MANDATE" in answer.text
