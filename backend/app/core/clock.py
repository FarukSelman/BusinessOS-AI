"""
The one source of "now" and "today" for business logic.

Business days follow the business's wall clock (settings.APP_TIMEZONE,
Europe/Istanbul by default), not the server's local time or UTC. Use
`today()` instead of `date.today()` and `now()` instead of `datetime.now()`,
so a request at 00:30 Istanbul time (21:30 UTC) is on the right day.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.core.config import settings


def tz() -> ZoneInfo:
    return ZoneInfo(settings.APP_TIMEZONE)


def now() -> datetime:
    """Aware current time in APP_TIMEZONE."""
    return datetime.now(tz())


def now_naive() -> datetime:
    """Current wall-clock time in APP_TIMEZONE without tzinfo (like appointment times in the DB)."""
    return now().replace(tzinfo=None)


def today() -> date:
    """Today's date in APP_TIMEZONE."""
    return now().date()
