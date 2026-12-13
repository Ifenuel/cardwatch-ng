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
    # batch mode rebuilds the table where the database cannot change a type in place
    with op.batch_alter_table("mandate") as batch:
        batch.alter_column("max_amount", type_=sa.BigInteger(), existing_nullable=False)
    with op.batch_alter_table("decision_log") as batch:
        batch.alter_column("amount", type_=sa.BigInteger(), existing_nullable=False)


def downgrade() -> None:
    op.alter_column("decision_log", "amount", type_=sa.Integer(), existing_nullable=False)
    op.alter_column("mandate", "max_amount", type_=sa.Integer(), existing_nullable=False)
