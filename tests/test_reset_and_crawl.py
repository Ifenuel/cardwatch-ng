"""The reset button, robots and sitemap, and every page reaching the ones it links."""
import re

from sqlalchemy import select

from app.models import Mandate


def test_robots_points_at_the_sitemap(client):
    page = client.get("/robots.txt")
    assert page.status_code == 200
    assert "Sitemap: https://cardwatch-ng.vercel.app/sitemap.xml" in page.text


def test_sitemap_lists_the_cases(client, loaded):
    page = client.get("/sitemap.xml")
    assert page.status_code == 200
    assert page.text.startswith("<?xml")
    assert "/disputes/NG-001" in page.text
    assert "/guard" in page.text


def test_reset_puts_a_cancelled_demo_agreement_back(client, loaded, db):
    mandate = db.scalar(select(Mandate).where(Mandate.merchant_id == "MRCH-STREAM"))
    mandate.status = "cancelled"
    db.commit()

    answer = client.post("/sandbox/reset", follow_redirects=False)
    assert answer.status_code == 303
    assert answer.headers["location"].startswith("/sandbox")

    db.expire_all()
    again = db.scalar(select(Mandate).where(Mandate.merchant_id == "MRCH-STREAM"))
    assert again is not None
    assert again.status == "active"


def test_reset_clears_the_charges_that_pointed_at_an_agreement(client, loaded, db):
    """A charge record points at an agreement, so the order of the delete matters."""
    from app.models import DecisionLog

    answer = client.post("/sandbox", data={"label": "reset probe"})
    assert answer.status_code == 200
    charge = client.post(
        "/v1/authorise",
        headers={"X-API-Key": "not-a-key"},
        json={"mti": "0100", "stan": "000001", "pan_token": "tok_sandbox_4242", "merchant_id": "MRCH-STREAM", "amount": 1000, "entry_mode": "ecom", "mit_indicator": "MIT"},
    )
    assert charge.status_code == 401
    db.add(
        DecisionLog(
            mti="0100",
            stan="000900",
            pan_token="tok_sandbox_4242",
            merchant_id="MRCH-STREAM",
            amount=1000,
            entry_mode="ecom",
            mit_indicator="MIT",
            decision="APPROVE",
            reason_codes=[],
            matched_mandate_id=db.scalar(select(Mandate.id)),
            latency_ms=1,
        )
    )
    db.commit()
    assert client.post("/sandbox/reset", follow_redirects=False).status_code == 303
    db.expire_all()
    assert db.query(DecisionLog).filter(DecisionLog.pan_token == "tok_sandbox_4242").count() == 0


def test_every_page_link_is_a_page_or_a_file(client, loaded):
    pages = ["/", "/desk", "/guard", "/cards", "/sandbox", "/try", "/disputes/NG-001"]
    checked = set()
    for path in pages:
        body = client.get(path).text
        for target in re.findall(r'href="(/[^"]*)"', body):
            if target in checked or target.startswith("/static/"):
                continue
            checked.add(target)
            assert client.get(target).status_code in (200, 405), f"{target} from {path}"
    assert len(checked) > 8


def test_the_desk_still_opens_when_no_figures_are_loaded(client):
    """A fresh install has no rows. The page must say so, not break."""
    page = client.get("/desk")
    assert page.status_code == 200
    assert "not loaded" in page.text


def test_reset_puts_a_frozen_demo_card_back_to_frozen(client, loaded, db):
    from app.models import CardToken

    card = db.scalar(select(CardToken).where(CardToken.token == "tok_sandbox_9090"))
    card.status = "active"
    db.commit()
    assert client.post("/sandbox/reset", follow_redirects=False).status_code == 303
    db.expire_all()
    assert db.scalar(select(CardToken).where(CardToken.token == "tok_sandbox_9090")).status == "frozen"


def test_the_sandbox_card_tap_keeps_working_when_pressed_many_times(client, loaded):
    """A visitor presses the scene button again and again. It must keep answering."""
    from app.models import CardToken

    for step in range(8):
        answer = client.post(
            "/guard",
            data={"pan_token": "tok_sandbox_4242", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "CIT", "entry_mode": "contactless"},
        )
        assert answer.status_code == 200
        assert "VELOCITY_EXCEEDED" not in answer.text, f"stopped answering on press {step + 1}"
