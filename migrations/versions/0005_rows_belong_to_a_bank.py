"""Every row that belongs to a bank carries the bank id.

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLES = ["card_token", "mandate", "decision_log", "api_key"]


def upgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("bank_id", sa.Integer(), nullable=True))
            batch.create_index(f"ix_{table}_bank_id", ["bank_id"])
            batch.create_foreign_key(f"fk_{table}_bank", "bank", ["bank_id"], ["id"])
    # Rows that existed before this migration belong to the first bank on the install.
    op.execute(
        "UPDATE card_token SET bank_id = (SELECT MIN(id) FROM bank) WHERE bank_id IS NULL"
        " AND EXISTS (SELECT 1 FROM bank)"
    )
    for table in TABLES[1:]:
        op.execute(
            f"UPDATE {table} SET bank_id = (SELECT MIN(id) FROM bank) WHERE bank_id IS NULL"
            " AND EXISTS (SELECT 1 FROM bank)"
        )


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(f"fk_{table}_bank", type_="foreignkey")
            batch.drop_index(f"ix_{table}_bank_id")
            batch.drop_column("bank_id")
