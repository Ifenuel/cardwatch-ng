#!/usr/bin/env python3
"""Backup and restore drill for the database.

1. Count the decisions and walk the chain.
2. Take a backup with the database engine's own backup call.
3. Replace the live database with the backup.
4. Count again and walk the chain again. Both must match.

    python3 scripts/restore_drill.py --database sqlite:///./cardwatch.db
"""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _sqlite_path(url: str) -> Path:
    raw = url.replace("sqlite:///", "", 1)
    path = Path(raw)
    return path if path.is_absolute() else (ROOT / path)


def _probe(url: str) -> dict:
    """Return counts, chain result and readiness checks from a fresh process."""
    code = (
        "import json,sys\n"
        "from sqlalchemy import select, func\n"
        "from app.db import get_session_factory\n"
        "from app.models import DecisionLog, CardToken\n"
        "from app.audit import walk\n"
        "from app import readiness\n"
        "with get_session_factory()() as db:\n"
        "    n = db.scalar(select(func.count()).select_from(DecisionLog)) or 0\n"
        "    c = db.scalar(select(func.count()).select_from(CardToken)) or 0\n"
        "    ok, rows, broken = walk(db, None)\n"
        "    checks = readiness.run(db)\n"
        "    print(json.dumps({'decisions': n, 'cards': c, 'ok': ok, 'rows': rows, 'checks': checks}))\n"
    )
    env = dict(os.environ)
    env["DATABASE_URL"] = url
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(f"probe failed: {out.stderr[-600:]}")
    import json

    return json.loads(out.stdout.strip().splitlines()[-1])


def drill(url: str) -> int:
    if not url.startswith("sqlite:///"):
        raise SystemExit("this drill runs on SQLite. For Postgres use pg_dump and pg_restore, see docs/runbook.md")
    live = _sqlite_path(url)
    if not live.exists():
        raise SystemExit(f"database not found: {live}")
    before = _probe(url)
    backup = Path(tempfile.mkdtemp(prefix="cw-backup-")) / "cardwatch-backup.db"
    source = sqlite3.connect(live)
    target = sqlite3.connect(backup)
    with target:
        source.backup(target)
    target.close()
    source.close()
    print(f"before restore: {before['decisions']} decisions, {before['cards']} cards, chain intact {before['ok']}")
    print(f"before checks: {sum(1 for c in before['checks'] if c['ok'])} of {len(before['checks'])} pass")
    print(f"backup size: {backup.stat().st_size} bytes")

    # Simulate the loss: the live file is removed and the backup is put back.
    saved = live.with_suffix(".before-drill")
    shutil.move(live, saved)
    shutil.copy2(backup, live)
    after = _probe(url)
    print(f"after restore:  {after['decisions']} decisions, {after['cards']} cards, chain intact {after['ok']}")
    print(f"after checks:  {sum(1 for c in after['checks'] if c['ok'])} of {len(after['checks'])} pass")

    # Start the app against the restored database and read the checks page.
    env = dict(os.environ)
    env["DATABASE_URL"] = url
    env.setdefault("SECRET_KEY", "drill-only")
    env.setdefault("APP_ENV", "production")
    env.setdefault("PUBLIC_DEMO", "0")
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from app.db import get_session_factory\n"
                "from app import readiness\n"
                "with get_session_factory()() as db:\n"
                "    rows = readiness.run(db)\n"
                "    print('checks pass', all(r['ok'] for r in rows), len(rows))\n"
            ),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    print("app starts on the restored database:", out.stdout.strip() or out.stderr[-400:])
    checks_same = before["checks"] == after["checks"]
    print("checks match before and after:", checks_same)
    ok = (
        before["decisions"] == after["decisions"]
        and before["cards"] == after["cards"]
        and before["ok"]
        and after["ok"]
        and checks_same
        and out.returncode == 0
    )
    if ok:
        saved.unlink(missing_ok=True)
        shutil.rmtree(backup.parent, ignore_errors=True)
    else:
        print(f"restore drill failed. The original file is at {saved}")
    print("RESTORE DRILL PASSED" if ok else "RESTORE DRILL FAILED")
    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Backup and restore the database, then check it")
    parser.add_argument("--database", default=os.environ.get("DATABASE_URL", "sqlite:///./cardwatch.db"))
    args = parser.parse_args()
    raise SystemExit(drill(args.database))


if __name__ == "__main__":
    main()
