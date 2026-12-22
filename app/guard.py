"""Authorisation guard.

The guard sits in front of the issuer's card switch. Before a charge is
approved it checks the card, the merchant block list, velocity counters
and the mandate registry. The output is a decision and named reason codes.
There is no score and no model.

If the counter store is unavailable the guard fails closed for merchant
initiated charges and lets cardholder initiated charges through. That is a
deliberate choice, explained in README.md.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Bank, CardMerchantBlock, CardToken, DebitNotice, DecisionLog, Mandate, MerchantBlock
from .timeutil import as_utc, utcnow
from .velocity import get_store

NO_MANDATE = "NO_MANDATE"
MANDATE_CANCELLED = "MANDATE_CANCELLED"
MANDATE_EXPIRED = "MANDATE_EXPIRED"
AMOUNT_OVER_CAP = "AMOUNT_OVER_CAP"
AMOUNT_OVER_LIMIT = "AMOUNT_OVER_LIMIT"
FREQUENCY_EXCEEDED = "FREQUENCY_EXCEEDED"
MERCHANT_BLOCKED = "MERCHANT_BLOCKED"
CARD_FROZEN = "CARD_FROZEN"
CARD_NOT_FOUND = "CARD_NOT_FOUND"
NOTICE_NOT_SENT = "NOTICE_NOT_SENT"
NOTICE_TOO_LATE = "NOTICE_TOO_LATE"
NO_CONSENT_RECORD = "NO_CONSENT_RECORD"
AUTH_FAILED = "AUTH_FAILED"
AUTH_NOT_ATTEMPTED = "AUTH_NOT_ATTEMPTED"
SUSPECTED_CARD_TESTING = "SUSPECTED_CARD_TESTING"
VELOCITY_EXCEEDED = "VELOCITY_EXCEEDED"
SECOND_FACTOR_MISSING = "SECOND_FACTOR_MISSING"
NEW_MERCHANT_LIMIT = "NEW_MERCHANT_LIMIT"
NOTICE_CANCELLED = "NOTICE_CANCELLED"
NOTICE_AMOUNT_MISMATCH = "NOTICE_AMOUNT_MISMATCH"

REASON_CODES = [
    NO_MANDATE,
    MANDATE_CANCELLED,
    MANDATE_EXPIRED,
    AMOUNT_OVER_CAP,
    AMOUNT_OVER_LIMIT,
    FREQUENCY_EXCEEDED,
    MERCHANT_BLOCKED,
    CARD_FROZEN,
    CARD_NOT_FOUND,
    NOTICE_NOT_SENT,
    NOTICE_TOO_LATE,
    NO_CONSENT_RECORD,
    AUTH_FAILED,
    AUTH_NOT_ATTEMPTED,
    SUSPECTED_CARD_TESTING,
    VELOCITY_EXCEEDED,
    SECOND_FACTOR_MISSING,
    NEW_MERCHANT_LIMIT,
    NOTICE_CANCELLED,
    NOTICE_AMOUNT_MISMATCH,
]

PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30, "yearly": 365}
# Web and other card-not-present messages. These need a fresh second factor.
CNP_ENTRY_MODES = {"ecom", "web", "cnp", "online", "card_not_present"}
SECOND_FACTOR_OK = {"Y", "5", "2"}
# First online payment to a merchant this card has never paid. Above this, ask again.
NEW_MERCHANT_WEB_CAP_KOBO = 5_000_000  # 50,000 naira
CARD_WINDOW_SECONDS = 600
CARD_VELOCITY_LIMIT = 5
# The sandbox is a place to press buttons many times in a row, so its demo cards
# do not trip the cardholder limit. A real token never starts with tok_sandbox_.
SANDBOX_VELOCITY_LIMIT = 1000
MERCHANT_CARD_WINDOW_SECONDS = 600
MERCHANT_CARD_LIMIT = 6
LOW_VALUE_LIMIT = 10_000  # 100 naira, the amount band card testing uses
# The largest single card transaction this demonstration accepts: 1,000,000 naira.
MAX_AMOUNT_KOBO = 100_000_000


@dataclass
class Charge:
    mti: str
    stan: str
    pan_token: str
    merchant_id: str
    amount: int  # kobo
    currency: str
    entry_mode: str
    mit_indicator: str
    network_transaction_id: str | None = None
    # What the issuer's 3-D Secure step said, when the message carries it.
    three_ds: str | None = None


@dataclass
class Decision:
    decision: str
    reason_codes: list[str]
    matched_mandate_id: int | None
    latency_ms: float
    decision_id: int | None = None
    note: str | None = None
    extra: dict = field(default_factory=dict)


CARDHOLDER_VALUES = {"", "cit", "consumer", "cardholder", "c"}


def is_merchant_initiated(value: str | None) -> bool:
    """Anything that is not marked as cardholder initiated is treated as
    merchant initiated. 3DS fallback, recurring and unscheduled charges all
    arrive with a non empty indicator that is not CIT."""
    return (value or "").strip().lower() not in CARDHOLDER_VALUES


def _mandate_failure(db: Session, mandate: Mandate, charge: Charge, now: datetime) -> str | None:
    expires = as_utc(mandate.expires_at)
    if expires is not None and now > expires:
        return MANDATE_EXPIRED
    if mandate.status == "cancelled":
        return MANDATE_CANCELLED
    # A named notice, when one exists, is stronger than the timestamp on the mandate.
    # It fixes the exact amount and the card holder can cancel it in one tap.
    notice = db.scalar(
        select(DebitNotice)
        .where(DebitNotice.card_token == charge.pan_token, DebitNotice.merchant_id == charge.merchant_id)
        .order_by(DebitNotice.id.desc())
        .limit(1)
    )
    if notice is not None:
        if notice.status == "cancelled":
            return NOTICE_CANCELLED
        if notice.amount != charge.amount:
            return NOTICE_AMOUNT_MISMATCH
        if (now - as_utc(notice.sent_at)) < timedelta(hours=24):
            return NOTICE_TOO_LATE
    elif mandate.notice_sent_at is None:
        return NOTICE_NOT_SENT
    if mandate.terms_hash is None:
        # No record of the words the cardholder agreed to.
        return NO_CONSENT_RECORD
    # A repeat charge without a named notice needs a notice timestamp at least 24 hours old.
    if notice is None:
        prior = db.scalar(
            select(func.count(DecisionLog.id)).where(
                DecisionLog.matched_mandate_id == mandate.id,
                DecisionLog.decision == "APPROVE",
            )
        ) or 0
        if prior:
            noticed = as_utc(mandate.notice_sent_at)
            if (now - noticed) < timedelta(hours=24):
                return NOTICE_TOO_LATE
    if charge.amount > mandate.max_amount:
        return AMOUNT_OVER_CAP
    window = PERIOD_DAYS.get(mandate.period, 30)
    since = now - timedelta(days=window)
    used = db.scalar(
        select(func.count(DecisionLog.id)).where(
            DecisionLog.matched_mandate_id == mandate.id,
            DecisionLog.decision == "APPROVE",
            DecisionLog.created_at >= since,
        )
    )
    if (used or 0) >= mandate.max_count_per_period:
        return FREQUENCY_EXCEEDED
    return None


def host_bank_id(db: Session) -> int | None:
    """The one bank this host serves. None when the database holds none or several."""
    ids = db.scalars(select(Bank.id).order_by(Bank.id)).all()
    return ids[0] if len(ids) == 1 else None


def authorise(db: Session, charge: Charge, source: str = "api", bank_id: int | None = None) -> Decision:
    started = time.perf_counter()
    now = utcnow()
    reasons: list[str] = []
    note: str | None = None
    matched: Mandate | None = None
    decision = "APPROVE"
    # A card the host does not know still belongs to the bank that sent the message.
    home_bank = bank_id

    def finish() -> Decision:
        nonlocal decision, note
        elapsed = round((time.perf_counter() - started) * 1000, 3)
        if reasons:
            decision = "DECLINE"
            if get_settings().shadow_mode:
                # a pilot week: record what would have been refused, block nothing
                decision = "SHADOW"
                note = "shadow mode: this charge was recorded, not blocked"
        record = DecisionLog(
            bank_id=bank_id if bank_id is not None else home_bank,
            mti=charge.mti[:4] or "0100",
            stan=charge.stan[:6] or "000000",
            pan_token=charge.pan_token[:64],
            merchant_id=charge.merchant_id[:64],
            amount=max(charge.amount, 0),
            currency=(charge.currency or "NGN")[:3],
            entry_mode=(charge.entry_mode or "ecom")[:32],
            mit_indicator="MIT" if is_merchant_initiated(charge.mit_indicator) else "CIT",
            network_transaction_id=charge.network_transaction_id,
            decision=decision,
            reason_codes=reasons,
            matched_mandate_id=matched.id if matched else None,
            latency_ms=elapsed,
            source=source,
            created_at=now,
        )
        from .audit import digest, last_hash

        record.prev_hash = last_hash(db, bank_id)
        record.entry_hash = digest(
            record.prev_hash,
            [
                record.mti,
                record.stan,
                record.pan_token,
                record.merchant_id,
                record.amount,
                record.decision,
                ",".join(record.reason_codes or []),
            ],
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return Decision(
            decision="APPROVE" if decision == "SHADOW" else decision,
            reason_codes=reasons,
            matched_mandate_id=matched.id if matched else None,
            latency_ms=elapsed,
            decision_id=record.id,
            note=note,
        )

    # The issuer's own check comes first: a failed step up is a decline here too.
    step_up = (charge.three_ds or "").strip().upper()
    if step_up == "N":
        reasons.append(AUTH_FAILED)
        return finish()
    if step_up == "U":
        reasons.append(AUTH_NOT_ATTEMPTED)
        return finish()

    if charge.amount > MAX_AMOUNT_KOBO:
        reasons.append(AMOUNT_OVER_LIMIT)
        return finish()

    card = db.scalar(select(CardToken).where(CardToken.token == charge.pan_token))
    if card is not None:
        bank_id = card.bank_id
    if card is None:
        reasons.append(CARD_NOT_FOUND)
        return finish()
    if card.status != "active":
        reasons.append(CARD_FROZEN)
        return finish()

    blocked = db.scalar(select(MerchantBlock).where(MerchantBlock.merchant_id == charge.merchant_id))
    if blocked is not None:
        reasons.append(MERCHANT_BLOCKED)
        return finish()
    card_blocked = db.scalar(
        select(CardMerchantBlock).where(
            CardMerchantBlock.card_token == charge.pan_token,
            CardMerchantBlock.merchant_id == charge.merchant_id,
        )
    )
    if card_blocked is not None:
        reasons.append(MERCHANT_BLOCKED)
        return finish()

    mit = is_merchant_initiated(charge.mit_indicator)
    entry = (charge.entry_mode or "").strip().lower()
    if not mit and entry in CNP_ENTRY_MODES:
        step = (charge.three_ds or "").strip().upper()
        if step not in SECOND_FACTOR_OK:
            reasons.append(SECOND_FACTOR_MISSING)
            return finish()
        # A stolen card with a passed check can still be pushed through a new merchant.
        prior_cardholder = db.scalar(
            select(func.count(DecisionLog.id)).where(
                DecisionLog.pan_token == charge.pan_token,
                DecisionLog.merchant_id == charge.merchant_id,
                DecisionLog.decision == "APPROVE",
                DecisionLog.mit_indicator == "CIT",
            )
        ) or 0
        if prior_cardholder == 0 and charge.amount > NEW_MERCHANT_WEB_CAP_KOBO:
            reasons.append(NEW_MERCHANT_LIMIT)
            return finish()

    store = get_store()
    counters_ok = store.available

    if counters_ok:
        seconds = now.timestamp()
        try:
            token_hits = store.hit(f"vel:card:{charge.pan_token}", CARD_WINDOW_SECONDS, seconds)
            merchant_cards = store.distinct(
                f"vel:merchant-cards:{charge.merchant_id}",
                charge.pan_token,
                MERCHANT_CARD_WINDOW_SECONDS,
                seconds,
            )
        except RuntimeError:
            counters_ok = False
            token_hits = 0
            merchant_cards = 0
        else:
            # Card velocity guards cardholder initiated charges, where the
            # cardholder is present and five attempts in ten minutes is
            # already unusual. Merchant initiated charges are bounded by the
            # mandate frequency and cap instead.
            limit = SANDBOX_VELOCITY_LIMIT if str(charge.pan_token).startswith("tok_sandbox_") else CARD_VELOCITY_LIMIT
            if not mit and token_hits > limit:
                reasons.append(VELOCITY_EXCEEDED)
            if merchant_cards >= MERCHANT_CARD_LIMIT and charge.amount <= LOW_VALUE_LIMIT:
                reasons.append(SUSPECTED_CARD_TESTING)
    else:
        note = "counter store unavailable"

    if not counters_ok:
        # Fail closed for merchant initiated charges, let cardholder charges through.
        if mit:
            if VELOCITY_EXCEEDED not in reasons:
                reasons.append(VELOCITY_EXCEEDED)
            note = "counter store unavailable, merchant initiated charge declined"
            return finish()
        note = "counter store unavailable, cardholder initiated charge allowed"
        return finish()

    if not mit:
        return finish()

    mandates = db.scalars(
        select(Mandate)
        .where(Mandate.card_token == charge.pan_token, Mandate.merchant_id == charge.merchant_id)
        .order_by(Mandate.id.desc())
    ).all()
    if not mandates:
        reasons.append(NO_MANDATE)
        return finish()

    failures: list[str] = []
    for mandate in mandates:
        failure = _mandate_failure(db, mandate, charge, now)
        if failure is None:
            matched = mandate
            break
        failures.append(failure)

    if matched is None:
        # A cancelled mandate is a clearer answer than "no mandate" when both apply.
        if MANDATE_CANCELLED in failures:
            reasons.append(MANDATE_CANCELLED)
        for code in failures:
            if code not in reasons:
                reasons.append(code)
    return finish()


def record_signature(decision: Decision) -> str:
    return f"{decision.decision} {' '.join(decision.reason_codes)}".strip()
