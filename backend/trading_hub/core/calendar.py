"""NYSE trading calendar (N5): holidays, 13:00 ET early closes, sessions, trading-day counting.

One copy for the whole app (docs/PROPOSALS.md part 2: "PV's holiday/early-close calendar as the base").
Standard library only, so it needs no pandas.

Reconciled against the four old apps:
- PV `scanner/calendar.py` is the base: rule-based holidays (pandas `nearest_workday` observance,
  New Year's Day on a Saturday not observed on the Friday) and its early-close rule.
- OD `desk/accounts.py:237` hard-codes a `US_HOLIDAYS` set for late 2025-2027 and has no early
  closes; every date in it matches these rules (test_calendar.py checks this).
- FLY `market.py` has no holiday calendar (expiry dates only); its `third_friday` is ported here.
- TM `dashboard.py:75` `is_rth` ignores holidays and early closes (weekday 09:30-16:15 only).
Deviation from all four: the unscheduled NYSE closures in `SPECIAL_CLOSURES` (validated against
NYSE notices; none of the old apps had them).

All dates are US Eastern trading dates; all datetimes must be timezone-aware.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

RTH_OPEN = time(9, 30)
RTH_CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)
PRE_OPEN = time(4, 0)     # extended-hours quotes start (OD heads.session)
POST_CLOSE = time(20, 0)  # extended-hours quotes end
INDEX_OPTIONS_EXTRA = timedelta(minutes=15)  # SPX/RUT options trade to 16:15 (13:15 on early closes)

JUNETEENTH_FROM = 2022

# Unscheduled full-day closures (NYSE notices). Not rule-based, so not in PV/OD.
# Pre-2012 dates matter for D2/D3 (sessions since 1990) and I3 (replays since 2009).
SPECIAL_CLOSURES = frozenset({
    date(1994, 4, 27),                       # National Day of Mourning, President Nixon
    date(2001, 9, 11), date(2001, 9, 12), date(2001, 9, 13), date(2001, 9, 14),  # September 11
    date(2004, 6, 11),                       # National Day of Mourning, President Reagan
    date(2007, 1, 2),                        # National Day of Mourning, President Ford
    date(2012, 10, 29), date(2012, 10, 30),  # Hurricane Sandy
    date(2018, 12, 5),                       # National Day of Mourning, President G.H.W. Bush
    date(2025, 1, 9),                        # National Day of Mourning, President Carter
})


def _aware_et(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(ET)
    if now.tzinfo is None:
        raise ValueError("naive datetime: pass a timezone-aware datetime")
    return now.astimezone(ET)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _nearest_workday(d: date) -> date:
    """pandas `nearest_workday`: Saturday -> Friday, Sunday -> Monday."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def easter(year: int) -> date:
    """Western Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


# from: PV scanner/calendar.py:26 (NYSEHolidays rules) and :40 (holidays, no Sat-New-Year observance)
@lru_cache(maxsize=None)
def holidays(year: int) -> frozenset[date]:
    """NYSE full-day closures in `year` (rules plus SPECIAL_CLOSURES)."""
    out = {
        _nth_weekday(year, 1, 0, 3),                # Martin Luther King Jr. Day
        _nth_weekday(year, 2, 0, 3),                # Washington's Birthday
        easter(year) - timedelta(days=2),           # Good Friday
        _last_weekday(year, 5, 0),                  # Memorial Day
        _nearest_workday(date(year, 7, 4)),         # Independence Day
        _nth_weekday(year, 9, 0, 1),                # Labor Day
        _nth_weekday(year, 11, 3, 4),               # Thanksgiving
        _nearest_workday(date(year, 12, 25)),       # Christmas
    }
    new_year = _nearest_workday(date(year, 1, 1))
    if new_year.year == year:  # Jan 1 on a Saturday is not observed on Fri 31 Dec (PV :44)
        out.add(new_year)
    if year >= JUNETEENTH_FROM:
        out.add(_nearest_workday(date(year, 6, 19)))
    out |= {d for d in SPECIAL_CLOSURES if d.year == year}
    return frozenset(out)


def is_holiday(d: date) -> bool:
    return d in holidays(d.year)


def is_trading_day(d: date) -> bool:
    """Mon-Fri and not an NYSE holiday."""
    # from: PV scanner/timeutil.py:38
    return d.weekday() < 5 and not is_holiday(d)


# from: PV scanner/calendar.py:49
@lru_cache(maxsize=None)
def early_closes(year: int) -> frozenset[date]:
    """13:00 ET closes: day after Thanksgiving, Christmas Eve on Mon-Thu, July 3 on Mon-Thu (trading days only)."""
    cands = [_nth_weekday(year, 11, 3, 4) + timedelta(days=1)]
    for m, dd in ((12, 24), (7, 3)):
        t = date(year, m, dd)
        if t.weekday() <= 3:
            cands.append(t)
    return frozenset(c for c in cands if is_trading_day(c))


def is_early_close(d: date) -> bool:
    return d in early_closes(d.year)


# from: PV scanner/calendar.py:65
def close_time(d: date) -> time | None:
    """Regular-session close in ET: 13:00 on early-close days, 16:00 otherwise, None when closed."""
    if not is_trading_day(d):
        return None
    return EARLY_CLOSE if is_early_close(d) else RTH_CLOSE


def session_open(d: date) -> datetime | None:
    """09:30 ET on `d` as an aware datetime, or None when the market is shut."""
    return datetime.combine(d, RTH_OPEN, tzinfo=ET) if is_trading_day(d) else None


def session_close(d: date, index_options: bool = False) -> datetime | None:
    """The day's close as an aware ET datetime (index options: +15 min), or None when shut."""
    c = close_time(d)
    if c is None:
        return None
    out = datetime.combine(d, c, tzinfo=ET)
    return out + INDEX_OPTIONS_EXTRA if index_options else out


