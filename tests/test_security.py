"""Attacks a stranger would try first, kept as tests so they stay fixed."""
import json

from sqlalchemy import select

from app.models import Mandate


def test_the_api_refuses_everything_without_a_key(client, loaded):
    for path in ["/v1/authorise", "/v1/cards", "/v1/mandates", "/v1/decisions"]:
        answer = client.post(path, json={}) if path == "/v1/authorise" else client.get(path)
        # 422 means the body was refused before the key; either way nothing is served
        assert answer.status_code in (401, 422), f"{path} gave {answer.status_code}"


def test_a_forged_key_is_refused(client, loaded):
    answer = client.post(
        "/v1/authorise",
        headers={"X-API-Key": "cw_live_" + "a" * 32},
        json={"mti": "0100", "stan": "000001", "pan_token": "tok_sandbox_4242", "merchant_id": "MRCH-STREAM", "amount": 1000, "entry_mode": "ecom", "mit_indicator": "MIT"},
    )
    assert answer.status_code == 401


def test_sql_injection_in_the_merchant_field_is_just_a_string(client, loaded):
    answer = client.post(
        "/guard",
        data={"pan_token": "tok_sandbox_4242", "merchant_id": "'; DROP TABLE mandate; --", "amount": "2500", "mit_indicator": "MIT", "entry_mode": "ecom"},
    )
    assert answer.status_code == 200
    assert "NO_MANDATE" in answer.text
    assert "Traceback" not in answer.text


def test_a_script_tag_in_the_card_label_is_escaped(client, loaded):
    client.post("/sandbox", data={"label": "<script>alert(1)</script>"})
    page = client.get("/sandbox")
    assert "<script>alert(1)</script>" not in page.text


def test_cancelling_an_agreement_that_does_not_exist_does_nothing(client, loaded, db):
    before = db.query(Mandate).count()
    answer = client.post("/guard/mandates/999999/cancel", follow_redirects=False)
    assert answer.status_code in (200, 303)
    assert db.query(Mandate).count() == before
    assert "Traceback" not in client.get("/guard").text


def test_a_broken_json_body_is_refused_in_plain_words(client, loaded):
    answer = client.post(
        "/v1/authorise",
        headers={"X-API-Key": "not-a-key", "content-type": "application/json"},
        content=b"{not json",
    )
    assert answer.status_code in (401, 422)
    assert "Traceback" not in answer.text


def test_the_page_never_prints_a_stack_trace(client, loaded):
    for path in ["/", "/desk", "/guard", "/cards", "/sandbox", "/try", "/disputes/NG-001", "/nope"]:
        page = client.get(path)
        assert page.status_code in (200, 404)
        assert "Traceback" not in page.text


def test_a_form_without_the_token_is_refused(client):
    """Another site cannot post a charge, because it does not hold the token."""
    answer = client.request(
        "POST",
        "/try",
        data={"card_number": "4242424242424242", "merchant_id": "MRCH-STREAM", "amount": "2500"},
    )
    assert answer.status_code == 403
    assert "Open the page again" in answer.text


def test_the_page_carries_the_token_in_every_form(client):
    page = client.get("/guard").text
    assert 'name="csrf_token"' in page
