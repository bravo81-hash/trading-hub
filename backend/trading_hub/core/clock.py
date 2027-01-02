"""US Eastern time helpers.

Every trading decision date uses US Eastern time, never the laptop's local date
(Bhavik is in Melbourne; BUG-4..BUG-8 and BUG-14 were local-date bugs).
Holidays and 13:00 early closes come from `trading_hub.core.calendar` (N5).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import calendar as nyse

ET = ZoneInfo("America/New_York")
MELBOURNE = ZoneInfo("Australia/Melbourne")

RTH_OPEN = time(9, 30)
RTH_CLOSE = time(16, 0)
LAST_HOUR_START = time(14, 30)
LAST_HOUR = timedelta(minutes=90)  # 14:30-16:00 on a normal day; 11:30-13:00 on an early close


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


def is_trading_day(d: date) -> bool:
    """Weekday and not an NYSE holiday."""
    return nyse.is_trading_day(d)


def close_time(d: date) -> time | None:
    """16:00, 13:00 on an early close, None when the market is shut."""
    return nyse.close_time(d)


def last_hour_start(d: date) -> time | None:
    """Start of the last-hour window (90 minutes before the close): 14:30, or 11:30 on a 13:00 close."""
    c = nyse.close_time(d)
    if c is None:
        return None
    return (datetime.combine(d, c) - LAST_HOUR).time()


def session_phase(now: datetime | None = None) -> str:
    """'closed', 'pre', 'open', 'last_hour' or 'post' for the ET session.

    Holidays read 'closed'; on an early-close day the session ends at 13:00 and the
    last hour is 11:30-13:00.
    """
    t = now_et(now)
    d = t.date()
    close = nyse.close_time(d)
    if close is None:
        return "closed"
    clock = t.time()
    if clock < RTH_OPEN:
        return "pre"
    if clock < last_hour_start(d):
        return "open"
    if clock < close:
        return "last_hour"
    return "post"


def landing_tab(now: datetime | None = None) -> str:
    """Always Session: Desk became Session's first step, Brief (Bhavik 6 Dec 2026). In the last-hour window the page
    also jumps to Session if it is open elsewhere (App.tsx). `now` is kept for callers and tests."""
    return "session"


def minutes_to_last_hour(now: datetime | None = None) -> int | None:
    """Minutes until the last hour starts today, or None if it has started or it's not a trading day."""
    t = now_et(now)
    lh = last_hour_start(t.date())
    if lh is None:
        return None
    start = datetime.combine(t.date(), lh, tzinfo=ET)
    if t >= start:
        return None
    return int((start - t) / timedelta(minutes=1))


def latest_bar_date(now: datetime | None = None) -> tuple[date, bool]:
    """11 Dec 2026 (freshness audit): the newest daily bar a source can have right now, and whether it is still forming.
    In the session (09:30 to the close, ET) that is today's partial bar; after the close today's finished bar; before
    the open, on a weekend or a holiday the last finished session. Daily data older than this is behind."""
    t = now_et(now)
    d = t.date()
    if nyse.is_trading_day(d) and t.time() >= RTH_OPEN:
        c = nyse.close_time(d)
        return d, bool(c and t.time() < c)
    return nyse.last_completed_session(t), False


def sessions_behind(as_of: date | str | None, now: datetime | None = None) -> int | None:
    """Finished sessions between a daily as-of date and the last completed session (0 = current). A partial bar for
    today counts as current; None when the date is unknown."""
    if as_of is None:
        return None
    d = date.fromisoformat(str(as_of)[:10]) if not isinstance(as_of, date) else as_of
    last = nyse.last_completed_session(now_et(now))
    return nyse.trading_days_between(d, last)


