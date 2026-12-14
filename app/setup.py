"""Create the first bank and its first admin account.

This runs once, on a fresh install, inside the bank's own network:

    python -m app.setup --bank "Example Microfinance Bank" --email ops@example.ng

It asks for a password, makes the bank, makes the first admin, and stops. Nothing
leaves the machine. Every later officer is made by that admin.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from sqlalchemy import select

from .db import Base, get_engine, get_session_factory
from .models import Bank, BankUser
from .security import hash_password
from .timeutil import utcnow

MIN_PASSWORD_LENGTH = 12


def upgrade_database() -> None:
    """Bring a fresh database up to date, so one command is enough to install.

    The migration first, and then a create for any table a migration does not
    cover. The second step only adds what is missing, so it is safe to repeat.
    """
    ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    if ini.exists():
        from alembic import command
        from alembic.config import Config

        try:
            command.upgrade(Config(str(ini)), "head")
        except Exception as error:  # a database made before the migration history
            print(f"Migration skipped: {error}", file=sys.stderr)
    Base.metadata.create_all(get_engine())


class SetupError(Exception):
    pass


def create_bank_admin(db, bank_name: str, email: str, password: str, role: str = "admin"):
    """Make one bank and its first officer. Refuse anything that already exists."""
    name = " ".join(bank_name.split())
    address = email.strip().lower()
    if not name:
        raise SetupError("the bank needs a name")
    if "@" not in address:
        raise SetupError("that is not an email address")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SetupError(f"the password must be at least {MIN_PASSWORD_LENGTH} characters")
    if role not in {"admin", "analyst", "viewer"}:
        raise SetupError("the role must be admin, analyst or viewer")
    if db.scalar(select(BankUser).where(BankUser.email == address)) is not None:
        raise SetupError("an officer with that email already exists")

    bank = db.scalar(select(Bank).where(Bank.name == name))
    if bank is None:
        bank = Bank(name=name, created_at=utcnow())
        db.add(bank)
        db.commit()
        db.refresh(bank)

    user = BankUser(
        bank_id=bank.id,
        email=address,
        password_hash=hash_password(password),
        role=role,
        created_at=utcnow(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return bank, user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create the first bank and its first admin.")
    parser.add_argument("--bank", required=True, help="the bank's name, as the bank writes it")
    parser.add_argument("--email", required=True, help="the first officer's email")
    parser.add_argument("--role", default="admin", choices=["admin", "analyst", "viewer"])
    parser.add_argument("--password", help="omit this and the command asks for it, or set CW_PASSWORD")
    args = parser.parse_args(argv)

    password = args.password or os.environ.get("CW_PASSWORD")
    if not password:
        password = getpass.getpass("Password for the first officer: ")
        if password != getpass.getpass("Same password again: "):
            print("The two passwords do not match. Nothing was created.", file=sys.stderr)
            return 2

    upgrade_database()
    factory = get_session_factory()
    with factory() as session:
        try:
            bank, user = create_bank_admin(session, args.bank, args.email, password, args.role)
        except SetupError as error:
            print(f"Nothing was created. {error}", file=sys.stderr)
            return 2

    from .data import load_all

    with factory() as session:
        stats, cases = load_all(session)

    print(f"Bank created: {bank.name} (number {bank.id})")
    print(f"First officer: {user.email} as {user.role}")
    print(f"Reference data loaded: {stats} complaint rows and {cases} dispute cases")
    print("Sign in on the address this service runs on. No other machine was told.")
    get_engine().dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
