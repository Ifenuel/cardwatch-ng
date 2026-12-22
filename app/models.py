"""Tables for mandates, decisions, disputes and the published figures."""
from __future__ import annotations

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)

from .db import Base
from .timeutil import utcnow


class CardToken(Base):
    __tablename__ = "card_token"

    id = Column(Integer, primary_key=True)
    bank_id = Column(Integer, ForeignKey("bank.id"), nullable=True, index=True)
    token = Column(String(64), nullable=False, unique=True, index=True)
    last4 = Column(String(4), nullable=False)
    # A case reference or "sandbox". There is no customer record to invent.
    customer_id = Column(String(64), nullable=True)
    status = Column(String(16), nullable=False, default="active")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    frozen_at = Column(DateTime(timezone=True), nullable=True)
    # A code the officer hands to the card holder for the self-service page.
    # Only the hash is kept, so the table never gives the code up.
    holder_code_hash = Column(String(128), nullable=True)
    holder_code_set_at = Column(DateTime(timezone=True), nullable=True)


class Mandate(Base):
    __tablename__ = "mandate"

    id = Column(Integer, primary_key=True)
    bank_id = Column(Integer, ForeignKey("bank.id"), nullable=True, index=True)
    card_token = Column(String(64), nullable=False, index=True)
    merchant_id = Column(String(64), nullable=False, index=True)
    merchant_name = Column(String(120), nullable=False)
    max_amount = Column(BigInteger, nullable=False)  # kobo
    period = Column(String(16), nullable=False, default="monthly")
    max_count_per_period = Column(Integer, nullable=False, default=1)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    status = Column(String(16), nullable=False, default="active")
    notice_sent_at = Column(DateTime(timezone=True), nullable=True)
    # The exact words the cardholder agreed to, kept word for word.
    terms_text = Column(Text, nullable=True)
    terms_hash = Column(String(64), nullable=True, index=True)
    agreed_at = Column(DateTime(timezone=True), nullable=True)
    agreed_channel = Column(String(32), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)


