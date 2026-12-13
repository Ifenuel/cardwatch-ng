"""Time helpers. Everything is stored in UTC."""
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite drops the timezone. Put it back."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def fmt(value: datetime | None) -> str:
    value = as_utc(value)
    if value is None:
        return "-"
    return value.strftime("%d %b %Y, %H:%M UTC")
