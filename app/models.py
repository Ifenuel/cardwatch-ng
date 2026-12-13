"""Tables for authorisations, alerts and disputes."""
from __future__ import annotations

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .db import Base
from .timeutil import utcnow


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    email = Column(String(200), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    cards = relationship("Card", back_populates="customer")
    disputes = relationship("Dispute", back_populates="customer")


class Card(Base):
    __tablename__ = "cards"

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False, index=True)
    # Never a PAN. The token stands in for the card and the last four help the customer recognise it.
    token = Column(String(64), nullable=False, unique=True, index=True)
    last4 = Column(String(4), nullable=False)
    bin6 = Column(String(6), nullable=False)
    scheme = Column(String(20), nullable=False)
    status = Column(String(16), nullable=False, default="active")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    frozen_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    customer = relationship("Customer", back_populates="cards")


class CardAuthorisation(Base):
    __tablename__ = "card_authorisations"

    id = Column(Integer, primary_key=True)
    mti = Column(String(4), nullable=False)
    stan = Column(String(6), nullable=False)
    card_token = Column(String(64), nullable=False, index=True)
    last4 = Column(String(4), nullable=False)
    amount_kobo = Column(Integer, nullable=False)
    currency = Column(String(3), nullable=False, default="NGN")
    channel = Column(String(16), nullable=False)
    entry_mode = Column(String(32), nullable=False)
    merchant_id = Column(String(32), nullable=False, index=True)
    descriptor = Column(String(120), nullable=False)
    device_id = Column(String(64), nullable=False)
    ip = Column(String(45), nullable=False)
    country = Column(String(2), nullable=False)
    response_code = Column(String(3), nullable=False)
    three_ds_status = Column(String(24), nullable=False)
    authorised_at = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    # Ground truth from the simulator. A real issuer would fill this from chargebacks later.
    is_fraud = Column(Boolean, nullable=False, default=False)
    scenario = Column(String(32), nullable=False, default="normal")
    risk_score = Column(Integer, nullable=False, default=0)
    flagged = Column(Boolean, nullable=False, default=False)
    flagged_at = Column(DateTime(timezone=True), nullable=True)
    reason_codes = Column(JSON, nullable=True)


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True)
    kind = Column(String(16), nullable=False, index=True)
    auth_id = Column(Integer, ForeignKey("card_authorisations.id"), nullable=True)
    dispute_id = Column(Integer, ForeignKey("disputes.id"), nullable=True)
    reason_codes = Column(JSON, nullable=True)
    risk_score = Column(Integer, nullable=True)
    message = Column(Text, nullable=False)
    status = Column(String(16), nullable=False, default="open")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class Dispute(Base):
    __tablename__ = "disputes"

    id = Column(Integer, primary_key=True)
    reference = Column(String(32), nullable=False, unique=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False, index=True)
    card_id = Column(Integer, ForeignKey("cards.id"), nullable=True)
    card_token = Column(String(64), nullable=True)
    merchant_id = Column(String(32), nullable=True)
    descriptor = Column(String(120), nullable=False)
    bank_name = Column(String(80), nullable=False)
    channel = Column(String(16), nullable=False)
    amount_kobo = Column(Integer, nullable=False)
    currency = Column(String(3), nullable=False, default="NGN")
    charged_at = Column(DateTime(timezone=True), nullable=False)
    reported_at = Column(DateTime(timezone=True), nullable=False)
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    refunded_at = Column(DateTime(timezone=True), nullable=True)
    tracking_number = Column(String(64), nullable=True)
    status = Column(String(16), nullable=False, default="open")
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    customer = relationship("Customer", back_populates="disputes")
    card = relationship("Card")


class MerchantBlock(Base):
    __tablename__ = "merchant_blocks"
    __table_args__ = (UniqueConstraint("customer_id", "merchant_id", name="uq_merchant_block"),)

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False)
    merchant_id = Column(String(32), nullable=False)
    reason = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class LoginSession(Base):
    __tablename__ = "sessions"

    id = Column(Integer, primary_key=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
