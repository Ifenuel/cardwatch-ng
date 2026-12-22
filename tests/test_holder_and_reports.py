"""Card holder self-service, the evidence pack and the shadow pilot report."""
import json
import re
from datetime import timedelta

import pytest

from app import evidence, guard
from app.config import reset_settings_cache
from app.models import CardToken, DebitNotice, DecisionLog
from app.timeutil import utcnow


def _code_from(page: str) -> str:
    match = re.search(r"([A-Z2-9]{4}-[A-Z2-9]{4})", page)
    assert match, "no sign-in code in the cards page"
    return match.group(1)


def _issue_code(browser, token: str = "tok_sandbox_4242") -> str:
    answer = browser.post(f"/cards/{token}/holder-code")
    assert answer.status_code == 200
    return _code_from(answer.text)


def _sign_in(browser, token: str, code: str):
    return browser.post("/mycard/signin", data={"token": token, "code": code})


def _new_client(session_factory):
    from tests.conftest import FormClient
    from app.main import app
    from app.db import get_db

    def override():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override
    client = FormClient(app)
    return client


def test_officer_makes_a_holder_code_once_and_it_is_stored_hashed(browser, loaded):
    page = browser.post("/cards/tok_sandbox_4242/holder-code").text
    code = _code_from(page)
    assert "shown once" in page
    assert "tok_sandbox_4242" in page
    with loaded() as db:
        card = db.query(CardToken).filter(CardToken.token == "tok_sandbox_4242").one()
        assert card.holder_code_hash is not None
        assert code not in card.holder_code_hash
        assert card.holder_code_set_at is not None


def test_wrong_code_is_refused_and_right_code_opens_the_card(browser, loaded):
    code = _issue_code(browser)
    bad = _sign_in(browser, "tok_sandbox_4242", "AAAA-0000")
    assert bad.status_code == 401
    assert "not correct" in bad.text
    good = _sign_in(browser, "tok_sandbox_4242", code)
    assert good.status_code == 200
    assert "Card ending" in good.text
    assert "tok_sandbox_4242" in good.text


def test_holder_sees_a_notice_and_cancels_it_so_the_guard_declines(browser, loaded):
    with loaded() as db:
        card = db.query(CardToken).filter(CardToken.token == "tok_sandbox_4242").one()
        notice = DebitNotice(
            bank_id=card.bank_id,
            card_token=card.token,
            merchant_id="MRCH-STREAM",
            merchant_name="Holder Shop",
            amount=250_000,
            currency="NGN",
            due_at=utcnow() + timedelta(hours=48),
            sent_at=utcnow(),
            status="sent",
        )
        db.add(notice)
        db.commit()
        notice_id = notice.id
    code = _issue_code(browser)
    page = _sign_in(browser, "tok_sandbox_4242", code).text
    assert "Holder Shop" in page
    assert "Cancel this debit" in page
    browser.post(f"/mycard/notices/{notice_id}/cancel")
    with loaded() as db:
        assert db.get(DebitNotice, notice_id).status == "cancelled"
    # The guard now refuses the charge that notice described.
    with loaded() as db:
        charge = guard.Charge("0100", "000123", "tok_sandbox_4242", "MRCH-STREAM", 250_000, "NGN", "ecom", "MIT")
        decision = guard.authorise(db, charge, source="test")
        assert decision.decision == "DECLINE"
        assert "NOTICE_CANCELLED" in decision.reason_codes


def test_holder_freeze_stops_every_charge(browser, loaded):
    code = _issue_code(browser)
    _sign_in(browser, "tok_sandbox_4242", code)
    browser.post("/mycard/freeze")
    with loaded() as db:
        assert db.query(CardToken).filter(CardToken.token == "tok_sandbox_4242").one().status == "frozen"
        charge = guard.Charge("0100", "000124", "tok_sandbox_4242", "MRCH-STREAM", 100_000, "NGN", "ecom", "MIT")
        decision = guard.authorise(db, charge, source="test")
        assert decision.decision == "DECLINE"
        assert "CARD_FROZEN" in decision.reason_codes


