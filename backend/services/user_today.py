"""The user's own 'today', worked out once per request from their IANA time zone.

The server runs in UTC, so its clock is a day off for users for part of every day. Clients send
their zone (Intl.DateTimeFormat().resolvedOptions().timeZone); anything missing or invalid
falls back to the server date, which is what the app did before.
"""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_TIMEZONE_LENGTH = 64  # the longest real IANA names are about 30 characters


def resolve_zone(name: str | None) -> ZoneInfo | None:
    """The ZoneInfo for an IANA name, or None if it is missing, too long or not a real zone."""
    if not name or len(name) > MAX_TIMEZONE_LENGTH:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError, TypeError):
        return None


def user_today(timezone_name: str | None = None, now: datetime | None = None) -> date:
    """Today's date in the user's zone; the server's local date if the zone can't be used.
    `now` (timezone-aware) exists so tests can fix the clock."""
    now = now or datetime.now(timezone.utc)
    zone = resolve_zone(timezone_name)
    return now.astimezone(zone).date() if zone else now.astimezone().date()