def reading_old(ts: str | datetime | None, max_age: timedelta, now: datetime | None = None, before_close: timedelta = timedelta(0)) -> str | None:
    """Why something read from TWS is too old to act on, or None: older than `max_age` in the session, from before the last
    close out of hours (nothing trades after it; `before_close` lets one taken just before it stand). The words finish a sentence like "the reading ..."."""
    try:
        got = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return "has no time on it"
    t = now_et(now)
    got = got if got.tzinfo else got.replace(tzinfo=ET)
    if nyse.is_rth(t):
        return f"is {(t - got) / timedelta(minutes=1):.0f} minutes old" if t - got > max_age else None
    last = nyse.session_close(nyse.last_completed_session(t))
    return "is from before the last close" if last and got < last - before_close else None


def et_and_melbourne(ts: str | datetime | None) -> dict | None:
    """One timestamp as ET and Melbourne words for the Data sources panel: {'et': 'Thu 10 Dec 16:05 ET',
    'mel': 'Fri 11 Dec 08:05 MEL', 'iso': ...}. None when there is no time."""
    if not ts:
        return None
    t = datetime.fromisoformat(ts) if isinstance(ts, str) else ts
    if t.tzinfo is None:
        t = t.replace(tzinfo=ET)
    e, m = t.astimezone(ET), t.astimezone(MELBOURNE)
    return {"iso": e.isoformat(timespec="seconds"), "et": f"{e:%a} {e.day} {e:%b %H:%M} ET", "mel": f"{m:%a} {m.day} {m:%b %H:%M} MEL"}


def chain_age(ts: str | None, now: datetime) -> dict:
    """Stale = fetched before the current (or last) session opened. A stale or missing chain is shown but not rated:
    no score, no 'gates pass', no pick."""
    if not ts:
        return {"stale": True, "why": "no chain fetched", "short": "no chain"}
    try:
        t = datetime.fromisoformat(ts)
    except ValueError:
        return {"stale": True, "why": "chain time unreadable", "short": "chain time unreadable"}
    d = us_date(now)
    if session_phase(now) in ("closed", "pre"):  # before today's open, the last session's chain is current
        d -= timedelta(days=1)
        while not is_trading_day(d):
            d -= timedelta(days=1)
    t_d = (t.astimezone(ET) if t.tzinfo else t).date()
    return {"stale": t_d < d, "why": f"chain fetched {t_d.isoformat()} ({ts[11:16]} ET), before the {d.isoformat()} session"
            if t_d < d else None, "short": f"chain from {t_d:%d %b}" if t_d < d else None}


QUOTE_MAX_MIN = 30.0   # SPX / RUT / FLY option quotes older than this in the session are old, on every screen


def quote_age(ts: str | None, now: datetime, max_min: float = QUOTE_MAX_MIN) -> dict:
    """THE age rule for the option quotes a new index trade is priced on (23 Dec 2026). Before it, Check stopped entries
    after 30 minutes, Index called the same quotes LIVE all session and Stage took them for 60. Same shape as `chain_age`:
    old when read before the session or while the market was closed, or, while index options trade (to 16:15), more than `max_min` minutes ago. The text
    gives the time, not the age, because it is kept with the decision snapshot."""
    out = chain_age(ts, now)
    if out["stale"]:
        return out
    t = datetime.fromisoformat(ts)
    t = t if t.tzinfo else t.replace(tzinfo=ET)
    if not nyse.is_rth(t, index_options=True):      # BUG-241: a Saturday reading passed as Thursday's session
        return {"stale": True, "why": f"quotes read on {t.astimezone(ET):%a} at {t.astimezone(ET):%H:%M} ET, with the market closed: too wide to price a trade on. Refresh once it is open", "short": "quotes read with the market closed"}
    if not nyse.is_rth(now, index_options=True):
        return out
    if now_et(now) - t <= timedelta(minutes=max_min):
        return out
    at = f"{t.astimezone(ET):%H:%M} ET"
    return {"stale": True, "why": f"quotes read at {at}, more than {max_min:g} minutes ago: press Refresh", "short": f"quotes are from {at}"}