def test_holder_blocks_one_merchant_and_the_card_works_elsewhere(browser, loaded):
    code = _issue_code(browser)
    _sign_in(browser, "tok_sandbox_4242", code)
    browser.post("/mycard/block-merchant", data={"merchant_id": "MRCH-WEB-PUR"})
    with loaded() as db:
        blocked = guard.authorise(
            db, guard.Charge("0100", "000125", "tok_sandbox_4242", "MRCH-WEB-PUR", 100_000, "NGN", "ecom", "CIT", three_ds="Y"), source="test"
        )
        assert blocked.decision == "DECLINE"
        assert "MERCHANT_BLOCKED" in blocked.reason_codes
        other = guard.authorise(
            db, guard.Charge("0100", "000126", "tok_sandbox_4242", "MRCH-OTHER", 100_000, "NGN", "ecom", "CIT", three_ds="Y"), source="test"
        )
        assert other.decision == "APPROVE"


def test_one_holder_cannot_touch_another_cards_notice(browser, loaded):
    with loaded() as db:
        other = CardToken(token="tok_holder_other", last4="8888", status="active", holder_code_hash=None)
        db.add(other)
        db.flush()
        notice = DebitNotice(
            card_token="tok_holder_other",
            merchant_id="MRCH-OTHER",
            merchant_name="Other Shop",
            amount=500_000,
            currency="NGN",
            due_at=utcnow() + timedelta(hours=48),
            sent_at=utcnow(),
            status="sent",
        )
        db.add(notice)
        db.commit()
        other_id = notice.id
    code = _issue_code(browser)
    _sign_in(browser, "tok_sandbox_4242", code)
    browser.post(f"/mycard/notices/{other_id}/cancel")
    with loaded() as db:
        assert db.get(DebitNotice, other_id).status == "sent"


def test_holder_cookie_needs_a_real_card_and_code(browser, loaded):
    # No code was ever made for this card, so a forged cookie is refused.
    browser.cookies.set("cw_holder", "tok_sandbox_4242.forged")
    page = browser.get("/mycard").text
    assert "Sign in" in page
    assert "Card ending" not in page


def test_sign_out_closes_the_holder_page(browser, loaded):
    code = _issue_code(browser)
    _sign_in(browser, "tok_sandbox_4242", code)
    assert "Card ending" in browser.get("/mycard").text
    browser.post("/mycard/signout")
    assert "Sign in" in browser.get("/mycard").text


def test_evidence_pack_signs_verifies_and_catches_a_change(browser, loaded):
    with loaded() as db:
        charge = guard.Charge("0100", "000200", "tok_sandbox_4242", "MRCH-STREAM", 250_000, "NGN", "ecom", "MIT")
        guard.authorise(db, charge, source="test")
    answer = browser.get("/evidence/export.json")
    assert answer.status_code == 200
    pack = answer.json()
    assert pack["kind"] == "cardwatch-evidence-pack"
    assert pack["decisions"]["total"] >= 1
    assert pack["chain"]["intact"] is True
    with loaded() as db:
        verdict = evidence.verify_pack(db, pack)
        assert verdict["ok"] is True
        assert verdict["signature_ok"] is True
        assert verdict["rows_ok"] is True
        # Change one field: the signature and digest stop matching.
        changed = json.loads(json.dumps(pack))
        changed["decisions"]["decline"] = 999
        assert evidence.verify_pack(db, changed)["ok"] is False
        # Change one saved decision row: the digest stops matching.
        row = db.query(DecisionLog).order_by(DecisionLog.id.desc()).first()
        row.amount = row.amount + 1
        db.commit()
        verdict = evidence.verify_pack(db, pack)
        assert verdict["signature_ok"] is True
        assert verdict["rows_ok"] is False
        assert verdict["ok"] is False


