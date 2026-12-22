"""A card level merchant block and a debit notice before a saved card charge.

Revision ID: 0009
Revises: 0008
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "card_merchant_block",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("bank.id"), nullable=True),
        sa.Column("card_token", sa.String(length=64), nullable=False),
        sa.Column("merchant_id", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("card_token", "merchant_id", name="uq_card_merchant_block"),
    )
    op.create_index("ix_card_merchant_block_bank_id", "card_merchant_block", ["bank_id"])
    op.create_index("ix_card_merchant_block_card_token", "card_merchant_block", ["card_token"])
    op.create_index("ix_card_merchant_block_merchant_id", "card_merchant_block", ["merchant_id"])

    op.create_table(
        "debit_notice",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("bank.id"), nullable=True),
        sa.Column("card_token", sa.String(length=64), nullable=False),
        sa.Column("merchant_id", sa.String(length=64), nullable=False),
        sa.Column("merchant_name", sa.String(length=120), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_debit_notice_bank_id", "debit_notice", ["bank_id"])
    op.create_index("ix_debit_notice_card_token", "debit_notice", ["card_token"])
    op.create_index("ix_debit_notice_merchant_id", "debit_notice", ["merchant_id"])


def downgrade() -> None:
    op.drop_table("debit_notice")
    op.drop_table("card_merchant_block")
