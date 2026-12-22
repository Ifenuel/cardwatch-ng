"""A card holder sign-in code for the self-service card page.

Revision ID: 0010
Revises: 0009
"""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("card_token", sa.Column("holder_code_hash", sa.String(length=128), nullable=True))
    op.add_column("card_token", sa.Column("holder_code_set_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("card_token", "holder_code_set_at")
    op.drop_column("card_token", "holder_code_hash")