def test_evidence_page_checks_an_uploaded_pack(browser, loaded):
    with loaded() as db:
        guard.authorise(db, guard.Charge("0100", "000201", "tok_sandbox_4242", "MRCH-STREAM", 250_000, "NGN", "ecom", "MIT"), source="test")
    pack = browser.get("/evidence/export.json").content
    good = browser.post("/evidence/verify", files={"upload": ("pack.json", pack, "application/json")})
    assert good.status_code == 200
    assert "The signature holds" in good.text
    tampered = json.loads(pack)
    tampered["decisions"]["approve"] = 0
    bad = browser.post(
        "/evidence/verify", files={"upload": ("pack.json", json.dumps(tampered).encode(), "application/json")}
    )
    assert "signature does not match" in bad.text
    garbage = browser.post("/evidence/verify", files={"upload": ("x.json", b"not json", "application/json")})
    assert "not valid JSON" in garbage.text


def test_evidence_csv_export_lists_the_facts(browser, loaded):
    answer = browser.get("/evidence/export.csv")
    assert answer.status_code == 200
    assert "text/csv" in answer.headers["content-type"]
    assert "CardWatch NG - Evidence pack" in answer.text
    assert "Document details" in answer.text
    assert "Record integrity" in answer.text
    assert "rows digest" in answer.text.lower()
    assert "Pack signature" in answer.text


def test_evidence_pdf_export_is_a_branded_document(browser, loaded):
    answer = browser.get("/evidence/export.pdf")
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "application/pdf"
    assert "attachment" in answer.headers["content-disposition"]
    assert answer.content[:5] == b"%PDF-"
    assert len(answer.content) > 4000


def test_shadow_pdf_export_is_a_branded_document(browser, loaded):
    answer = browser.get("/shadow/export.pdf")
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "application/pdf"
    assert answer.content[:5] == b"%PDF-"
    assert len(answer.content) > 3000


def test_shadow_report_counts_what_shadow_mode_recorded(browser, loaded, monkeypatch):
    monkeypatch.setenv("SHADOW_MODE", "1")
    reset_settings_cache()
    try:
        with loaded() as db:
            # No mandate for this merchant, so the guard would decline it.
            charge = guard.Charge("0100", "000300", "tok_sandbox_4242", "MRCH-SHADOW", 900_000, "NGN", "ecom", "MIT")
            decision = guard.authorise(db, charge, source="test")
            assert decision.decision == "APPROVE"
            assert decision.note and "shadow" in decision.note
            stored = db.query(DecisionLog).filter(DecisionLog.merchant_id == "MRCH-SHADOW").one()
            assert stored.decision == "SHADOW"
            assert "NO_MANDATE" in stored.reason_codes
        page = browser.get("/shadow").text
        assert "Shadow mode is on" in page
        assert "MRCH-SHADOW" in page
        assert "NO_MANDATE" in page
        report = browser.get("/shadow/export.csv")
        assert report.status_code == 200
        assert "CardWatch NG - Shadow pilot report" in report.text
        assert "Would-be declines" in report.text
        assert "MRCH-SHADOW" in report.text
        assert "NO_MANDATE" in report.text
    finally:
        monkeypatch.delenv("SHADOW_MODE", raising=False)
        reset_settings_cache()


def test_shadow_report_is_empty_and_says_so_when_off(browser, loaded):
    page = browser.get("/shadow")
    assert page.status_code == 200
    text = page.text
    assert "Shadow mode is off" in text
    assert "No shadow record" in text


def test_sandbox_reset_keeps_the_chain_intact(browser, loaded):
    from app.audit import verify
    from app.data import reset_sandbox

    with loaded() as db:
        guard.authorise(db, guard.Charge("0100", "000400", "tok_sandbox_4242", "MRCH-STREAM", 250_000, "NGN", "ecom", "MIT"), source="test")
        assert verify(db)[0] is True
        reset_sandbox(db)
        ok, rows = verify(db)
        assert ok is True
        # Only real cards remain in the chain after the demo rows are cleared.
        assert rows == 0


def test_public_demo_readiness_passes_with_no_bank_row(browser, loaded):
    from app import readiness

    with loaded() as db:
        checks = {check["name"]: check for check in readiness.run(db)}
        assert checks["A bank exists"]["ok"] is True
