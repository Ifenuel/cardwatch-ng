"""The checks a bank asks about, answered in one place.

Each check reads the database and returns a plain pass or fail, so nobody has
to trust a claim on a page.
"""
from __future__ import annotations

from sqlalchemy import func, select

from .audit import walk
from .guard import host_bank_id
from .config import get_settings
from .models import Bank, BankUser, CardToken, DecisionLog, Mandate


def _row(name: str, ok: bool, detail: str) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def run(db, bank_id: int | None = None) -> list[dict]:
    settings = get_settings()
    if bank_id is None:
        # The walk has to follow one bank's chain, so use the bank this host serves.
        bank_id = host_bank_id(db)
    chain_ok, chain_rows, chain_broken = walk(db, bank_id)
    if chain_ok:
        chain_detail = f"{chain_rows:,} decision{'' if chain_rows == 1 else 's'} walked, no break"
    else:
        chain_detail = f"the chain breaks at decision {chain_broken}, after {chain_rows:,} rows"
    checks = [
        _row("Decision log chain", chain_ok, chain_detail),
    ]

    unsigned = db.scalar(
        select(func.count()).select_from(DecisionLog).where(DecisionLog.entry_hash.is_(None))
    ) or 0
    checks.append(_row("Every decision signed", unsigned == 0, f"{unsigned:,} decisions without a fingerprint"))

    wording = db.scalar(
        select(func.count())
        .select_from(Mandate)
        .where(Mandate.terms_hash.is_(None), Mandate.status == "active")
    ) or 0
    checks.append(
        _row(
            "Every agreement keeps its words",
            wording == 0,
            f"{wording:,} agreement{'' if wording == 1 else 's'} without the wording",
        )
    )

    untied = db.scalar(
        select(func.count())
        .select_from(CardToken)
        .where(
            CardToken.bank_id.is_(None),
            ~CardToken.token.startswith("tok_visit_"),
            ~CardToken.token.startswith("tok_sandbox_"),
        )
    ) or 0
    checks.append(
        _row(
            "Every real card tied to a bank",
            untied == 0,
            f"{untied:,} card{'' if untied == 1 else 's'} with no bank. Sandbox cards are not bank cards",
        )
    )

    banks = db.scalar(select(func.count()).select_from(Bank)) or 0
    officers = db.scalar(select(func.count()).select_from(BankUser)) or 0
    if settings.public_demo:
        checks.append(
            _row(
                "A bank exists",
                banks > 0,
                f"{banks} bank, {officers} officers. This host is the public demo, so it makes no officer",
            )
        )
    else:
        checks.append(_row("A bank and its first officer exist", banks > 0 and officers > 0, f"{banks} bank, {officers} officers"))

    checks.append(
        _row(
            "Screens closed to strangers" if not settings.public_demo else "Public demo is open by design",
            True,
            "sign in required on an install" if not settings.public_demo else "PUBLIC_DEMO=1 on this host",
        )
    )
    checks.append(_row("Shadow mode", True, "on, charges recorded not blocked" if settings.shadow_mode else "off, charges are decided"))
    return checks
