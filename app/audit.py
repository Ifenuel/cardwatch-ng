"""A chain over the decision log.

Each decision carries a hash made from the one before it and its own fields.
Change one row and every hash after it stops matching, so a bank can prove
to an auditor that the log was not edited.
"""
from __future__ import annotations

import hashlib

from sqlalchemy import select

GENESIS = "0" * 64


def digest(prev_hash: str | None, parts: list[str]) -> str:
    body = "|".join([prev_hash or GENESIS, *[str(part) for part in parts]])
    return hashlib.sha256(body.encode()).hexdigest()


def last_hash(db, bank_id: int | None) -> str:
    from .models import DecisionLog

    statement = select(DecisionLog.entry_hash).where(DecisionLog.entry_hash.is_not(None))
    if bank_id is not None:
        statement = statement.where(DecisionLog.bank_id == bank_id)
    value = db.scalar(statement.order_by(DecisionLog.id.desc()).limit(1))
    return value or GENESIS


def verify(db, bank_id: int | None = None) -> tuple[bool, int]:
    """Walk the chain and count the rows. A single broken link fails the walk."""
    from .models import DecisionLog

    statement = select(DecisionLog).where(DecisionLog.entry_hash.is_not(None))
    if bank_id is not None:
        statement = statement.where(DecisionLog.bank_id == bank_id)
    rows = db.scalars(statement.order_by(DecisionLog.id)).all()
    previous = GENESIS
    for row in rows:
        expected = digest(
            previous,
            [row.mti, row.stan, row.pan_token, row.merchant_id, row.amount, row.decision, ",".join(row.reason_codes or [])],
        )
        if row.entry_hash != expected or (row.prev_hash or GENESIS) != previous:
            return False, len(rows)
        previous = row.entry_hash
    return True, len(rows)
