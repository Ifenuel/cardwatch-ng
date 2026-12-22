"""Server rendered screens. Plain HTML, no front end framework."""
from __future__ import annotations

import csv
import io
import json
import re
import secrets
import time

from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from . import csrf, evidence, guard
from .config import get_settings
from .clock import assess
from .db import get_db
from .models import Bank, BankUser, CardMerchantBlock, CardToken, Case, ComplaintStat, DebitNotice, DecisionLog, Mandate
from .security import (
    COOKIE_NAME,
    check_password,
    create_api_key,
    end_session,
    hash_value,
    read_cookie,
    session_is_valid,
    session_user,
    sign_cookie,
    start_session,
)
from .timeutil import as_utc, utcnow

# Page sizes. Each page stays small however much data the lab collects.
CARDS_PER_PAGE = 24
MANDATES_PER_CARD = 8
GUARD_MANDATES = 20
GUARD_CARDS = 200

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.globals["csrf"] = csrf.token


def naira(value) -> str:
    if value is None:
        return "not stated"
    return "\u20a6{:,.2f}".format(float(value))


def naira_kobo(kobo) -> str:
    if kobo is None:
        return "not stated"
    return "\u20a6{:,.2f}".format(float(kobo) / 100)


KIND_LABEL = {
    "card_not_present_web": "card, paid online, no card present",
    "mobile_transfer": "bank transfer, not a card",
    "account_takeover": "account takeover",
    "card_present": "card, used at a terminal",
}


def kind(value) -> str:
    """Say what sort of debit a case is, so no reader has to guess."""
    return KIND_LABEL.get(str(value), "not stated")


def pct(value) -> str:
    if value is None:
        return "not stated"
    return "{:.2f}%".format(float(value))


def day(value) -> str:
    if value is None:
        return "not stated"
    if isinstance(value, datetime):
        return as_utc(value).strftime("%d %b %Y, %H:%M")
    return value.strftime("%d %b %Y")


def dt(value) -> str:
    if value is None:
        return "not stated"
    return as_utc(value).strftime("%d %b %Y, %H:%M UTC")


templates.env.filters["naira"] = naira
templates.env.filters["naira_kobo"] = naira_kobo
templates.env.filters["pct"] = pct
templates.env.filters["kind"] = kind
templates.env.filters["day"] = day
templates.env.filters["dt"] = dt

auth_router = APIRouter(include_in_schema=False)

OPEN_PATHS = {"/login", "/healthz", "/robots.txt", "/sitemap.xml"}
# The card holder self-service page has its own sign in, so it stays open on an install.
OPEN_PREFIXES = ("/mycard",)
HOLDER_COOKIE = "cw_holder"
HOLDER_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class SignInRequired(Exception):
    """A bank install keeps its screens behind a sign-in."""


def require_officer(request: Request, db: Session = Depends(get_db)):
    """On a bank install, only a signed in officer sees a bank screen."""
    if request.url.path in OPEN_PATHS or request.url.path.startswith(OPEN_PREFIXES):
        return None
    if get_settings().public_demo:
        return None
    user = session_user(db, request.cookies.get(COOKIE_NAME))
    if user is None:
        raise SignInRequired()
    bank = db.get(Bank, user.bank_id)
    request.state.officer_email = user.email
    request.state.bank_id = user.bank_id
    request.state.officer_role = user.role
    request.state.bank_name = bank.name if bank else ""
    return user


@auth_router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    """The sign-in screen of a bank install."""
    return _render(request, "login.html", {"page": "login", "error": None, "email": ""}, None)


@auth_router.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    db: Session = Depends(get_db),
):
    """Check the password against the officer record, then open a session for that officer."""
    address = (email or "").strip().lower()
    user = db.scalar(select(BankUser).where(func.lower(BankUser.email) == address))
    good = user is not None and not user.disabled and check_password(password or "", user.password_hash)
    if not good:
        time.sleep(0.4)
        return _render(
            request,
            "login.html",
            {"page": "login", "error": "The email or the password is not correct.", "email": address},
            None,
            status_code=401,
        )
    user.last_login_at = utcnow()
    db.commit()
    end_session(db, request.cookies.get(COOKIE_NAME))
    cookie = start_session(db, user.id)
    response = RedirectResponse("/desk", status_code=303)
    response.set_cookie(
        COOKIE_NAME,
        cookie,
        max_age=60 * 60 * get_settings().session_hours,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )
    return response


