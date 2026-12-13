"""Server rendered screens. Plain HTML, no front end framework."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import guard
from .clock import assess
from .db import get_db
from .models import CardToken, Case, ComplaintStat, DecisionLog, Mandate
from .security import COOKIE_NAME, create_api_key, session_is_valid, start_session
from .timeutil import as_utc, utcnow

# Page sizes. Each page stays small however much data the lab collects.
CARDS_PER_PAGE = 24
MANDATES_PER_CARD = 8
GUARD_MANDATES = 20
GUARD_CARDS = 200

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def naira(value) -> str:
    if value is None:
        return "not stated"
    return "\u20a6{:,.2f}".format(float(value))


def naira_kobo(kobo) -> str:
    if kobo is None:
        return "not stated"
    return "\u20a6{:,.2f}".format(float(kobo) / 100)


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
templates.env.filters["day"] = day
templates.env.filters["dt"] = dt

router = APIRouter(include_in_schema=False)


def _signed_in(request: Request, db: Session) -> str | None:
    """Return a fresh cookie value when the visitor has no session yet."""
    if session_is_valid(db, request.cookies.get(COOKIE_NAME)):
        return None
    return start_session(db)


def _render(request: Request, name: str, context: dict, cookie: str | None, status_code: int = 200):
    response = templates.TemplateResponse(request=request, name=name, context=context, status_code=status_code)
    if cookie:
        response.set_cookie(
            COOKIE_NAME,
            cookie,
            max_age=60 * 60 * 12,
            httponly=True,
            samesite="lax",
            secure=False,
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
    return {
        "rows": rows,
        "breached": breached[:8],
        "breach_total": len(breached),
        "case_total": len(rows),
        "stats": stats,
        "access": access,
        "cbn": cbn,
        "today": utcnow(),
    }


@router.get("/", response_class=HTMLResponse)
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


def guard_context(db: Session, result=None, form=None) -> dict:
    cards = db.scalars(select(CardToken).order_by(CardToken.id).limit(GUARD_CARDS)).all()
    mandate_total = db.scalar(select(func.count()).select_from(Mandate)) or 0
    card_total = db.scalar(select(func.count()).select_from(CardToken)) or 0
    mandates = db.scalars(
        select(Mandate).order_by(Mandate.id.desc()).limit(GUARD_MANDATES)
    ).all()
    decisions = db.scalars(select(DecisionLog).order_by(DecisionLog.id.desc()).limit(8)).all()
    return {
        "page": "guard",
        "cards": cards,
        "card_total": card_total,
        "mandates": mandates,
        "mandate_total": mandate_total,
        "decisions": decisions,
        "result": result,
        "form": form or {"pan_token": cards[0].token if cards else "", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "MIT"},
        "reason_codes": guard.REASON_CODES,
    }


@router.get("/guard", response_class=HTMLResponse)
def guard_page(request: Request, db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    return _render(request, "guard.html", guard_context(db), cookie)


@router.post("/guard", response_class=HTMLResponse)
def guard_submit(
    request: Request,
    pan_token: str = Form(...),
    merchant_id: str = Form(...),
    amount: str = Form(...),
    mit_indicator: str = Form("CIT"),
    entry_mode: str = Form("ecom"),
    db: Session = Depends(get_db),
):
    cookie = _signed_in(request, db)
    form = {
        "pan_token": pan_token,
        "merchant_id": merchant_id,
        "amount": amount,
        "mit_indicator": mit_indicator,
        "entry_mode": entry_mode,
    }
    try:
        naira_value = Decimal(amount.replace(",", "").strip())
        if naira_value <= 0:
            raise ValueError
    except Exception:
        return _render(
            request,
            "guard.html",
            guard_context(db, form=form, result={"error": "Enter the amount in naira, for example 2500."}),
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
    )
    decision = guard.authorise(db, charge, source="screen")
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
    return _render(request, "guard.html", guard_context(db, result=result, form=form), cookie)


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
        )
        db.add(mandate)
        db.commit()
    return RedirectResponse("/guard", status_code=303)


@router.get("/cards", response_class=HTMLResponse)
def cards_page(request: Request, page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    total = db.scalar(select(func.count()).select_from(CardToken)) or 0
    pages = max(1, -(-total // CARDS_PER_PAGE))
    page = min(page, pages)
    cards = db.scalars(
        select(CardToken)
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
    return _render(
        request,
        "cards.html",
        {
            "page": "cards",
            "cards": cards,
            "by_token": by_token,
            "counts": counts,
            "total": total,
            "page_no": page,
            "pages": pages,
            "per_card": MANDATES_PER_CARD,
            "all_mandates": db.scalar(select(func.count()).select_from(Mandate)) or 0,
        },
        cookie,
    )


@router.post("/cards/{token}/freeze")
def freeze_card(token: str, db: Session = Depends(get_db)):
    card = db.scalar(select(CardToken).where(CardToken.token == token))
    if card is not None and card.status != "frozen":
        card.status = "frozen"
        card.frozen_at = utcnow()
        db.commit()
    return RedirectResponse("/cards", status_code=303)


@router.get("/sandbox", response_class=HTMLResponse)
def sandbox(request: Request, db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    return _render(
        request,
        "sandbox.html",
        {"page": "sandbox", "issued": None, "cards": db.scalars(select(CardToken)).all()},
        cookie,
    )


@router.post("/sandbox", response_class=HTMLResponse)
def sandbox_issue(request: Request, label: str = Form("sandbox"), db: Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    issued = create_api_key(db, label)
    return _render(
        request,
        "sandbox.html",
        {"page": "sandbox", "issued": issued, "label": label, "cards": db.scalars(select(CardToken)).all()},
        cookie,
    )