def market_state(now: datetime | None = None) -> str:
    """'closed', 'pre' (04:00-09:30), 'rth' (09:30-close), 'post' (close-20:00) for US equities.

    OD `heads.session` (desk/heads.py:375) calls everything outside pre/regular 'post'; here
    weekends, holidays and 20:00-04:00 are 'closed', and the close follows early closes.
    """
    t = _aware_et(now)
    d = t.date()
    if not is_trading_day(d):
        return "closed"
    clock = t.time()
    close = close_time(d)
    if clock < PRE_OPEN:
        return "closed"
    if clock < RTH_OPEN:
        return "pre"
    if clock < close:
        return "rth"
    if clock < POST_CLOSE:
        return "post"
    return "closed"


# from: TM dashboard.py:75 (is_rth), OD desk/updater.py:44 (us_open), PV scanner/timeutil.py:45 (is_session_open)
def is_rth(now: datetime | None = None, index_options: bool = False) -> bool:
    """Regular trading hours on an NYSE trading day: [09:30, close).

    index_options=True extends to 16:15 (13:15 on early closes), as TM and OD did; they ignored
    early closes (and TM holidays) and TM's end was inclusive. PV's equity version is the default.
    """
    t = _aware_et(now)
    op = session_open(t.date())
    if op is None:
        return False
    return op <= t < session_close(t.date(), index_options=index_options)


def next_trading_day(d: date) -> date:
    d += timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def previous_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def trading_days_between(start: date, end: date) -> int:
    """Trading days in (start, end]: 0 when end <= start. Fri -> next Mon = 1."""
    if end <= start:
        return 0
    n, d = 0, start
    while d < end:
        d += timedelta(days=1)
        n += is_trading_day(d)
    return n


def trading_days(start: date, end: date) -> list[date]:
    """Trading days in [start, end]."""
    out, d = [], start
    while d <= end:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def add_trading_days(d: date, n: int) -> date:
    """The trading day n sessions after (n > 0) or before (n < 0) `d`."""
    step = next_trading_day if n >= 0 else previous_trading_day
    for _ in range(abs(n)):
        d = step(d)
    return d


# from: PV scanner/calendar.py:72
def sessions_in_week(week_end: date) -> int:
    """NYSE sessions in the Mon-Fri week that contains `week_end`."""
    monday = week_end - timedelta(days=week_end.weekday())
    return sum(is_trading_day(monday + timedelta(days=i)) for i in range(5))


# from: OD desk/heads.py:433 (last_session); PV scanner/calendar.py:94 uses the real close time
def last_completed_session(now: datetime | None = None) -> date:
    """The most recent trading day whose close (13:00 on early closes, else 16:00 ET) has passed.

    OD used 16:00 on every day; PV's early-close-aware close is used here.
    """
    t = _aware_et(now)
    d = t.date()
    c = close_time(d)
    if c is not None and t.time() >= c:
        return d
    return previous_trading_day(d)


# from: OD desk/risk.py:418
def next_open(now: datetime | None = None) -> datetime:
    """The next 09:30 ET on a trading day strictly after `now` (when an overnight gap is priced)."""
    t = _aware_et(now)
    d = t.date()
    while True:
        op = session_open(d)
        if op is not None and op > t:
            return op
        d += timedelta(days=1)


# from: OD desk/heads.py:283
def window_end(now: datetime, hours: float) -> datetime:
    """`hours` of trading-day time from `now`: weekends and holidays don't use the window up."""
    t, left = _aware_et(now), hours * 3600
    while True:
        midnight = datetime.combine(t.date() + timedelta(days=1), time(0), tzinfo=ET)
        span = (midnight - t).total_seconds()
        if is_trading_day(t.date()):
            if span >= left:
                return t + timedelta(seconds=left)
            left -= span
        t = midnight


# from: FLY market.py:173
def third_friday(year: int, month: int) -> date:
    """Third Friday of the month (standard monthly expiry date)."""
    return _nth_weekday(year, month, 4, 3)


def monthly_settlement(year: int, month: int) -> date:
    """Settlement date of the standard monthly: the third Friday, or the trading day before it when that Friday is a
    market holiday (June 2027: Thursday the 17th, because Juneteenth is observed on the 18th)."""
    tf = third_friday(year, month)
    return tf if is_trading_day(tf) else previous_trading_day(tf)


def settle_date(d: date) -> date:
    """The settlement date behind any date an AM-settled index monthly is listed under. TWS uses its last trading day
    (the session before it settles: a Thursday, or Wednesday 16 June 2027), ONE's OSI symbols can use the Saturday, and
    the third Friday itself may be a holiday. Any other date is returned unchanged."""
    s, tf = monthly_settlement(d.year, d.month), third_friday(d.year, d.month)
    return s if d in (previous_trading_day(s), tf, tf + timedelta(days=1)) else d


# from: OD desk/a14rules.py:59 (weekly)
def is_weekly_expiry(d: date) -> bool:
    """A week's own expiry: the Friday, or the Thursday when that Friday is a market holiday."""
    return d.weekday() == 4 or (d.weekday() == 3 and is_holiday(d + timedelta(days=1)))


def expiry_datetime(d: date, am_settled: bool = False) -> datetime:
    """When an option expiring on `d` stops accruing time value, as an aware ET datetime.

    AM-settled monthlies settle at the 09:30 open; PM-settled options at the close (13:00 on an
    early-close day). OD `desk/risk.py:687` hard-coded a -04:00 offset, one hour off under EST.
    """
    if am_settled:
        return datetime.combine(d, RTH_OPEN, tzinfo=ET)
    return datetime.combine(d, close_time(d) or RTH_CLOSE, tzinfo=ET)
