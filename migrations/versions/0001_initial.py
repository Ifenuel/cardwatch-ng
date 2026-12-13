"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "card_token",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("token", sa.String(64), nullable=False),
        sa.Column("last4", sa.String(4), nullable=False),
        sa.Column("customer_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("frozen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_card_token_token", "card_token", ["token"], unique=True)

    op.create_table(
        "mandate",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("card_token", sa.String(64), nullable=False),
        sa.Column("merchant_id", sa.String(64), nullable=False),
        sa.Column("merchant_name", sa.String(120), nullable=False),
        sa.Column("max_amount", sa.Integer, nullable=False),
        sa.Column("period", sa.String(16), nullable=False),
        sa.Column("max_count_per_period", sa.Integer, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("notice_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mandate_card_token", "mandate", ["card_token"])
    op.create_index("ix_mandate_merchant_id", "mandate", ["merchant_id"])

    op.create_table(
        "decision_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("mti", sa.String(4), nullable=False),
        sa.Column("stan", sa.String(6), nullable=False),
        sa.Column("pan_token", sa.String(64), nullable=False),
        sa.Column("merchant_id", sa.String(64), nullable=False),
        sa.Column("amount", sa.Integer, nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("entry_mode", sa.String(32), nullable=False),
        sa.Column("mit_indicator", sa.String(8), nullable=False),
        sa.Column("network_transaction_id", sa.String(64), nullable=True),
        sa.Column("decision", sa.String(8), nullable=False),
        sa.Column("reason_codes", sa.JSON, nullable=False),
        sa.Column("matched_mandate_id", sa.Integer, sa.ForeignKey("mandate.id"), nullable=True),
        sa.Column("latency_ms", sa.Numeric(10, 3), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_decision_log_pan_token", "decision_log", ["pan_token"])
    op.create_index("ix_decision_log_merchant_id", "decision_log", ["merchant_id"])
    op.create_index("ix_decision_log_created_at", "decision_log", ["created_at"])

    op.create_table(
        "api_key",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("prefix", sa.String(16), nullable=False),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean, nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_api_key_key_hash", "api_key", ["key_hash"], unique=True)
    op.create_index("ix_api_key_prefix", "api_key", ["prefix"])

    op.create_table(
        "complaint_stat",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("bank", sa.String(120), nullable=False),
        sa.Column("period", sa.String(16), nullable=False),
        sa.Column("complaints_received", sa.Integer, nullable=True),
        sa.Column("amount_claimed_ngn", sa.Numeric(20, 2), nullable=True),
        sa.Column("complaints_resolved", sa.Integer, nullable=True),
        sa.Column("amount_refunded_ngn", sa.Numeric(20, 2), nullable=True),
        sa.Column("escalated_to_cbn", sa.Integer, nullable=True),
        sa.Column("unresolved_ngn", sa.Numeric(20, 2), nullable=True),
        sa.Column("refund_pct_of_claimed", sa.Numeric(8, 2), nullable=True),
        sa.Column("source_url", sa.String(500), nullable=False),
        sa.Column("note", sa.String(300), nullable=True),
        sa.UniqueConstraint("bank", "period", name="uq_complaint_stat"),
    )

    op.create_table(
        "cases",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("case_id", sa.String(16), nullable=False),
        sa.Column("person", sa.String(120), nullable=True),
        sa.Column("bank", sa.String(120), nullable=False),
        sa.Column("counterparty_or_narration", sa.String(300), nullable=True),
        sa.Column("amount_ngn", sa.Numeric(20, 2), nullable=True),
        sa.Column("charged_date", sa.Date, nullable=True),
        sa.Column("reported_date", sa.Date, nullable=True),
        sa.Column("bank_stated_timeline", sa.String(120), nullable=True),
        sa.Column("outcome", sa.Text, nullable=True),
        sa.Column("refunded_ngn", sa.Numeric(20, 2), nullable=True),
        sa.Column("days_to_refund", sa.Integer, nullable=True),
        sa.Column("dispute_class", sa.String(40), nullable=False),
        sa.Column("confidence", sa.String(16), nullable=False),
        sa.Column("publisher", sa.String(80), nullable=False),
        sa.Column("published", sa.Date, nullable=True),
        sa.Column("source_url", sa.String(500), nullable=False),
        sa.Column("acknowledged_date", sa.Date, nullable=True),
    )
    op.create_index("ix_cases_case_id", "cases", ["case_id"], unique=True)

    op.create_table(
        "merchant_block",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("merchant_id", sa.String(64), nullable=False),
        sa.Column("reason", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("merchant_id", name="uq_merchant_block"),
    )

    op.create_table(
        "sessions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_sessions_token_hash", "sessions", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_table("sessions")
    op.drop_table("merchant_block")
    op.drop_table("cases")
    op.drop_table("complaint_stat")
    op.drop_table("api_key")
    op.drop_table("decision_log")
    op.drop_table("mandate")
    op.drop_table("card_token")
