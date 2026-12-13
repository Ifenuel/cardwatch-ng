"""Password hashing and database backed sessions.

Passwords use scrypt from the standard library, so there is no extra
dependency and no plain text password on disk. The session cookie carries
an integrity tag made with SECRET_KEY, and the database stores only a hash
of the session token.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Customer, LoginSession
from .timeutil import as_utc, utcnow

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
COOKIE_NAME = "cw_session"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32
    )
    return "scrypt${}${}${}${}${}".format(
        _SCRYPT_N,
        _SCRYPT_R,
        _SCRYPT_P,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    salt = base64.b64decode(salt_b64)
    expected = base64.b64decode(digest_b64)
    got = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected)
    )
    return hmac.compare_digest(got, expected)


def _sign(token: str) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, token.encode(), hashlib.sha256).hexdigest()[:32]


def sign_cookie(token: str) -> str:
    return f"{token}.{_sign(token)}"


def read_cookie(value: str | None) -> str | None:
    if not value or "." not in value:
        return None
    token, tag = value.rsplit(".", 1)
    if not hmac.compare_digest(tag, _sign(token)):
        return None
    return token


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, customer: Customer) -> str:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.add(
        LoginSession(
            token_hash=hash_token(token),
            customer_id=customer.id,
            created_at=now,
            expires_at=now + timedelta(hours=get_settings().session_hours),
        )
    )
    db.commit()
    return sign_cookie(token)


def end_session(db: Session, cookie_value: str | None) -> None:
    token = read_cookie(cookie_value)
    if not token:
        return
    row = db.scalar(select(LoginSession).where(LoginSession.token_hash == hash_token(token)))
    if row:
        db.delete(row)
        db.commit()


def customer_from_cookie(db: Session, cookie_value: str | None) -> Customer | None:
    token = read_cookie(cookie_value)
    if not token:
        return None
    row = db.scalar(select(LoginSession).where(LoginSession.token_hash == hash_token(token)))
    if row is None:
        return None
    if as_utc(row.expires_at) < utcnow():
        db.delete(row)
        db.commit()
        return None
    return db.get(Customer, row.customer_id)


def authenticate(db: Session, email: str, password: str) -> Customer | None:
    customer = db.scalar(select(Customer).where(Customer.email == email.lower().strip()))
    if customer is None:
        return None
    if not verify_password(password, customer.password_hash):
        return None
    return customer
