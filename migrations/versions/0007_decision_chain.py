"""A hash chain over the decision log.

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("decision_log") as batch:
        batch.add_column(sa.Column("prev_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("entry_hash", sa.String(length=64), nullable=True))
        batch.create_index("ix_decision_log_entry_hash", ["entry_hash"])


def downgrade() -> None:
    with op.batch_alter_table("decision_log") as batch:
        batch.drop_index("ix_decision_log_entry_hash")
        batch.drop_column("entry_hash")
        batch.drop_column("prev_hash")
