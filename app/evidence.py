"""Evidence pack for an auditor or an examiner.

The pack is one JSON document built from the saved records. It carries the
totals, the reason code counts, the result of walking the decision chain and
the readiness checks. The pack is signed with the install's secret key, so a
changed pack stops matching its signature. The decision rows also have a
digest that the install can rebuild from its own database.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime

from sqlalchemy import func, select

from . import readiness
from .audit import walk
from .config import get_settings
from .models import Bank, CardToken, DecisionLog, MerchantBlock
from .timeutil import as_utc, utcnow

PACK_VERSION = 1


def canonical(pack: dict) -> str:
    """Stable text for one pack, so the same facts give the same signature."""
    return json.dumps(pack, sort_keys=True, separators=(",", ":"), default=str)


def sign(pack: dict) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, canonical(pack).encode(), hashlib.sha256).hexdigest()


def decision_digest(db, bank_id: int | None) -> tuple[str, int]:
    """A digest over every saved decision row, in order, from the row fields."""
    statement = select(DecisionLog).order_by(DecisionLog.id)
    if bank_id is not None:
        statement = statement.where(DecisionLog.bank_id == bank_id)
    rows = db.scalars(statement).all()
    body = "\n".join(
        "|".join(
            [
                str(row.id),
                str(row.mti),
                str(row.stan),
                str(row.pan_token),
                str(row.merchant_id),
                str(row.amount),
                str(row.decision),
                ",".join(row.reason_codes or []),
                row.entry_hash or "",
            ]
        )
        for row in rows
    )
    return hashlib.sha256(body.encode()).hexdigest(), len(rows)


def _count(db, statement) -> int:
    return int(db.scalar(statement) or 0)


def build_pack(db, bank_id: int | None) -> dict:
    """Build the evidence pack for one bank, or for the whole host."""
    if bank_id is None:
        ids = db.scalars(select(Bank.id).order_by(Bank.id)).all()
        if len(ids) == 1:
            bank_id = ids[0]
    bank_name = None
    if bank_id is not None:
        bank = db.get(Bank, bank_id)
        bank_name = bank.name if bank else None

    def scope(statement):
        return statement if bank_id is None else statement.where(DecisionLog.bank_id == bank_id)

    total = _count(db, scope(select(func.count()).select_from(DecisionLog)))
    by_decision: dict[str, int] = {}
    for decision, count in db.execute(
        scope(select(DecisionLog.decision, func.count()).group_by(DecisionLog.decision))
    ).all():
        by_decision[str(decision)] = int(count)

    amount_statement = scope(select(func.coalesce(func.sum(DecisionLog.amount), 0)))
    total_amount = int(db.scalar(amount_statement) or 0)
    declined_amount = int(
        db.scalar(
            scope(
                select(func.coalesce(func.sum(DecisionLog.amount), 0)).where(
                    DecisionLog.decision.in_(["DECLINE", "SHADOW"])
                )
            )
        )
        or 0
    )

    reason_counts: dict[str, int] = {}
    reason_rows = db.scalars(
        scope(select(DecisionLog)).where(DecisionLog.decision.in_(["DECLINE", "SHADOW"]))
    ).all()
    for row in reason_rows:
        for code in row.reason_codes or []:
            reason_counts[str(code)] = reason_counts.get(str(code), 0) + 1

    merchants: dict[str, dict] = {}
    for row in reason_rows:
        bucket = merchants.setdefault(row.merchant_id, {"merchant_id": row.merchant_id, "declines": 0, "amount": 0})
        bucket["declines"] += 1
        bucket["amount"] += int(row.amount)
    top_merchants = sorted(merchants.values(), key=lambda item: (-item["amount"], item["merchant_id"]))[:10]

    chain_ok, chain_rows, chain_broken = walk(db, bank_id)
    head = db.scalar(
        scope(select(DecisionLog.entry_hash)).where(DecisionLog.entry_hash.is_not(None)).order_by(DecisionLog.id.desc()).limit(1)
    )
    first_at = db.scalar(scope(select(func.min(DecisionLog.created_at))))
    last_at = db.scalar(scope(select(func.max(DecisionLog.created_at))))
    digest, digest_rows = decision_digest(db, bank_id)
    blocked_merchants = _count(db, select(func.count()).select_from(MerchantBlock))
    cards = _count(
        db,
        select(func.count())
        .select_from(CardToken)
        .where(~CardToken.token.startswith("tok_visit_")),
    )

    pack = {
        "version": PACK_VERSION,
        "kind": "cardwatch-evidence-pack",
        "generated_at": utcnow().isoformat(),
        "bank": bank_name,
        "shadow_mode": get_settings().shadow_mode,
        "decisions": {
            "total": total,
            "approve": by_decision.get("APPROVE", 0),
            "decline": by_decision.get("DECLINE", 0),
            "shadow": by_decision.get("SHADOW", 0),
            "total_amount_kobo": total_amount,
            "declined_amount_kobo": declined_amount,
            "first_at": as_utc(first_at).isoformat() if first_at else None,
            "last_at": as_utc(last_at).isoformat() if last_at else None,
            "by_reason": dict(sorted(reason_counts.items())),
            "top_declined_merchants": top_merchants,
            "rows": digest_rows,
            "rows_digest": digest,
        },
        "cards": cards,
        "blocked_merchants": blocked_merchants,
        "chain": {
            "intact": chain_ok,
            "rows": chain_rows,
            "broken_at": chain_broken,
            "head_hash": head,
        },
        "checks": readiness.run(db, bank_id),
    }
    pack["signature"] = sign(pack)
    return pack


def verify_pack(db, pack: dict, bank_id: int | None = None) -> dict:
    """Check a pack's signature and its row digest against the saved records."""
    if not isinstance(pack, dict) or pack.get("kind") != "cardwatch-evidence-pack":
        return {"ok": False, "signature_ok": False, "rows_ok": False, "detail": "This file is not an evidence pack."}
    given = str(pack.get("signature") or "")
    body = {key: value for key, value in pack.items() if key != "signature"}
    expected = sign(body)
    signature_ok = bool(given) and hmac.compare_digest(given, expected)
    digest, rows = decision_digest(db, bank_id)
    saved = pack.get("decisions") if isinstance(pack.get("decisions"), dict) else {}
    rows_ok = bool(saved) and saved.get("rows_digest") == digest and saved.get("rows") == rows
    if not signature_ok:
        detail = "The signature does not match this install. The pack was changed or it came from another install."
    elif not rows_ok:
        detail = "The saved decisions no longer match this pack. The log changed after the pack was made."
    else:
        detail = f"The signature holds and all {rows:,} saved decisions match the pack."
    return {"ok": signature_ok and rows_ok, "signature_ok": signature_ok, "rows_ok": rows_ok, "detail": detail}


def csv_rows(pack: dict) -> list[list[str]]:
    """Summary lines for a spreadsheet, one fact per row."""
    decisions = pack.get("decisions", {})
    rows = [
        ["cardwatch evidence pack", ""],
        ["generated at", str(pack.get("generated_at", ""))],
        ["bank", str(pack.get("bank") or "all banks on this host")],
        ["decisions total", str(decisions.get("total", 0))],
        ["approved", str(decisions.get("approve", 0))],
        ["declined", str(decisions.get("decline", 0))],
        ["shadow recorded", str(decisions.get("shadow", 0))],
        ["total amount naira", f"{decisions.get('total_amount_kobo', 0) / 100:.2f}"],
        ["declined amount naira", f"{decisions.get('declined_amount_kobo', 0) / 100:.2f}"],
        ["chain intact", str(bool(pack.get("chain", {}).get("intact")))],
        ["chain head hash", str(pack.get("chain", {}).get("head_hash") or "")],
        ["rows digest", str(decisions.get("rows_digest", ""))],
        ["signature", str(pack.get("signature", ""))],
    ]
    for code, count in sorted((decisions.get("by_reason") or {}).items()):
        rows.append([f"reason {code}", str(count)])
    return rows