class DecisionLog(Base):
    __tablename__ = "decision_log"

    id = Column(Integer, primary_key=True)
    bank_id = Column(Integer, ForeignKey("bank.id"), nullable=True, index=True)
    mti = Column(String(4), nullable=False)
    stan = Column(String(6), nullable=False)
    pan_token = Column(String(64), nullable=False, index=True)
    merchant_id = Column(String(64), nullable=False, index=True)
    amount = Column(BigInteger, nullable=False)  # kobo
    currency = Column(String(3), nullable=False, default="NGN")
    entry_mode = Column(String(32), nullable=False)
    mit_indicator = Column(String(8), nullable=False)
    network_transaction_id = Column(String(64), nullable=True)
    decision = Column(String(8), nullable=False)
    reason_codes = Column(JSON, nullable=False, default=list)
    matched_mandate_id = Column(Integer, ForeignKey("mandate.id"), nullable=True)
    latency_ms = Column(Numeric(10, 3), nullable=False)
    source = Column(String(16), nullable=False, default="api")
    # A chain over every decision, so an edited row can be proven later.
    prev_hash = Column(String(64), nullable=True)
    entry_hash = Column(String(64), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class Bank(Base):
    """One bank or microfinance bank that runs its own install of this service."""

    __tablename__ = "bank"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, unique=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class BankUser(Base):
    """An officer of one bank. The first one is made by the setup command."""

    __tablename__ = "bank_user"

    id = Column(Integer, primary_key=True)
    bank_id = Column(Integer, ForeignKey("bank.id"), nullable=False, index=True)
    email = Column(String(160), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(16), nullable=False, default="admin")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    disabled = Column(Boolean, nullable=False, default=False)


class ApiKey(Base):
    __tablename__ = "api_key"

    id = Column(Integer, primary_key=True)
    bank_id = Column(Integer, ForeignKey("bank.id"), nullable=True, index=True)
    key_hash = Column(String(64), nullable=False, unique=True, index=True)
    prefix = Column(String(16), nullable=False, index=True)
    label = Column(String(80), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    revoked = Column(Boolean, nullable=False, default=False)
    last_used_at = Column(DateTime(timezone=True), nullable=True)


class ComplaintStat(Base):
    __tablename__ = "complaint_stat"
    __table_args__ = (UniqueConstraint("bank", "period", name="uq_complaint_stat"),)

    id = Column(Integer, primary_key=True)
    bank = Column(String(120), nullable=False)
    period = Column(String(16), nullable=False)
    complaints_received = Column(Integer, nullable=True)
    amount_claimed_ngn = Column(Numeric(20, 2), nullable=True)
    complaints_resolved = Column(Integer, nullable=True)
    amount_refunded_ngn = Column(Numeric(20, 2), nullable=True)
    escalated_to_cbn = Column(Integer, nullable=True)
    unresolved_ngn = Column(Numeric(20, 2), nullable=True)
    refund_pct_of_claimed = Column(Numeric(8, 2), nullable=True)
    source_url = Column(String(500), nullable=False)
    note = Column(String(300), nullable=True)


class Case(Base):
    """One documented dispute. Every field comes from data/cases.csv."""

    __tablename__ = "cases"

    id = Column(Integer, primary_key=True)
    case_id = Column(String(16), nullable=False, unique=True, index=True)
    person = Column(String(120), nullable=True)
    bank = Column(String(120), nullable=False)
    counterparty_or_narration = Column(String(300), nullable=True)
    amount_ngn = Column(Numeric(20, 2), nullable=True)
    charged_date = Column(Date, nullable=True)
    reported_date = Column(Date, nullable=True)
    bank_stated_timeline = Column(String(120), nullable=True)
    outcome = Column(Text, nullable=True)
    refunded_ngn = Column(Numeric(20, 2), nullable=True)
    days_to_refund = Column(Integer, nullable=True)
    dispute_class = Column(String(40), nullable=False)
    confidence = Column(String(16), nullable=False)
    publisher = Column(String(80), nullable=False)
    published = Column(Date, nullable=True)
    source_url = Column(String(500), nullable=False)
    acknowledged_date = Column(Date, nullable=True)  # never filled in: the sources do not state it


class MerchantBlock(Base):
    __tablename__ = "merchant_block"
    __table_args__ = (UniqueConstraint("merchant_id", name="uq_merchant_block"),)

    id = Column(Integer, primary_key=True)
    merchant_id = Column(String(64), nullable=False)
    reason = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class CardMerchantBlock(Base):
    """A merchant one card holder blocked on one card, without freezing the card."""

    __tablename__ = "card_merchant_block"
    __table_args__ = (UniqueConstraint("card_token", "merchant_id", name="uq_card_merchant_block"),)

    id = Column(Integer, primary_key=True)
    bank_id = Column(Integer, ForeignKey("bank.id"), nullable=True, index=True)
    card_token = Column(String(64), nullable=False, index=True)
    merchant_id = Column(String(64), nullable=False, index=True)
    reason = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class DebitNotice(Base):
    """A notice sent to the card holder before a saved card debit.

    The notice names the merchant, the exact amount and the day the charge is due.
    It is sent at least 24 hours before the debit. A cancelled notice blocks the charge.
    """

    __tablename__ = "debit_notice"

    id = Column(Integer, primary_key=True)
    bank_id = Column(Integer, ForeignKey("bank.id"), nullable=True, index=True)
    card_token = Column(String(64), nullable=False, index=True)
    merchant_id = Column(String(64), nullable=False, index=True)
    merchant_name = Column(String(120), nullable=False)
    amount = Column(BigInteger, nullable=False)  # kobo
    currency = Column(String(3), nullable=False, default="NGN")
    due_at = Column(DateTime(timezone=True), nullable=False)
    status = Column(String(16), nullable=False, default="sent")
    sent_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class LoginSession(Base):
    """Anonymous browser session. Issued on first screen visit, no sign up."""

    __tablename__ = "sessions"

    id = Column(Integer, primary_key=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    # Empty until an officer signs in. A visitor of the public demo keeps an empty one.
    user_id = Column(Integer, ForeignKey("bank_user.id"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)

class PageView(Base):
    """One request, reduced to what a dashboard needs and nothing that names a person."""

    __tablename__ = "page_view"

    id = Column(Integer, primary_key=True)
    at = Column(DateTime(timezone=True), default=utcnow, index=True)
    path = Column(String(200), nullable=False)
    method = Column(String(8), default="GET")
    status = Column(Integer, default=200)
    kind = Column(String(12), default="page")
    referrer_host = Column(String(120))
    country = Column(String(4))
    device = Column(String(12))
    visitor = Column(String(32), index=True, nullable=False)
