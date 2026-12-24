"""How stored dates and times are written on the pages. Stored values never change."""

from __future__ import annotations

from datetime import date, datetime


def plain_date(value: str | None) -> str:
    """`2026-10-28` becomes `Oct 28, 2026`. Anything that isn't a date is shown as it is."""
    try:
        day = date.fromisoformat((value or "")[:10])
    except ValueError:
        return value or ""
    return f"{day:%b} {day.day}, {day.year}"


def plain_time(value: str | None) -> str:
    """`2026-10-26T21:42:00Z` becomes `Oct 26, 2026, 9:42 PM UTC`."""
    try:
        moment = datetime.strptime(value or "", "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return value or ""
    return f"{plain_date(value)}, {moment.hour % 12 or 12}:{moment:%M %p} UTC"