@auth_router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    """Close the session and send the officer back to the sign-in screen."""
    end_session(db, request.cookies.get(COOKIE_NAME))
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


def _cards_query(request: Request):
    """The cards of this bank, or every card on the public demo."""
    statement = select(CardToken).where(~CardToken.token.startswith("tok_visit_"))
    bank_id = viewer_bank(request)
    return statement if bank_id is None else statement.where(CardToken.bank_id == bank_id)


def viewer_bank(request: Request) -> int | None:
    """The bank of the signed in officer, or None on the public demo."""
    return getattr(request.state, "bank_id", None)


router = APIRouter(include_in_schema=False, dependencies=[Depends(require_officer)])


def _signed_in(request: Request, db: Session) -> str | None:
    """Return a fresh cookie value when the visitor has no session yet."""
    if session_is_valid(db, request.cookies.get(COOKIE_NAME)):
        return None
    return start_session(db)


def _render(request: Request, name: str, context: dict, cookie: str | None, status_code: int = 200):
    if cookie:
        # The page carries the token for the session cookie this response sets.
        request.state.new_session_cookie = cookie
    response = templates.TemplateResponse(request=request, name=name, context=context, status_code=status_code)
    if cookie:
        response.set_cookie(
            COOKIE_NAME,
            cookie,
            max_age=60 * 60 * 12,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path="/",
        )
    return response


def _cases(db: Session) -> list[tuple[Case, object]]:
    rows = db.scalars(select(Case).order_by(Case.reported_date.desc().nullslast(), Case.case_id)).all()
    return [(case, assess(case)) for case in rows]


def desk_context(db: Session) -> dict:
    rows = _cases(db)
    breached = [
        {"case": case, "clock": clock}
        for case, clock in rows
        if clock.overall in {"late", "overdue"}
    ]
    breached.sort(key=lambda row: (row["clock"].overall != "overdue", row["clock"].reported or date.min))
    stats = db.scalars(
        select(ComplaintStat).order_by(ComplaintStat.period.desc(), ComplaintStat.amount_claimed_ngn.desc())
    ).all()
    access = next((row for row in stats if row.bank.startswith("Access") and row.period == "FY2025"), None)
    cbn = next((row for row in stats if "CBN" in row.bank and row.period == "H2 2025"), None)
    card_cases = [case for case, _ in rows if str(case.dispute_class).startswith("card")]
    other_cases = len(rows) - len(card_cases)
    return {
        "card_cases": len(card_cases),
        "other_cases": other_cases,
        "rows": rows,
        "breached": breached[:8],
        "breach_total": len(breached),
        "case_total": len(rows),
        "stats": stats,
        "access": access,
        "cbn": cbn,
        "today": utcnow(),
    }


HOME = Path(__file__).resolve().parent / "static" / "home.html"


@router.get("/", include_in_schema=False)
def home(request: Request, db: Session = Depends(get_db)):
    """The front page. Served by the app, so it carries the same headers as every other page."""
    cookie = _signed_in(request, db)
    response = FileResponse(HOME, media_type="text/html")
    if cookie:
        response.set_cookie(
            COOKIE_NAME,
            cookie,
            max_age=60 * 60 * 12,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path="/",
        )
    return response


@router.get("/install", response_class=HTMLResponse)
def install_page(request: Request, db: Session = Depends(get_db)):
    """How a bank runs this inside its own network."""
    return _render(request, "install.html", {"page": "install"}, _signed_in(request, db))


@router.get("/audit", response_class=HTMLResponse)
def audit_page(request: Request, db: Session = Depends(get_db)):
    """Walk the decision chain and mark every check a bank asks about."""
    from . import readiness

    checks = readiness.run(db, viewer_bank(request))
    return _render(
        request,
        "audit.html",
        {"page": "audit", "checks": checks, "all_ok": all(c["ok"] for c in checks)},
        _signed_in(request, db),
    )


