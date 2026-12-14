"""A row per request, so the owner can see visits and refused calls.

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "page_view",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("path", sa.String(length=200), nullable=False),
        sa.Column("method", sa.String(length=8), nullable=True),
        sa.Column("status", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=12), nullable=True),
        sa.Column("referrer_host", sa.String(length=120), nullable=True),
        sa.Column("country", sa.String(length=4), nullable=True),
        sa.Column("device", sa.String(length=12), nullable=True),
        sa.Column("visitor", sa.String(length=32), nullable=False),
    )
    op.create_index("ix_page_view_at", "page_view", ["at"])
    op.create_index("ix_page_view_visitor", "page_view", ["visitor"])


def downgrade() -> None:
    op.drop_table("page_view")
