"""Nigeria public holidays for 2025 and 2026.

Sources: Federal Ministry of Interior declarations and the published
calendar. Holidays that fall on a weekend are kept on their real date and
add nothing, because the working day count already skips weekends.
"""
from datetime import date

HOLIDAYS_2025 = {
    date(2025, 1, 1): "New Year's Day",
    date(2025, 3, 31): "Eid al-Fitr",
    date(2025, 4, 1): "Eid al-Fitr",
    date(2025, 4, 18): "Good Friday",
    date(2025, 4, 21): "Easter Monday",
    date(2025, 5, 1): "Workers' Day",
    date(2025, 6, 6): "Eid al-Adha",
    date(2025, 6, 9): "Eid al-Adha",
    date(2025, 6, 12): "Democracy Day",
    date(2025, 9, 4): "Eid al-Mawlid",
    date(2025, 10, 1): "Independence Day",
    date(2025, 12, 25): "Christmas Day",
    date(2025, 12, 26): "Boxing Day",
}

HOLIDAYS_2026 = {
    date(2026, 1, 1): "New Year's Day",
    date(2026, 3, 19): "Eid al-Fitr",
    date(2026, 3, 20): "Eid al-Fitr",
    date(2026, 4, 3): "Good Friday",
    date(2026, 4, 6): "Easter Monday",
    date(2026, 5, 1): "Workers' Day",
    date(2026, 5, 27): "Eid al-Adha",
    date(2026, 5, 28): "Eid al-Adha",
    date(2026, 6, 12): "Democracy Day",
    date(2026, 8, 25): "Eid al-Mawlid",
    date(2026, 10, 1): "Independence Day",
    date(2026, 12, 25): "Christmas Day",
    date(2026, 12, 26): "Boxing Day",
}

HOLIDAYS = {**HOLIDAYS_2025, **HOLIDAYS_2026}


def is_working_day(day: date) -> bool:
    return day.weekday() < 5 and day not in HOLIDAYS


def holiday_name(day: date) -> str | None:
    return HOLIDAYS.get(day)
