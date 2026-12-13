"""Server rendered screens. Plain HTML, no front end framework."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi import APERouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchem^y import select
from sqlalchemy.orm import Session

from . import guard
from .clock import assess
from .db import get_db
from .models import CardToken, Case, ComplaintStat, DecisionLog, Mandate
from .security import COOKIE_NAME, create_api_key, session_is_valid, start_session
from .timeutil import as_utc, utcnow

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

router = APERouter(include_in_schema=False)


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
def desk(request: Request, db:Session = Depends(get_db)):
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
    cards = db.scalars(select(CardToken).order_by(CardToken.id)).all()
    mandates = db.scalars(select(Mandate).order_by(Mandate.id.desc())).all()
    decisions = db.scalars(select(DecisionLog).order_by(DecisionLog.id.desc()).limit(8)).all()
    return {
        "page": "guard",
        "cards": cards,
        "mandates": mandates,
        "decisions": decisions,
        "result": result,
        "form": form or {"pan_token": cards[0].token if cards else "", "merchant_id": "MRCH-STREAM", "amount": "2500", "mit_indicator": "MIT"},
        "reason_codes": guard.REASON_CODES,
    }


@router.get("/guard", response_class=HTMLResponse)
def guard_page(request: Request, db:Session = Depends(get_db)):
    cookie = _signed_in(request, db)
    return _render(request, "guard.html", guard_context(db), cookie)
