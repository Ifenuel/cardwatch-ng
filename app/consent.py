"""The record of what a cardholder agreed to.

A mandate is a promise between a person and a merchant. The promise is only
worth something if the exact words are kept, so this module writes the
wording, its fingerprint and the moment it was agreed.
"""
from __future__ import annotations

import hashlib


def fingerprint(text: str) -> str:
    """A short value that proves the wording later, without showing it."""
    return hashlib.sha256((text or "").strip().encode()).hexdigest()


def default_wording(merchant_name: str, merchant_id: str, cap_kobo: int, period: str, count: int) -> str:
    """The sentence a bank shows before a card is saved for a merchant."""
    cap = f"{cap_kobo / 100:,.2f}"
    return (
        f"I agree that {merchant_name} ({merchant_id}) may charge my card up to NGN {cap} "
        f"{period}, at most {count} time{'s' if count != 1 else ''} in that period, and that "
        "they will tell me at least 24 hours before each charge. I can cancel this agreement "
        "at any time, and a cancelled agreement cannot be charged."
    )
