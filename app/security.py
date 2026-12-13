"""Anonymous sessions and sandbox API keys. No sign up, no email."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import ApiKey, LoginSession
from .timeutil import as_utc, utcnow

COOKIE_NAME = "cw_session"
KEY_PREFIX = "cw_live_"
KEY_CHARS = 32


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


PASSWORD_ROUNDS = 200_000


def hash_password(password: str) -> str:
    """A slow hash with its own salt, so a stolen table does not give up passwords."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PASSWORD_ROUNDS)
    return f"pbkdf2_sha256${PASSWORD_ROUNDS}${salt}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        scheme, rounds, salt, digest = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds))
        return hmac.compare_digest(candidate.hex(), digest)
    except (ValueError, TypeError):
        return False


def hash_value(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def start_session(db: Session) -> str:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.add(
        LoginSession(
            token_hash=hash_value(token),
            created_at=now,
            expires_at=now + timedelta(hours=get_settings().session_hours),
        )
    )
    db.commit()
    return sign_cookie(token)


def session_is_valid(db: Session, cookie_value: str | None) -> bool:
    token = read_cookie(cookie_value)
    if not token:
        return False
    row = db.scalar(select(LoginSession).where(LoginSession.token_hash == hash_value(token)))
    if row is None:
        return False
    if as_utc(row.expires_at) < utcnow():
        db.delete(row)
        db.commit()
        return False
    return True


def create_api_key(db: Session, label: str) -> str:
    plain = KEY_PREFIX + secrets.token_urlsafe(KEY_CHARS).replace("-", "").replace("_", "")[:KEY_CHARS]
    db.add(
        ApiKey(
            key_hash=hash_value(plain),
            prefix=plain[:12],
            label=(label or "sandbox")[:80],
            revoked=False,
        )
    )
    db.commit()
    return plain


def api_key_from_request(db: Session, value: str | None) -> ApiKey | None:
    if not value:
        return None
    if not value.startswith(KEY_PREFIX):
        return None
    row = db.scalar(select(ApiKey).where(ApiKey.key_hash == hash_value(value)))
    if row is None or row.revoked:
        return None
    return row
