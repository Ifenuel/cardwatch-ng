"""The words a cardholder agreed to, kept as they were shown.

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("mandate") as batch:
        batch.add_column(sa.Column("terms_text", sa.Text(), nullable=True))
        batch.add_column(sa.Column("terms_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("agreed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("agreed_channel", sa.String(length=32), nullable=True))
        batch.create_index("ix_mandate_terms_hash", ["terms_hash"])


def downgrade() -> None:
    with op.batch_alter_table("mandate") as batch:
        batch.drop_index("ix_mandate_terms_hash")
        batch.drop_column("agreed_channel")
        batch.drop_column("agreed_at")
        batch.drop_column("terms_hash")
        batch.drop_column("terms_text")
