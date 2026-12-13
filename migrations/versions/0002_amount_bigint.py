"""Amounts from 64 bit columns, so a very large charge cannot overflow.

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("mandate", "max_amount", type_=sa.BigInteger(), existing_nullable=False)
    op.alter_column("decision_log", "amount", type_=sa.BigInteger(), existing_nullable=False)


def downgrade() -> None:
    op.alter_column("decision_log", "amount", type_=sa.Integer(), existing_nullable=False)
    op.alter_column("mandate", "max_amount", type_=sa.Integer(), existing_nullable=False)