@router.get("/desk", response_class=HTMLResponse)
def desk(request: Request, db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    return _render(request, "desk.html", {"page": "desk", **desk_context(db)}, cookie)


@router.get("/disputes/{case_id}", response_class=HTMLResponse)
@router.get("/dispute/{case_id}", response_class=HTMLResponse)
def dispute(case_id: str, request: Request, db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    case = db.scalar(select(Case).where(Case.case_id == case_id))
    if case is None:
        return _render(request, "not_found.html", {"page": "desk", "case_id": case_id}, cookie, status_code=404)
    clock = assess(case)
    return _render(
        request,
        "dispute.html",
        {"page": "desk", "case": case, "clock": clock},
        cookie,
    )


def guard_context(db: Session, result=None, form=None, bank_id: int | None = None) -> dict:
    def cards_of_bank():
        statement = select(CardToken).where(~CardToken.token.startswith("tok_visit_"))
        return statement if bank_id is None else statement.where(CardToken.bank_id == bank_id)

    def mandates_of_bank():
        statement = select(Mandate)
        return statement if bank_id is None else statement.where(Mandate.bank_id == bank_id)

    def decisions_of_bank():
        statement = select(DecisionLog)
        return statement if bank_id is None else statement.where(DecisionLog.bank_id == bank_id)

    cards = db.scalars(cards_of_bank().order_by(CardToken.id).limit(GUARD_CARDS)).all()
    mandate_total = db.scalar(select(func.count()).select_from(mandates_of_bank().subquery())) or 0
    card_total = db.scalar(select(func.count()).select_from(cards_of_bank().subquery())) or 0
    mandates = db.scalars(mandates_of_bank().order_by(Mandate.id.desc()).limit(GUARD_MANDATES)).all()
    decisions = db.scalars(decisions_of_bank().order_by(DecisionLog.id.desc()).limit(8)).all()
    return {
        "page": "guard",
        "cards": cards,
        "card_total": card_total,
        "mandates": mandates,
        "mandate_total": mandate_total,
        "decisions": decisions,
        "result": result,
        "form": form or {"pan_token": cards[0].token if cards else "", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "MIT", "entry_mode": "ecom", "three_ds": "Y"},
        "reason_codes": guard.REASON_CODES,
    }


@router.get("/guard", response_class=HTMLResponse)
def guard_page(request: Request, db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    return _render(request, "guard.html", guard_context(db, bank_id=viewer_bank(request)), cookie)


@router.post("/guard", response_class=HTMLResponse)
def guard_submit(
    request: Request,
    pan_token: str = Form(...),
    merchant_id: str = Form(...),
    amount: str = Form(...),
    mit_indicator: str = Form("CIT"),
    entry_mode: str = Form("ecom"),
    three_ds: str = Form(""),
    db: Session = Depends(get_db),
):
    cookie = _signed_in(request, db)
    form = {
        "pan_token": pan_token,
        "merchant_id": merchant_id,
        "amount": amount,
        "mit_indicator": mit_indicator,
        "entry_mode": entry_mode,
        "three_ds": three_ds,
    }
    mit_indicator = "MIT" if mit_indicator.strip().upper() == "MIT" else "CIT"
    if not entry_mode.strip() in {"ecom", "chip", "contactless", "token", "nfc"}:
        entry_mode = "ecom"
    if len(pan_token.strip()) > 64 or len(merchant_id.strip()) > 64:
        return _render(
            request,
            "guard.html",
            guard_context(db, form=form, result={"error": "Choose a card token and a merchant from the list."}, bank_id=viewer_bank(request)),
            cookie,
            status_code=422,
        )
    try:
        naira_value = Decimal(amount.replace(",", "").strip())
        if not naira_value.is_finite() or naira_value <= 0 or naira_value > Decimal("1000000000000"):
            raise ValueError
    except Exception:
        return _render(
            request,
            "guard.html",
            guard_context(db, form=form, result={"error": "Enter the amount in naira, for example 2500."}, bank_id=viewer_bank(request)),
            cookie,
            status_code=422,
        )
    charge = guard.Charge(
        mti="0100",
        stan=f"{utcnow().microsecond:06d}",
        pan_token=pan_token,
        merchant_id=merchant_id,
        amount=int(naira_value * 100),
        currency="NGN",
        entry_mode=entry_mode,
        mit_indicator=mit_indicator,
        three_ds=(three_ds or None),
    )
    form.update({"mit_indicator": mit_indicator, "entry_mode": entry_mode, "three_ds": three_ds})
    decision = guard.authorise(db, charge, source="screen", bank_id=viewer_bank(request) or guard.host_bank_id(db))
    result = {
        "decision": decision.decision,
        "reason_codes": decision.reason_codes,
        "latency_ms": decision.latency_ms,
        "mandate_id": decision.matched_mandate_id,
        "note": decision.note,
        "amount": f"NGN {naira_value:,.2f}",
        "merchant_id": merchant_id,
        "pan_token": pan_token,
    }
    return _render(request, "guard.html", guard_context(db, result=result, form=form, bank_id=viewer_bank(request)), cookie)


@router.post("/guard/mandates/{mandate_id}/cancel")
def cancel_mandate(mandate_id: int, db: Session = Depends(get_db)):
    mandate = db.get(Mandate, mandate_id)
    if mandate is not None and mandate.status != "cancelled":
        mandate.status = "cancelled"
        mandate.cancelled_at = utcnow()
        db.commit()
    return RedirectResponse(f"/guard?cancelled={mandate_id}", status_code=303)


@router.post("/guard/mandates", response_class=HTMLResponse)
def create_mandate_form(
    request: Request,
    card_token: str = Form(...),
    merchant_id: str = Form(...),
    merchant_name: str = Form(...),
    max_amount: str = Form(...),
    period: str = Form("monthly"),
    max_count_per_period: int = Form(1),
    db: Session = Depends(get_db),
):
    cookie = _signed_in(request, db)
    try:
        cap = int(Decimal(max_amount.replace(",", "").strip()) * 100)
    except Exception:
        cap = 0
    card = db.scalar(select(CardToken).where(CardToken.token == card_token))
    if card and cap > 0:
        mandate = Mandate(
            card_token=card_token,
            merchant_id=merchant_id,
            merchant_name=merchant_name,
            max_amount=cap,
            period=period if period in guard.PERIOD_DAYS else "monthly",
            max_count_per_period=max(1, max_count_per_period),
            expires_at=utcnow().replace(microsecond=0) + timedelta(days=365),
            notice_sent_at=utcnow(),
            status="active",
            bank_id=viewer_bank(request),
        )
        db.add(mandate)
        db.commit()
    return RedirectResponse("/guard", status_code=303)


def cards_context(request: Request, db: Session, page: int = 1, issued: dict | None = None) -> dict:
    bank_id = viewer_bank(request)
    scope = ~CardToken.token.startswith("tok_visit_")
    if bank_id is not None:
        scope = and_(scope, CardToken.bank_id == bank_id)
    total = db.scalar(select(func.count()).select_from(CardToken).where(scope)) or 0
    pages = max(1, -(-total // CARDS_PER_PAGE))
    page = min(page, pages)
    cards = db.scalars(
        select(CardToken)
        .where(scope)
        .order_by(CardToken.id)
        .offset((page - 1) * CARDS_PER_PAGE)
        .limit(CARDS_PER_PAGE)
    ).all()
    tokens = [card.token for card in cards]
    counts: dict[str, int] = {}
    by_token: dict[str, list[Mandate]] = {}
    if tokens:
        counts = dict(
            db.execute(
                select(Mandate.card_token, func.count())
                .where(Mandate.card_token.in_(tokens))
                .group_by(Mandate.card_token)
            ).all()
        )
        shown = db.scalars(
            select(Mandate).where(Mandate.card_token.in_(tokens)).order_by(Mandate.id.desc())
        ).all()
        for mandate in shown:
            bucket = by_token.setdefault(mandate.card_token, [])
            if len(bucket) < MANDATES_PER_CARD:
                bucket.append(mandate)
    notices_by_token: dict[str, list[DebitNotice]] = {}
    if tokens:
        shown_notices = db.scalars(
            select(DebitNotice)
            .where(DebitNotice.card_token.in_(tokens))
            .order_by(DebitNotice.id.desc())
        ).all()
        for notice_row in shown_notices:
            bucket = notices_by_token.setdefault(notice_row.card_token, [])
            if len(bucket) < 4:
                bucket.append(notice_row)
    return {
        "page": "cards",
        "cards": cards,
        "by_token": by_token,
        "notices_by_token": notices_by_token,
        "counts": counts,
        "total": total,
        "page_no": page,
        "pages": pages,
        "per_card": MANDATES_PER_CARD,
        "notice": request.query_params.get("notice"),
        "issued": issued,
        "all_mandates": db.scalar(
            select(func.count()).select_from(Mandate)
            if bank_id is None
            else select(func.count()).select_from(Mandate).where(Mandate.bank_id == bank_id)
        ) or 0,
    }


@router.get("/cards", response_class=HTMLResponse)
def cards_page(request: Request, page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    return _render(request, "cards.html", cards_context(request, db, page), cookie)


@router.post("/cards/{token}/holder-code", response_class=HTMLResponse)
def issue_holder_code(token: str, request: Request, db: Session = Depends(get_db)):
    """Make a new sign-in code for the card holder. It is shown once and stored hashed."""
    cookie = _signed_in(request, db)
    card = db.scalar(select(CardToken).where(CardToken.token == token))
    if card is None or (viewer_bank(request) is not None and card.bank_id != viewer_bank(request)):
        return RedirectResponse("/cards?notice=" + quote("Card not found."), status_code=303)
    code = "".join(secrets.choice(HOLDER_CODE_ALPHABET) for _ in range(8))
    code = code[:4] + "-" + code[4:]
    card.holder_code_hash = hash_value(code)
    card.holder_code_set_at = utcnow()
    db.commit()
    issued = {"token": card.token, "last4": card.last4, "code": code}
    return _render(request, "cards.html", cards_context(request, db, 1, issued=issued), cookie)


@router.post("/cards")
def add_card(
    request: Request,
    token: str = Form(...),
    last4: str = Form(...),
    customer_id: str = Form(""),
    db: Session = Depends(get_db),
):
    """A bank adds a card token of its own. The card number never arrives here."""
    cookie = _signed_in(request, db)
    if not cookie and not get_settings().public_demo:
        return RedirectResponse("/login", status_code=303)
    token = (token or "").strip()
    last4 = (last4 or "").strip()
    reason = None
    if not re.fullmatch(r"[A-Za-z0-9_\-]{8,64}", token):
        reason = "A token needs 8 to 64 letters, numbers, dashes or underscores."
    elif not re.fullmatch(r"\d{4}", last4):
        reason = "Enter the last four digits of the card."
    elif db.scalar(select(CardToken).where(CardToken.token == token)) is not None:
        reason = "This token is already on the list."
    if reason:
        return RedirectResponse("/cards?notice=" + quote(reason), status_code=303)
    db.add(
        CardToken(
            token=token,
            last4=last4,
            status="active",
            customer_id=(customer_id or "").strip() or None,
            bank_id=viewer_bank(request),
        )
    )
    db.commit()
    return RedirectResponse("/cards", status_code=303)


@router.post("/cards/{token}/freeze")
def freeze_card(token: str, request: Request, db: Session = Depends(get_db)):
    card = db.scalar(select(CardToken).where(CardToken.token == token))
    if card is not None and viewer_bank(request) is not None and card.bank_id != viewer_bank(request):
        card = None
    if card is not None and card.status != "frozen":
        card.status = "frozen"
        card.frozen_at = utcnow()
        db.commit()
    return RedirectResponse("/cards", status_code=303)


@router.post("/cards/{token}/notices")
def add_notice(
    token: str,
    request: Request,
    merchant_id: str = Form(...),
    merchant_name: str = Form(...),
    amount: str = Form(...),
    hours: str = Form("48"),
    db: Session = Depends(get_db),
):
    """Send a named notice before a saved card debit. At least 24 hours ahead."""
    card = db.scalar(select(CardToken).where(CardToken.token == token))
    if card is None or (viewer_bank(request) is not None and card.bank_id != viewer_bank(request)):
        return RedirectResponse("/cards?notice=" + quote("Card not found."), status_code=303)
    try:
        kobo = int(Decimal(amount.replace(",", "").strip()) * 100)
        ahead = int(hours)
    except Exception:
        return RedirectResponse("/cards?notice=" + quote("Enter an amount and a number of hours."), status_code=303)
    if kobo <= 0 or ahead < 24:
        return RedirectResponse(
            "/cards?notice=" + quote("A notice needs an amount above zero and at least 24 hours before the debit."),
            status_code=303,
        )
    now = utcnow()
    db.add(
        DebitNotice(
            bank_id=card.bank_id,
            card_token=card.token,
            merchant_id=merchant_id.strip(),
            merchant_name=merchant_name.strip(),
            amount=kobo,
            currency="NGN",
            due_at=now + timedelta(hours=ahead),
            sent_at=now,
            status="sent",
        )
    )
    db.commit()
    return RedirectResponse("/cards", status_code=303)


@router.post("/cards/notices/{notice_id}/cancel")
def cancel_notice_form(notice_id: int, request: Request, db: Session = Depends(get_db)):
    notice = db.get(DebitNotice, notice_id)
    if notice is None:
        return RedirectResponse("/cards?notice=" + quote("Notice not found."), status_code=303)
    card = db.scalar(select(CardToken).where(CardToken.token == notice.card_token))
    if card is not None and viewer_bank(request) is not None and card.bank_id != viewer_bank(request):
        return RedirectResponse("/cards?notice=" + quote("Notice not found."), status_code=303)
    if notice.status != "cancelled":
        notice.status = "cancelled"
        notice.cancelled_at = utcnow()
        db.commit()
    return RedirectResponse("/cards", status_code=303)


@router.post("/cards/{token}/block-merchant")
def block_merchant_form(token: str, request: Request, merchant_id: str = Form(...), db: Session = Depends(get_db)):
    card = db.scalar(select(CardToken).where(CardToken.token == token))
    if card is None or (viewer_bank(request) is not None and card.bank_id != viewer_bank(request)):
        return RedirectResponse("/cards?notice=" + quote("Card not found."), status_code=303)
    merchant_id = merchant_id.strip()
    if not merchant_id:
        return RedirectResponse("/cards?notice=" + quote("Enter a merchant id to block."), status_code=303)
    row = db.scalar(
        select(CardMerchantBlock).where(
            CardMerchantBlock.card_token == token, CardMerchantBlock.merchant_id == merchant_id
        )
    )
    if row is None:
        db.add(CardMerchantBlock(card_token=token, merchant_id=merchant_id, reason="blocked by card holder", bank_id=card.bank_id))
        db.commit()
    return RedirectResponse("/cards", status_code=303)


@router.get("/sandbox", response_class=HTMLResponse)
def sandbox(request: Request, db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    return _render(
        request,
        "sandbox.html",
        {"page": "sandbox", "issued": None, "cards": db.scalars(_cards_query(request)).all()},
        cookie,
    )


@router.post("/sandbox/reset")
def sandbox_reset(db: Session = Depends(get_db)):
    from .data import reset_sandbox

    reset_sandbox(db)
    return RedirectResponse("/sandbox?reset=1", status_code=303)


@router.post("/sandbox", response_class=HTMLResponse)
def sandbox_issue(request: Request, label: str = Form("sandbox"), db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    issued = create_api_key(db, label, bank_id=viewer_bank(request))
    return _render(
        request,
        "sandbox.html",
        {"page": "sandbox", "issued": issued, "label": label, "cards": db.scalars(_cards_query(request)).all()},
        cookie,
    )


# --- Card holder self-service -------------------------------------------------

def _holder_card(request: Request, db: Session) -> CardToken | None:
    """The card that owns this holder cookie, or None."""
    token = read_cookie(request.cookies.get(HOLDER_COOKIE))
    if not token:
        return None
    card = db.scalar(select(CardToken).where(CardToken.token == token))
    if card is None or card.holder_code_hash is None:
        return None
    return card


def _holder_render(request: Request, db: Session, card: CardToken | None, error: str | None = None, status_code: int = 200, set_cookie: str | None = None, clear_cookie: bool = False):
    context = {"page": "mycard", "card": None, "error": error}
    if card is not None:
        notices = db.scalars(
            select(DebitNotice)
            .where(DebitNotice.card_token == card.token)
            .order_by(DebitNotice.id.desc())
            .limit(12)
        ).all()
        decisions = db.scalars(
            select(DecisionLog)
            .where(DecisionLog.pan_token == card.token)
            .order_by(DecisionLog.id.desc())
            .limit(10)
        ).all()
        blocks = db.scalars(
            select(CardMerchantBlock)
            .where(CardMerchantBlock.card_token == card.token)
            .order_by(CardMerchantBlock.id.desc())
            .limit(20)
        ).all()
        context.update({"card": card, "notices": notices, "decisions": decisions, "blocks": blocks})
    response = templates.TemplateResponse(request=request, name="mycard.html", context=context, status_code=status_code)
    if set_cookie:
        response.set_cookie(
            HOLDER_COOKIE,
            set_cookie,
            max_age=60 * 60 * 12,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path="/",
        )
    if clear_cookie:
        response.delete_cookie(HOLDER_COOKIE, path="/")
    return response


@router.get("/mycard", response_class=HTMLResponse)
def mycard_page(request: Request, db: Session = Depends(get_db)):
    return _holder_render(request, db, _holder_card(request, db))


@router.post("/mycard/signin", response_class=HTMLResponse)
def mycard_signin(
    request: Request,
    token: str = Form(""),
    code: str = Form(""),
    db: Session = Depends(get_db),
):
    """A card holder signs in with the token from their bank and the code the officer gave them."""
    card = db.scalar(select(CardToken).where(CardToken.token == (token or "").strip()))
    given = (code or "").strip().upper()
    good = card is not None and card.holder_code_hash is not None and secrets.compare_digest(hash_value(given), card.holder_code_hash)
    if not good:
        time.sleep(0.4)
        return _holder_render(
            request,
            db,
            None,
            error="The token or the code is not correct.",
            status_code=401,
        )
    return _holder_render(request, db, card, set_cookie=sign_cookie(card.token), status_code=200)


@router.post("/mycard/signout")
def mycard_signout():
    response = RedirectResponse("/mycard", status_code=303)
    response.delete_cookie(HOLDER_COOKIE, path="/")
    return response


@router.post("/mycard/freeze")
def mycard_freeze(request: Request, db: Session = Depends(get_db)):
    card = _holder_card(request, db)
    if card is not None and card.status != "frozen":
        card.status = "frozen"
        card.frozen_at = utcnow()
        db.commit()
    return RedirectResponse("/mycard", status_code=303)


@router.post("/mycard/notices/{notice_id}/cancel")
def mycard_cancel_notice(notice_id: int, request: Request, db: Session = Depends(get_db)):
    card = _holder_card(request, db)
    notice = db.get(DebitNotice, notice_id)
    if card is not None and notice is not None and notice.card_token == card.token and notice.status != "cancelled":
        notice.status = "cancelled"
        notice.cancelled_at = utcnow()
        db.commit()
    return RedirectResponse("/mycard", status_code=303)


@router.post("/mycard/block-merchant")
def mycard_block_merchant(request: Request, merchant_id: str = Form(""), db: Session = Depends(get_db)):
    card = _holder_card(request, db)
    merchant_id = (merchant_id or "").strip()[:64]
    if card is not None and merchant_id:
        row = db.scalar(
            select(CardMerchantBlock).where(
                CardMerchantBlock.card_token == card.token, CardMerchantBlock.merchant_id == merchant_id
            )
        )
        if row is None:
            db.add(CardMerchantBlock(card_token=card.token, merchant_id=merchant_id, reason="blocked by card holder", bank_id=card.bank_id))
            db.commit()
    return RedirectResponse("/mycard", status_code=303)


# --- Evidence pack ------------------------------------------------------------

@router.get("/evidence", response_class=HTMLResponse)
def evidence_page(request: Request, db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    pack = evidence.build_pack(db, viewer_bank(request))
    return _render(
        request,
        "evidence.html",
        {"page": "evidence", "pack": pack, "verdict": None},
        cookie,
    )


@router.post("/evidence/verify", response_class=HTMLResponse)
async def evidence_verify(
    request: Request,
    upload: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """An auditor uploads a pack and this install checks it against its saved records."""
    cookie = _signed_in(request, db)
    raw = await upload.read()
    verdict = None
    if len(raw) > 2_000_000:
        verdict = {"ok": False, "detail": "The file is too large to be an evidence pack."}
    else:
        try:
            pack = json.loads(raw.decode("utf-8"))
        except Exception:
            verdict = {"ok": False, "detail": "The file is not valid JSON."}
        else:
            verdict = evidence.verify_pack(db, pack, viewer_bank(request))
    pack = evidence.build_pack(db, viewer_bank(request))
    return _render(request, "evidence.html", {"page": "evidence", "pack": pack, "verdict": verdict}, cookie)


@router.get("/evidence/export.json")
def evidence_json(request: Request, db: Session = Depends(get_db)):
    pack = evidence.build_pack(db, viewer_bank(request))
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    return JSONResponse(
        pack,
        headers={"Content-Disposition": f'attachment; filename="cardwatch-evidence-{stamp}.json"'},
    )


@router.get("/evidence/export.csv")
def evidence_csv(request: Request, db: Session = Depends(get_db)):
    pack = evidence.build_pack(db, viewer_bank(request))
    out = io.StringIO()
    writer = csv.writer(out)
    for row in evidence.csv_rows(pack):
        writer.writerow(row)
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    return Response(
        out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="cardwatch-evidence-{stamp}.csv"'},
    )


# --- Shadow mode pilot report --------------------------------------------------

def shadow_report(db: Session, bank_id: int | None) -> dict:
    """What the guard would have declined during a shadow pilot."""
    scope = select(DecisionLog).where(DecisionLog.decision == "SHADOW")
    if bank_id is not None:
        scope = scope.where(DecisionLog.bank_id == bank_id)
    rows = db.scalars(scope.order_by(DecisionLog.id.desc())).all()
    by_reason: dict[str, int] = {}
    by_merchant: dict[str, dict] = {}
    by_token: dict[str, int] = {}
    total_amount = 0
    for row in rows:
        total_amount += int(row.amount)
        for code in row.reason_codes or []:
            by_reason[str(code)] = by_reason.get(str(code), 0) + 1
        bucket = by_merchant.setdefault(row.merchant_id, {"merchant_id": row.merchant_id, "charges": 0, "amount": 0})
        bucket["charges"] += 1
        bucket["amount"] += int(row.amount)
        by_token[row.pan_token] = by_token.get(row.pan_token, 0) + 1
    tokens = list(by_token.keys())
    last4 = {}
    if tokens:
        for card in db.scalars(select(CardToken).where(CardToken.token.in_(tokens))).all():
            last4[card.token] = card.last4
    by_card = [
        {"token": token, "last4": last4.get(token, "----"), "charges": count}
        for token, count in sorted(by_token.items(), key=lambda item: (-item[1], item[0]))[:10]
    ]
    return {
        "shadow_on_now": get_settings().shadow_mode,
        "total": len(rows),
        "total_amount_kobo": total_amount,
        "by_reason": dict(sorted(by_reason.items(), key=lambda item: (-item[1], item[0]))),
        "by_merchant": sorted(by_merchant.values(), key=lambda item: (-item["amount"], item["merchant_id"]))[:10],
        "by_card": by_card,
        "first_at": rows[-1].created_at if rows else None,
        "last_at": rows[0].created_at if rows else None,
        "recent": rows[:15],
    }


@router.get("/shadow", response_class=HTMLResponse)
def shadow_page(request: Request, db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    report = shadow_report(db, viewer_bank(request))
    return _render(request, "shadow.html", {"page": "shadow", "report": report}, cookie)


@router.get("/shadow/export.csv")
def shadow_csv(request: Request, db: Session = Depends(get_db)):
    report = shadow_report(db, viewer_bank(request))
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["what", "key", "count", "amount_naira"])
    writer.writerow(["total shadow declines", "", report["total"], f"{report['total_amount_kobo'] / 100:.2f}"])
    for code, count in report["by_reason"].items():
        writer.writerow(["reason code", code, count, ""])
    for merchant in report["by_merchant"]:
        writer.writerow(["merchant", merchant["merchant_id"], merchant["charges"], f"{merchant['amount'] / 100:.2f}"])
    for card in report["by_card"]:
        writer.writerow(["card", f"{card['token']} ..{card['last4']}", card["charges"], ""])
    writer.writerow([])
    writer.writerow(["created_at", "decision_id", "card_token", "merchant_id", "amount_naira", "reason_codes"])
    for row in report["recent"]:
        writer.writerow(
            [
                as_utc(row.created_at).isoformat(),
                row.id,
                row.pan_token,
                row.merchant_id,
                f"{int(row.amount) / 100:.2f}",
                " ".join(row.reason_codes or []),
            ]
        )
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    return Response(
        out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="cardwatch-shadow-pilot-{stamp}.csv"'},
    )
