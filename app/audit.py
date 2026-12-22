"""A chain over the decision log.

Each decision carries a hash made from the one before it and its own fields.
Change one row and every hash after it stops matching, so a bank can prove
to an auditor that the log was not edited.
"""
from __future__ import annotations

import hashlib
import threading

from sqlalchemy import select, text

GENESIS = "0" * 64
# One writer at a time in this process. On Postgres the advisory lock covers
# other instances that share the database.
_APPEND_LOCK = threading.Lock()
CHAIN_LOCK_KEY = 730202612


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


def row_digest(row) -> str:
    """The hash of one decision, given the hash before it."""
    return digest(
        row.prev_hash if row.prev_hash is not None else GENESIS,
        [row.mti, row.stan, row.pan_token, row.merchant_id, row.amount, row.decision, ",".join(row.reason_codes or [])],
    )


def walk(db, bank_id: int | None = None) -> tuple[bool, int, int | None]:
    """Walk the chain. Returns in order: intact, rows walked, the row that breaks it."""
    from .models import DecisionLog

    statement = select(DecisionLog).where(DecisionLog.entry_hash.is_not(None))
    if bank_id is not None:
        statement = statement.where(DecisionLog.bank_id == bank_id)
    rows = db.scalars(statement.order_by(DecisionLog.id)).all()
    previous = GENESIS
    walked = 0
    for row in rows:
        if row.entry_hash != row_digest(row) or (row.prev_hash or GENESIS) != previous:
            return False, walked, row.id
        previous = row.entry_hash
        walked += 1
    return True, walked, None


def verify(db, bank_id: int | None = None) -> tuple[bool, int]:
    """Walk the chain and count the rows. A single broken link fails the walk."""
    ok, walked, _broken = walk(db, bank_id)
    return ok, walked


def append(db, record, chain_bank_id: int | None) -> None:
    """Put one decision at the end of the chain and commit it.

    The read of the last hash and the insert happen under one lock, so two
    charges arriving together cannot both claim the same row before them.
    """
    with _APPEND_LOCK:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": CHAIN_LOCK_KEY})
        record.prev_hash = last_hash(db, chain_bank_id)
        record.entry_hash = digest(
            record.prev_hash,
            [
                record.mti,
                record.stan,
                record.pan_token,
                record.merchant_id,
                record.amount,
                record.decision,
                ",".join(record.reason_codes or []),
            ],
        )
        db.add(record)
        db.commit()
        db.refresh(record)


def reseal(db, bank_id: int | None = None) -> int:
    """Sign the log again, in order. Only for a log whose rows were removed on purpose."""
    from .models import DecisionLog

    statement = select(DecisionLog).order_by(DecisionLog.id)
    if bank_id is not None:
        statement = statement.where(DecisionLog.bank_id == bank_id)
    rows = db.scalars(statement).all()
    previous = GENESIS
    for row in rows:
        row.prev_hash = previous
        row.entry_hash = row_digest(row)
        previous = row.entry_hash
    db.commit()
    return len(rows)
