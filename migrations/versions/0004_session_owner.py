"""A session that belongs to an officer of a bank.

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sessions") as batch:
        batch.add_column(sa.Column("user_id", sa.Integer(), nullable=True))
        batch.create_index("ix_sessions_user_id", ["user_id"])
        batch.create_foreign_key("fk_sessions_user", "bank_user", ["user_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("sessions") as batch:
        batch.drop_constraint("fk_sessions_user", type_="foreignkey")
        batch.drop_index("ix_sessions_user_id")
        batch.drop_column("user_id")
