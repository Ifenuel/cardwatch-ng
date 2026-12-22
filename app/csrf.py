"""A token for every form, so another site cannot post a charge for a person.

The token is made from the cookie of the session. It cannot be guessed
without the server key, and a form posted from another site does not have
it.
"""
from __future__ import annotations

import hashlib
import hmac

from .config import get_settings

SESSION_COOKIE = "cw_session"


def token_for(value: str | None) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, (value or "anon").encode(), hashlib.sha256).hexdigest()


def token(request) -> str:
    value = request.cookies.get(SESSION_COOKIE) or getattr(request.state, "new_session_cookie", None)
    return token_for(value)


def is_valid(request, given: str | None) -> bool:
    if not given:
        return False
    return hmac.compare_digest(token(request), given)
