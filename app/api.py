"""The guard and desk API, version 1."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import guard, iso8583
from .clock import assess
from .db import get_db
from .letters import build_letter
from .consent import default_wording, fingerprint
from .models import ApiKey, CardMerchantBlock, CardToken, Case, DebitNotice, DecisionLog, Mandate, MerchantBlock
from .security import (
    COOKIE_NAME,
    api_key_from_request,
    create_api_key,
    session_is_valid,
)
from .timeutil import as_utc, utcnow
from .velocity import get_store, local_limiter

router = APIRouter(prefix="/v1", tags=["guard"])

RATE_LIMIT_PER_MINUTE = 100


class AuthoriseIn(BaseModel):
    mti: str = "0100"
    stan: str
    pan_token: str
    merchant_id: str
    amount: int = Field(gt=0, description="amount in kobo")
    currency: str = "NGN"
    entry_mode: str = "ecom"
    mit_indicator: str = "CIT"
    three_ds: str | None = None
    network_transaction_id: str | None = None


class MandateIn(BaseModel):
    card_token: str
    merchant_id: str
    merchant_name: str
    max_amount: int = Field(gt=0, description="cap in kobo")
    period: str = "monthly"
    max_count_per_period: int = Field(gt=0, default=1)
    expires_at: datetime
    notice_sent_at: datetime | None = None
    terms_text: str | None = None


class BlockIn(BaseModel):
    reason: str | None = None


class NoticeIn(BaseModel):
    card_token: str
    merchant_id: str
    merchant_name: str
    amount: int = Field(gt=0, description="amount in kobo")
    currency: str = "NGN"
    due_at: datetime


class IsoIn(BaseModel):
    message_hex: str = Field(description="the full ISO 8583 message as hex")


class KeyIn(BaseModel):
    label: str = "sandbox"


def caller(
    request: Request,
    x_api_key: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> str:
    """A request needs a sandbox key or a browser session. No sign up either way."""
    if x_api_key:
        key = api_key_from_request(db, x_api_key)
        if key is None:
            raise HTTPException(status_code=401, detail="invalid or revoked api key")
        store = get_store()
        allowed = True
        if store.available:
            try:
                allowed = store.hit(f"rate:{key.prefix}", 60, utcnow().timestamp()) <= RATE_LIMIT_PER_MINUTE
            except RuntimeError:
                allowed = local_limiter.allow(key.prefix, RATE_LIMIT_PER_MINUTE)
        else:
            allowed = local_limiter.allow(key.prefix, RATE_LIMIT_PER_MINUTE)
        if not allowed:
            raise HTTPException(status_code=429, detail="rate limit is 100 calls a minute per key")
        key.last_used_at = utcnow()
        db.commit()
        return "api_key"
    if session_is_valid(db, request.cookies.get(COOKIE_NAME)):
        return "session"
    raise HTTPException(status_code=401, detail="send X-API-Key or use the sandbox page")


@router.post("/authorise")
def authorise(payload: AuthoriseIn, request: Request, db: Session = Depends(get_db)):
    source = caller(request, request.headers.get("x-api-key"), db)
    charge = guard.Charge(
        mti=payload.mti,
        stan=payload.stan,
        pan_token=payload.pan_token,
        merchant_id=payload.merchant_id,
        amount=payload.amount,
        currency=payload.currency,
        entry_mode=payload.entry_mode,
        mit_indicator=payload.mit_indicator,
        three_ds=payload.three_ds,
        network_transaction_id=payload.network_transaction_id,
    )
    decision = guard.authorise(
        db, charge, source="lab" if source == "api_key" else "screen", bank_id=guard.host_bank_id(db)
    )
    return {
        "decision_id": decision.decision_id,
        "decision": decision.decision,
        "reason_codes": decision.reason_codes,
        "mandate_id": decision.matched_mandate_id,
        "latency_ms": decision.latency_ms,
        "note": decision.note,
    }


@router.get("/cards")
def list_cards(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    caller(request, x_api_key, db)
    total = db.scalar(
        select(func.count()).select_from(CardToken).where(~CardToken.token.startswith("tok_visit_"))
    ) or 0
    cards = db.scalars(
        select(CardToken)
        .where(~CardToken.token.startswith("tok_visit_"))
        .order_by(CardToken.id)
        .offset(offset)
        .limit(limit)
    ).all()
    result = []
    for card in cards:
        mandates = db.scalars(select(Mandate).where(Mandate.card_token == card.token)).all()
        result.append(
            {
                "token": card.token,
                "last4": card.last4,
                "status": card.status,
                "customer_id": card.customer_id,
                "merchants": [
                    {
                        "mandate_id": m.id,
                        "merchant_id": m.merchant_id,
                        "merchant_name": m.merchant_name,
                        "max_amount": m.max_amount,
                        "period": m.period,
                        "status": m.status,
                        "expires_at": as_utc(m.expires_at).isoformat(),
                    }
                    for m in mandates
                ],
            }
        )
    return {"cards": result, "total": total, "limit": limit, "offset": offset}


@router.post("/cards/{token}/freeze")
def freeze_card(token: str, request: Request, db: Session = Depends(get_db), x_api_key: str | None = Header(default=None)):
    caller(request, x_api_key, db)
    card = db.scalar(select(CardToken).where(CardToken.token == token))
    if card is None:
        raise HTTPException(status_code=404, detail="card token not found")
    if card.status != "frozen":
        card.status = "frozen"
        card.frozen_at = utcnow()
        db.commit()
    return {"token": card.token, "status": card.status}


@router.post("/mandates", status_code=201)
def create_mandate(payload: MandateIn, request: Request, db: Session = Depends(get_db), x_api_key: str | None = Header(default=None)):
    caller(request, x_api_key, db)
    card = db.scalar(select(CardToken).where(CardToken.token == payload.card_token))
    if card is None:
        raise HTTPException(status_code=404, detail="card token not found")
    if payload.period not in guard.PERIOD_DAYS:
        raise HTTPException(status_code=422, detail="period must be daily, weekly, monthly or yearly")
    if card.status != "active":
        raise HTTPException(status_code=409, detail="card is not active")
    wording = (payload.terms_text or default_wording(
        payload.merchant_name, payload.merchant_id, payload.max_amount, payload.period, payload.max_count_per_period
    ))
    mandate = Mandate(
        terms_text=wording,
        terms_hash=fingerprint(wording),
        agreed_at=utcnow(),
        agreed_channel="api",
        card_token=payload.card_token,
        merchant_id=payload.merchant_id,
        merchant_name=payload.merchant_name,
        max_amount=payload.max_amount,
        period=payload.period,
        max_count_per_period=payload.max_count_per_period,
        expires_at=as_utc(payload.expires_at),
        notice_sent_at=as_utc(payload.notice_sent_at),
        status="active",
    )
    db.add(mandate)
    db.commit()
    db.refresh(mandate)
    return mandate_payload(mandate)


def mandate_payload(mandate: Mandate) -> dict:
    return {
        "id": mandate.id,
        "card_token": mandate.card_token,
        "merchant_id": mandate.merchant_id,
        "merchant_name": mandate.merchant_name,
        "max_amount": mandate.max_amount,
        "period": mandate.period,
        "max_count_per_period": mandate.max_count_per_period,
        "expires_at": as_utc(mandate.expires_at).isoformat(),
        "status": mandate.status,
        "notice_sent_at": as_utc(mandate.notice_sent_at).isoformat() if mandate.notice_sent_at else None,
        "cancelled_at": as_utc(mandate.cancelled_at).isoformat() if mandate.cancelled_at else None,
    }


@router.get("/mandates")
def list_mandates(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    caller(request, x_api_key, db)
    total = db.scalar(select(func.count()).select_from(Mandate)) or 0
    mandates = db.scalars(
        select(Mandate).order_by(Mandate.id.desc()).offset(offset).limit(limit)
    ).all()
    return {
        "mandates": [mandate_payload(m) for m in mandates],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/mandates/{mandate_id}/cancel")
def cancel_mandate(mandate_id: int, request: Request, db: Session = Depends(get_db), x_api_key: str | None = Header(default=None)):
    caller(request, x_api_key, db)
    mandate = db.get(Mandate, mandate_id)
    if mandate is None:
        raise HTTPException(status_code=404, detail="mandate not found")
    if mandate.status != "cancelled":
        mandate.status = "cancelled"
        mandate.cancelled_at = utcnow()
        db.commit()
    return mandate_payload(mandate)


@router.post("/merchants/{merchant_id}/block")
def block_merchant(
    merchant_id: str,
    payload: BlockIn,
    request: Request,
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    caller(request, x_api_key, db)
    row = db.scalar(select(MerchantBlock).where(MerchantBlock.merchant_id == merchant_id))
    if row is None:
        row = MerchantBlock(merchant_id=merchant_id, reason=payload.reason)
        db.add(row)
        db.commit()
    return {"merchant_id": merchant_id, "blocked": True}


@router.post("/cards/{token}/merchants/{merchant_id}/block")
def block_merchant_on_card(
    token: str,
    merchant_id: str,
    payload: BlockIn,
    request: Request,
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    """Block one merchant on one card. The card keeps working everywhere else."""
    caller(request, x_api_key, db)
    card = db.scalar(select(CardToken).where(CardToken.token == token))
    if card is None:
        raise HTTPException(status_code=404, detail="card token not found")
    row = db.scalar(
        select(CardMerchantBlock).where(
            CardMerchantBlock.card_token == token, CardMerchantBlock.merchant_id == merchant_id
        )
    )
    if row is None:
        row = CardMerchantBlock(
            card_token=token, merchant_id=merchant_id, reason=payload.reason, bank_id=card.bank_id
        )
        db.add(row)
        db.commit()
    return {"card_token": token, "merchant_id": merchant_id, "blocked": True}


def notice_payload(notice: DebitNotice) -> dict:
    return {
        "id": notice.id,
        "card_token": notice.card_token,
        "merchant_id": notice.merchant_id,
        "merchant_name": notice.merchant_name,
        "amount": notice.amount,
        "currency": notice.currency,
        "due_at": as_utc(notice.due_at).isoformat(),
        "sent_at": as_utc(notice.sent_at).isoformat(),
        "status": notice.status,
        "cancelled_at": as_utc(notice.cancelled_at).isoformat() if notice.cancelled_at else None,
    }


@router.post("/notices", status_code=201)
def create_notice(
    payload: NoticeIn,
    request: Request,
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    """Send the card holder a notice before a saved card debit."""
    caller(request, x_api_key, db)
    card = db.scalar(select(CardToken).where(CardToken.token == payload.card_token))
    if card is None:
        raise HTTPException(status_code=404, detail="card token not found")
    if card.status != "active":
        raise HTTPException(status_code=409, detail="card is not active")
    now = utcnow()
    due = as_utc(payload.due_at)
    if due < now + timedelta(hours=24):
        raise HTTPException(status_code=422, detail="a notice must be sent at least 24 hours before the debit")
    notice = DebitNotice(
        bank_id=card.bank_id,
        card_token=card.token,
        merchant_id=payload.merchant_id,
        merchant_name=payload.merchant_name,
        amount=payload.amount,
        currency=(payload.currency or "NGN")[:3],
        due_at=due,
        sent_at=now,
        status="sent",
    )
    db.add(notice)
    db.commit()
    db.refresh(notice)
    return notice_payload(notice)


@router.get("/notices")
def list_notices(
    request: Request,
    card_token: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    caller(request, x_api_key, db)
    scope = select(DebitNotice)
    count = select(func.count()).select_from(DebitNotice)
    if card_token:
        scope = scope.where(DebitNotice.card_token == card_token)
        count = count.where(DebitNotice.card_token == card_token)
    total = db.scalar(count) or 0
    rows = db.scalars(scope.order_by(DebitNotice.id.desc()).offset(offset).limit(limit)).all()
    return {"notices": [notice_payload(row) for row in rows], "total": total, "limit": limit, "offset": offset}


@router.post("/notices/{notice_id}/cancel")
def cancel_notice(
    notice_id: int,
    request: Request,
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    """One tap cancel. The guard will refuse the charge that this notice describes."""
    caller(request, x_api_key, db)
    notice = db.get(DebitNotice, notice_id)
    if notice is None:
        raise HTTPException(status_code=404, detail="notice not found")
    if notice.status != "cancelled":
        notice.status = "cancelled"
        notice.cancelled_at = utcnow()
        db.commit()
    return notice_payload(notice)


@router.post("/iso8583")
def iso8583_authorise(payload: IsoIn, request: Request, db: Session = Depends(get_db)):
    """Accept an ISO 8583 authorisation request and answer with a 0110 message."""
    source = caller(request, request.headers.get("x-api-key"), db)
    try:
        raw = bytes.fromhex((payload.message_hex or "").replace(" ", "").strip())
        charge = iso8583.charge_from_iso(raw)
    except (ValueError, iso8583.IsoError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    decision = guard.authorise(
        db, charge, source="iso8583" if source == "api_key" else "screen", bank_id=guard.host_bank_id(db)
    )
    reply = iso8583.build_response(raw, decision)
    return {
        "decision_id": decision.decision_id,
        "decision": decision.decision,
        "reason_codes": decision.reason_codes,
        "matched_mandate_id": decision.matched_mandate_id,
        "latency_ms": decision.latency_ms,
        "response_code": iso8583.response_code(decision),
        "response_hex": reply.hex().upper(),
    }


@router.get("/decisions")
def list_decisions(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    caller(request, x_api_key, db)
    total = db.scalar(select(func.count()).select_from(DecisionLog)) or 0
    rows = db.scalars(
        select(DecisionLog).order_by(DecisionLog.id.desc()).offset(offset).limit(limit)
    ).all()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "decisions": [
            {
                "id": row.id,
                "decision": row.decision,
                "reason_codes": row.reason_codes or [],
                "amount": row.amount,
                "merchant_id": row.merchant_id,
                "mit_indicator": row.mit_indicator,
                "latency_ms": float(row.latency_ms),
                "source": row.source,
                "created_at": as_utc(row.created_at).isoformat(),
            }
            for row in rows
        ]
    }


@router.get("/disputes")
def list_disputes(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    caller(request, x_api_key, db)
    cases = db.scalars(select(Case).order_by(Case.case_id).offset(offset).limit(limit)).all()
    payload = []
    for case in cases:
        clock = assess(case)
        payload.append(
            {
                "case_id": case.case_id,
                "bank": case.bank,
                "amount_ngn": float(case.amount_ngn) if case.amount_ngn is not None else None,
                "reported": clock.reported.isoformat() if clock.reported else None,
                "refund_due": clock.refund_due.isoformat() if clock.refund_due else None,
                "first_review_due": clock.first_review_due.isoformat() if clock.first_review_due else None,
                "escalation_opens": clock.escalation_opens.isoformat() if clock.escalation_opens else None,
                "status": clock.overall,
            }
        )
    return {"disputes": payload}


@router.get("/disputes/{case_id}")
def get_dispute(
    case_id: str,
    request: Request,
    db: Session = Depends(get_db),
    x_api_key: str | None = Header(default=None),
):
    caller(request, x_api_key, db)
    case = db.scalar(select(Case).where(Case.case_id == case_id))
    if case is None:
        raise HTTPException(status_code=404, detail="dispute not found")
    clock = assess(case)
    return {
        "case_id": case.case_id,
        "bank": case.bank,
        "amount_ngn": float(case.amount_ngn) if case.amount_ngn is not None else None,
        "reported": clock.reported.isoformat() if clock.reported else None,
        "refund_due": clock.refund_due.isoformat() if clock.refund_due else None,
        "first_review_due": clock.first_review_due.isoformat() if clock.first_review_due else None,
        "escalation_opens": clock.escalation_opens.isoformat() if clock.escalation_opens else None,
        "status": clock.overall,
        "route": clock.route,
        "route_label": clock.route_label,
        "breaches": clock.breaches,
    }


@router.get("/disputes/{case_id}/letter", response_class=PlainTextResponse)
def dispute_letter(case_id: str, request: Request, db: Session = Depends(get_db), x_api_key: str | None = Header(default=None)):
    caller(request, x_api_key, db)
    case = db.scalar(select(Case).where(Case.case_id == case_id))
    if case is None:
        raise HTTPException(status_code=404, detail="dispute not found")
    return PlainTextResponse(
        build_letter(case),
        headers={"Content-Disposition": f'attachment; filename="{case.case_id}.txt"'},
    )


@router.post("/keys", status_code=201)
def issue_key(payload: KeyIn, db: Session = Depends(get_db)):
    """No sign up and no email. The key is shown once and stored hashed."""
    plain = create_api_key(db, payload.label)
    return {"key": plain, "label": payload.label, "note": "shown once, stored hashed"}
