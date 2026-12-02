"""US Eastern time helpers.

Every trading decision date uses US Eastern time, never the laptop's local date
(Bhavik is in Melbourne; BUG-4..BUG-8 and BUG-14 were local-date bugs).
Holidays and early closes come in a later chunk (N5); until then only weekends are
treated as non-trading days.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
MELBOURNE = ZoneInfo("Australia/Melbourne")

RTH_OPEN = time(9, 30)
RTH_CLOSE = time(16, 0)
LAST_HOUR_START = time(14, 30)


def now_et(now: datetime | None = None) -> datetime:
    """Current time in ET. `now` must be timezone-aware if given."""
    if now is None:
        return datetime.now(ET)
    if now.tzinfo is None:
        raise ValueError("naive datetime: pass a timezone-aware datetime")
    return now.astimezone(ET)


def us_date(now: datetime | None = None) -> date:
    """The calendar date in New York (what 'today' means for trading)."""
    return now_et(now).date()


def is_weekday(d: date) -> bool:
    return d.weekday() < 5


def session_phase(now: datetime | None = None) -> str:
    """'closed', 'pre', 'open', 'last_hour' or 'post' for the ET session.

    TODO(N5): NYSE holidays and 13:00 early closes. Until then a weekday holiday reads
    as a normal session and a half-day sends the app to Index at 14:30 after the close.
    """
    t = now_et(now)
    if not is_weekday(t.date()):
        return "closed"
    clock = t.time()
    if clock < RTH_OPEN:
        return "pre"
    if clock < LAST_HOUR_START:
        return "open"
    if clock < RTH_CLOSE:
        return "last_hour"
    return "post"


def landing_tab(now: datetime | None = None) -> str:
    """Bhavik's rule (2 Dec 2026): open on Index in the last hour, otherwise Desk."""
    return "index" if session_phase(now) == "last_hour" else "desk"


def minutes_to_last_hour(now: datetime | None = None) -> int | None:
    """Minutes until 14:30 ET today, or None if it has started or it's not a weekday."""
    t = now_et(now)
    if not is_weekday(t.date()):
        return None
    start = datetime.combine(t.date(), LAST_HOUR_START, tzinfo=ET)
    if t >= start:
        return None
    return int((start - t) / timedelta(minutes=1))
