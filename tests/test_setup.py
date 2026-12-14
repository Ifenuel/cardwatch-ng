"""The setup command: one bank, its first officer, nothing else."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.models import Bank, BankUser
from app.security import check_password, hash_password
from app.setup import SetupError, create_bank_admin

ROOT = Path(__file__).resolve().parents[1]


def test_a_password_hash_verifies_and_never_repeats():
    first = hash_password("a long enough password")
    second = hash_password("a long enough password")
    assert first != second
    assert check_password("a long enough password", first)
    assert not check_password("the wrong password", first)


def test_a_broken_hash_is_refused():
    assert not check_password("anything", "not-a-hash")
    assert not check_password("anything", "md5$1$x$y")


def test_setup_creates_the_bank_and_its_admin(db):
    bank, user = create_bank_admin(db, "Example Microfinance Bank", "Ops@Example.ng", "correct horse battery")
    assert bank.name == "Example Microfinance Bank"
    assert user.bank_id == bank.id
    assert user.email == "ops@example.ng"
    assert user.role == "admin"
    assert check_password("correct horse battery", user.password_hash)
    assert db.query(BankUser).count() == 1


def test_a_second_officer_joins_the_same_bank(db):
    bank, _ = create_bank_admin(db, "Example Bank", "one@example.ng", "correct horse battery")
    other_bank, second = create_bank_admin(db, "Example Bank", "two@example.ng", "correct horse battery")
    assert other_bank.id == bank.id
    assert second.bank_id == bank.id
    assert db.query(Bank).count() == 1


def test_a_short_password_is_refused(db):
    with pytest.raises(SetupError):
        create_bank_admin(db, "Example Bank", "ops@example.ng", "short")


def test_a_bad_email_is_refused(db):
    with pytest.raises(SetupError):
        create_bank_admin(db, "Example Bank", "not-an-email", "correct horse battery")


def test_the_same_email_twice_is_refused(db):
    create_bank_admin(db, "Example Bank", "ops@example.ng", "correct horse battery")
    with pytest.raises(SetupError):
        create_bank_admin(db, "Another Bank", "ops@example.ng", "correct horse battery")


def test_the_command_runs_on_a_fresh_database(tmp_path):
    database = tmp_path / "install.db"
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{database}"
    env["CW_PASSWORD"] = "correct horse battery"
    env["SECRET_KEY"] = "test-secret"
    env["PYTHONPATH"] = str(ROOT)
    result = subprocess.run(
        [sys.executable, "-m", "app.setup", "--bank", "Fresh Bank", "--email", "ops@fresh.ng"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "Bank created: Fresh Bank" in result.stdout
    assert "ops@fresh.ng" in result.stdout
