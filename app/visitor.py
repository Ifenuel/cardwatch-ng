"""Try the guard with a card of your own.

The number is read once, checked against its own check digit, and then
dropped. It is never stored, never logged and never sent anywhere. The
answer shows the last four digits and the network name once; the database
keeps a token and no digits of the number at all.
"""
from __future__ import annotations

import secrets
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import guard, screens
from .security import read_cookie, sign_cookie
from .db import get_db
from .models import CardToken
from .timeutil import utcnow

router = APIRouter(include_in_schema=False)

REASON_TEXT = {
    "NO_MANDATE": "No live mandate exists for this card at this merchant. The cardholder never agreed to a repeat charge here.",
    "MANDATE_CANCELLED": "The cardholder cancelled this mandate. A cancelled mandate cannot be used again.",
    "MANDATE_EXPIRED": "The mandate has an end date and that date has passed.",
    "AMOUNT_OVER_CAP": "The amount is above the cap the cardholder agreed to for this merchant.",
    "FREQUENCY_EXCEEDED": "The number of charges the cardholder allowed for this period is already used.",
    "MERCHANT_BLOCKED": "The merchant is on the block list. No charge from this merchant is approved.",
    "CARD_FROZEN": "The card is frozen. Only the cardholder can unfreeze it.",
    "CARD_NOT_FOUND": "No card exists for this token.",
    "NOTICE_NOT_SENT": "The issuer did not send the cardholder notice before the first merchant charge.",
    "SUSPECTED_CARD_TESTING": "Six or more different cards hit this merchant in ten minutes, each at or below 100 naira. That is card testing.",
    "VELOCITY_EXCEEDED": "Too many attempts on this card in ten minutes.",
    "AMOUNT_OVER_LIMIT": "The amount is above the largest charge this service accepts. That limit is 1,000,000 naira.",
    "SECOND_FACTOR_MISSING": "This is a web card payment and the message has no fresh check with the card holder's bank.",
    "NEW_MERCHANT_LIMIT": "This card has never paid this merchant before and the amount is above the 50,000 naira limit for a new merchant online.",
    "NOTICE_CANCELLED": "The card holder cancelled the notice for this debit.",
    "NOTICE_AMOUNT_MISMATCH": "The notice told the card holder a different amount.",
}


def digits_only(value: str) -> str:
    return "".join(char for char in value if char.isdigit())


def luhn_ok(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def network_of(digits: str) -> str:
    prefix2 = digits[:2]
    prefix4 = digits[:4]
    if digits.startswith("4"):
        return "Visa"
    if prefix2 in {"51", "52", "53", "54", "55"}:
        return "Mastercard"
    if prefix4.isdigit() and 2221 <= int(prefix4) <= 2720:
        return "Mastercard"
    if prefix4 in {"5061", "5062"} or digits.startswith("65"):
        return "Verve"
    if prefix2 in {"34", "37"}:
        return "American Express"
    if digits.startswith("6"):
        return "Discover"
    return "Unknown"


VISITOR_COOKIE = "cw_card"


def visitor_token(request: Request) -> str:
    """A random name for this visitor's test card. It holds no digit of the number."""
    stored = read_cookie(request.cookies.get(VISITOR_COOKIE))
    if stored and stored.startswith("tok_visit_"):
        return stored
    return "tok_visit_" + secrets.token_hex(8)


def _page(request: Request, db: Session, context: dict, status_code: int = 200, token: str | None = None):
    cookie = screens._signed_in(request, db)
    response = screens._render(request, "visitor.html", {"page": "try", **context}, cookie, status_code=status_code)
    if token:
        response.set_cookie(
            VISITOR_COOKIE,
            sign_cookie(token),
            max_age=30 * 24 * 3600,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
        )
    return response


@router.get("/try", response_class=HTMLResponse)
def try_page(request: Request, db: Session = Depends(get_db)):
    return _page(
        request,
        db,
        {
            "form": {"merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "CIT", "entry_mode": "token"},
            "result": None,
        },
    )


@router.post("/try", response_class=HTMLResponse)
def try_submit(
    request: Request,
    card_number: str = Form(""),
    merchant_id: str = Form("MRCH-STREAM"),
    amount: str = Form("2500"),
    mit_indicator: str = Form("CIT"),
    entry_mode: str = Form("token"),
    db: Session = Depends(get_db),
):
    form = {
        "merchant_id": merchant_id,
        "amount": amount,
        "mit_indicator": mit_indicator,
        "entry_mode": entry_mode,
    }
    digits = digits_only(card_number)

    if len(digits) < 12 or len(digits) > 19:
        return _page(
            request,
            db,
            {"form": form, "result": {"error": "Enter a card number of 12 to 19 digits."}},
            status_code=422,
        )
    if not luhn_ok(digits):
        return _page(
            request,
            db,
            {
                "form": form,
                "result": {"error": "That number fails its own check digit. A test number such as 4111 1111 1111 1111 passes."},
            },
            status_code=422,
        )

    try:
        naira_value = Decimal(amount.replace(",", "").strip())
        if naira_value <= 0:
            raise ValueError
    except (InvalidOperation, ValueError):
        return _page(
            request,
            db,
            {"form": form, "result": {"error": "Enter the amount in naira, for example 2500."}},
            status_code=422,
        )

    last4 = digits[-4:]
    network = network_of(digits)
    token = visitor_token(request)
    card = db.scalar(select(CardToken).where(CardToken.token == token))
    if card is None:
        # the last four stay in this answer only; the row keeps no part of the number
        card = CardToken(token=token, last4="----", customer_id="visitor", status="active", created_at=utcnow())
        db.add(card)
        db.commit()
    # The full number ends here. Nothing below reads it again.

    decision = guard.authorise(
        db,
        bank_id=guard.host_bank_id(db),
        charge=guard.Charge(
            mti="0100",
            stan=f"{utcnow().microsecond:06d}",
            pan_token=token,
            merchant_id=merchant_id,
            amount=int(naira_value * 100),
            currency="NGN",
            entry_mode=entry_mode,
            mit_indicator=mit_indicator,
        ),
        source="visitor",
    )

    return _page(
        request,
        db,
        {
            "form": form,
            "result": {
                "decision": decision.decision,
                "amount": f"NGN {naira_value:,.2f}",
                "merchant_id": merchant_id,
                "last4": last4,
                "network": network,
                "mit_indicator": mit_indicator,
                "entry_mode": entry_mode,
                "latency_ms": decision.latency_ms,
                "reasons": [(code, REASON_TEXT.get(code, "")) for code in decision.reason_codes],
                "note": decision.note,
            },
        },
        token=token,
    )
