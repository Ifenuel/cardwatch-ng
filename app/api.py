"""Customer API. Session cookie in, JSON out."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .clock import assess, check_disputes
from .config import get_settings
from .db import get_db
from .models import Alert, Card, CardAuthorisation, Customer, Dispute, MerchantBlock
from .security import COOKIE_NAME, authenticate, customer_from_cookie, end_session, start_session
from .timeutil import as_utc, utcnow

router = APIRouter(prefix="/api/v1", tags=["cardwatch"])

CHANNELS = {"web", "pos", "atm", "mobile"}


class LoginIn(BaseModel):
    email: str
    password: str


class DisputeIn(BaseModel):
    descriptor: str
    bank_name: str
    channel: str = "web"
    amount_kobo: int
    charged_at: datetime
    reported_at: datetime | None = None
    card_token: str | None = None
    merchant_id: str | None = None
    notes: str | None = None


class BlockIn(BaseModel):
    reason: str | None = None


def current_customer(request: Request, db: Session = Depends(get_db)) -> Customer:
    customer = customer_from_cookie(db, request.cookies.get(COOKIE_NAME))
    if customer is None:
        raise HTTPException(status_code=401, detail="login required")
    return customer


def clock_payload(dispute: Dispute) -> dict:
    clock = assess(dispute)
    return {
        "ack_due": clock.ack_due.isoformat(),
        "resolution_due": clock.resolution_due.isoformat(),
        "escalation_due": clock.escalation_due.isoformat(),
        "acknowledgement": clock.ack_status,
        "resolution": clock.resolution_status,
        "overall": clock.overall,
        "breaches": clock.breaches,
        "escalation_eligible": clock.escalation_eligible,
        "hours_to_resolution": round(clock.hours_to_resolution, 2),
        "days_since_report": round(clock.days_since_report, 2),
    }


def dispute_payload(dispute: Dispute) -> dict:
    return {
        "reference": dispute.reference,
        "bank_name": dispute.bank_name,
        "descriptor": dispute.descriptor,
        "channel": dispute.channel,
        "amount_kobo": dispute.amount_kobo,
        "currency": dispute.currency,
        "card_token": dispute.card_token,
        "card_last4": dispute.card.last4 if dispute.card else None,
        "merchant_id": dispute.merchant_id,
        "charged_at": as_utc(dispute.charged_at).isoformat(),
        "reported_at": as_utc(dispute.reported_at).isoformat(),
        "acknowledged_at": as_utc(dispute.acknowledged_at).isoformat() if dispute.acknowledged_at else None,
        "resolved_at": as_utc(dispute.resolved_at).isoformat() if dispute.resolved_at else None,
        "refunded_at": as_utc(dispute.refunded_at).isoformat() if dispute.refunded_at else None,
        "tracking_number": dispute.tracking_number,
        "status": dispute.status,
        "notes": dispute.notes,
        "clock": clock_payload(dispute),
    }


def _customer_card(db: Session, customer: Customer, token: str) -> Card:
    card = db.scalar(select(Card).where(Card.token == token, Card.customer_id == customer.id))
    if card is None:
        raise HTTPException(status_code=404, detail="card token not found")
    return card


def _next_reference(db: Session) -> str:
    year = utcnow().year
    count = db.scalar(select(func.count()).select_from(Dispute)) or 0
    while True:
        count += 1
        reference = f"CW-{year}-{count:04d}"
        if db.scalar(select(Dispute.id).where(Dispute.reference == reference)) is None:
            return reference


@router.post("/auth/login")
def login(payload: LoginIn, response: Response, db: Session = Depends(get_db)):
    customer = authenticate(db, payload.email, payload.password)
    if customer is None:
        raise HTTPException(status_code=401, detail="wrong email or password")
    cookie = start_session(db, customer)
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        cookie,
        max_age=settings.session_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
        path="/",
    )
    return {"customer": {"id": customer.id, "name": customer.name, "email": customer.email}}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    end_session(db, request.cookies.get(COOKIE_NAME))
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(customer: Customer = Depends(current_customer)):
    return {"id": customer.id, "name": customer.name, "email": customer.email}


@router.get("/cards")
def list_cards(customer: Customer = Depends(current_customer), db: Session = Depends(get_db)):
    cards = db.scalars(select(Card).where(Card.customer_id == customer.id).order_by(Card.id)).all()
    blocked = {
        row.merchant_id
        for row in db.scalars(select(MerchantBlock).where(MerchantBlock.customer_id == customer.id))
    }
    result = []
    for card in cards:
        rows = db.execute(
            select(
                CardAuthorisation.merchant_id,
                func.max(CardAuthorisation.descriptor),
                func.count(CardAuthorisation.id),
                func.max(CardAuthorisation.authorised_at),
            )
            .where(CardAuthorisation.card_token == card.token)
            .group_by(CardAuthorisation.merchant_id)
            .order_by(func.count(CardAuthorisation.id).desc())
        ).all()
        merchants = [
            {
                "merchant_id": merchant_id,
                "descriptor": descriptor,
                "authorisations": count,
                "last_seen": as_utc(last_seen).isoformat() if last_seen else None,
                "blocked": merchant_id in blocked,
            }
            for merchant_id, descriptor, count, last_seen in rows
        ]
        result.append(
            {
                "token": card.token,
                "last4": card.last4,
                "bin6": card.bin6,
                "scheme": card.scheme,
                "status": card.status,
                "frozen_at": as_utc(card.frozen_at).isoformat() if card.frozen_at else None,
                "revoked_at": as_utc(card.revoked_at).isoformat() if card.revoked_at else None,
                "merchants": merchants,
            }
        )
    return {"cards": result}


@router.post("/cards/{token}/revoke")
def revoke_card(token: str, customer: Customer = Depends(current_customer), db: Session = Depends(get_db)):
    card = _customer_card(db, customer, token)
    if card.status != "revoked":
        card.status = "revoked"
        card.revoked_at = utcnow()
        db.commit()
    return {"token": card.token, "status": card.status, "revoked_at": as_utc(card.revoked_at).isoformat()}


@router.post("/cards/{token}/freeze")
def freeze_card(token: str, customer: Customer = Depends(current_customer), db: Session = Depends(get_db)):
    card = _customer_card(db, customer, token)
    if card.status == "revoked":
        raise HTTPException(status_code=409, detail="a revoked card cannot be frozen")
    card.status = "frozen"
    card.frozen_at = utcnow()
    db.commit()
    return {"token": card.token, "status": card.status, "frozen_at": as_utc(card.frozen_at).isoformat()}


@router.post("/merchants/{merchant_id}/block")
def block_merchant(
    merchant_id: str,
    payload: BlockIn,
    customer: Customer = Depends(current_customer),
    db: Session = Depends(get_db),
):
    row = db.scalar(
        select(MerchantBlock).where(
            MerchantBlock.customer_id == customer.id, MerchantBlock.merchant_id == merchant_id
        )
    )
    if row is None:
        row = MerchantBlock(customer_id=customer.id, merchant_id=merchant_id, reason=payload.reason)
        db.add(row)
        db.commit()
    return {"merchant_id": merchant_id, "blocked": True, "reason": row.reason}


@router.get("/alerts")
def list_alerts(
    limit: int = 50,
    kind: str | None = None,
    customer: Customer = Depends(current_customer),
    db: Session = Depends(get_db),
):
    tokens = select(Card.token).where(Card.customer_id == customer.id)
    auth_ids = select(CardAuthorisation.id).where(CardAuthorisation.card_token.in_(tokens))
    dispute_ids = select(Dispute.id).where(Dispute.customer_id == customer.id)
    stmt = select(Alert).where(or_(Alert.auth_id.in_(auth_ids), Alert.dispute_id.in_(dispute_ids)))
    if kind:
        stmt = stmt.where(Alert.kind == kind)
    stmt = stmt.order_by(Alert.created_at.desc()).limit(min(max(limit, 1), 200))
    rows = db.scalars(stmt).all()
    return {
        "alerts": [
            {
                "id": alert.id,
                "kind": alert.kind,
                "message": alert.message,
                "reason_codes": alert.reason_codes or [],
                "risk_score": alert.risk_score,
                "status": alert.status,
                "created_at": as_utc(alert.created_at).isoformat(),
                "dispute_id": alert.dispute_id,
                "auth_id": alert.auth_id,
            }
            for alert in rows
        ]
    }


@router.get("/disputes")
def list_disputes(customer: Customer = Depends(current_customer), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Dispute).where(Dispute.customer_id == customer.id).order_by(Dispute.reported_at.desc())
    ).all()
    return {"disputes": [dispute_payload(row) for row in rows]}


@router.post("/disputes", status_code=201)
def open_dispute(payload: DisputeIn, customer: Customer = Depends(current_customer), db: Session = Depends(get_db)):
    if payload.channel not in CHANNELS:
        raise HTTPException(status_code=422, detail=f"channel must be one of {sorted(CHANNELS)}")
    if payload.amount_kobo <= 0:
        raise HTTPException(status_code=422, detail="amount_kobo must be positive")
    charged = as_utc(payload.charged_at)
    reported = as_utc(payload.reported_at) or utcnow()
    if reported < charged:
        raise HTTPException(status_code=422, detail="reported_at cannot be before charged_at")

    card = None
    if payload.card_token:
        card = _customer_card(db, customer, payload.card_token)

    dispute = Dispute(
        reference=_next_reference(db),
        customer_id=customer.id,
        card_id=card.id if card else None,
        card_token=card.token if card else None,
        merchant_id=payload.merchant_id,
        descriptor=payload.descriptor.strip()[:120],
        bank_name=payload.bank_name.strip()[:80],
        channel=payload.channel,
        amount_kobo=payload.amount_kobo,
        currency="NGN",
        charged_at=charged,
        reported_at=reported,
        status="open",
        notes=payload.notes,
    )
    db.add(dispute)
    db.commit()
    db.refresh(dispute)
    check_disputes(db)
    return dispute_payload(dispute)


@router.get("/disputes/{reference}")
def read_dispute(reference: str, customer: Customer = Depends(current_customer), db: Session = Depends(get_db)):
    dispute = db.scalar(
        select(Dispute).where(Dispute.reference == reference, Dispute.customer_id == customer.id)
    )
    if dispute is None:
        raise HTTPException(status_code=404, detail="dispute not found")
    return dispute_payload(dispute)
