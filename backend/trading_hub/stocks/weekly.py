"""Calendar-week resampler for the PV scan (ported from PV `scanner/calendar.py`).

`to_weekly` is ported from Claude's app with two fixes:
  * pandas 3 TypeError: Yahoo volume arrives as int64, and writing a pro-rated
    float back into an int column raises on pandas 3. Volume is cast to float first.
  * Holiday weeks: Claude's version treated any week whose last bar fell before
    Friday as "in progress" (so Thanksgiving / Good Friday weeks were flagged
    partial and their volume pro-rated forever). Here a week is partial only if
    the clock says it has not finished yet, and pro-rating uses the number of
    NYSE sessions that week actually has.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from trading_hub.core import calendar as nyse

from .timeutil import now_et

_HOL_CACHE: dict[tuple[int, int], set] = {}


# from: pv scanner/calendar.py:40
def holidays(start: str = "2010-01-01", end: str = "2032-12-31") -> set:
    """NYSE full-day closures as normalised Timestamps (PV API), from the shared `core.calendar` (N5).

    PV built this from pandas' holiday rules; the shared calendar adds the one-off closures
    (9/11, Sandy, state funerals), so a few historic dates differ from PV by design.
    """
    key = (pd.Timestamp(start).year, pd.Timestamp(end).year)
    if key not in _HOL_CACHE:
        out = set()
        for y in range(key[0], key[1] + 1):
            out |= {pd.Timestamp(d) for d in nyse.holidays(y)}
        _HOL_CACHE[key] = out
    return _HOL_CACHE[key]


# from: pv scanner/calendar.py:49
def early_closes(year: int) -> set:
    """NYSE 13:00 ET early closes for `year` (shared calendar)."""
    return {pd.Timestamp(d) for d in nyse.early_closes(year)}


# from: pv scanner/calendar.py:65
def close_time(day) -> "time":
    """NYSE closing time (ET) on `day`: 13:00 on early-close days, else 16:00 (PV: 16:00 on closed days too)."""
    from datetime import time as _time
    ts = pd.Timestamp(day).normalize()
    return _time(13, 0) if nyse.is_early_close(ts.date()) else _time(16, 0)


# from: pv scanner/calendar.py:72
def sessions_in_week(week_end: pd.Timestamp) -> int:
    """NYSE sessions in the Mon-Fri week ending on `week_end` (a Friday label)."""
    days = pd.bdate_range(end=pd.Timestamp(week_end).normalize(), periods=5)
    hol = holidays()
    return int(sum(1 for d in days if d not in hol))


# from: pv scanner/calendar.py:79
def is_last_session_of_week(dates: pd.DatetimeIndex) -> "np.ndarray":
    """Per date: is it the final NYSE session of its calendar week? Calendar-based, so causal."""
    import numpy as np
    hol = holidays()
    out = np.zeros(len(dates), dtype=bool)
    cache: dict = {}
    for k, d in enumerate(pd.DatetimeIndex(dates).normalize()):
        fri = d + pd.offsets.Week(weekday=4) if d.weekday() != 4 else d
        if fri not in cache:
            days = [x for x in pd.bdate_range(end=fri, periods=5) if x not in hol]
            cache[fri] = days[-1] if days else fri
        out[k] = d == cache[fri]
    return out


# from: pv scanner/calendar.py:94
def week_is_finished(week_end: pd.Timestamp, now: datetime | None = None) -> bool:
    """True once the last session of that week has closed (16:00 ET, or 13:00 on an early-close day: v2.4.3)."""
    n = now_et(now)
    today = pd.Timestamp(n.date())
    days = [d for d in pd.bdate_range(end=pd.Timestamp(week_end).normalize(), periods=5) if d not in holidays()]
    if not days:
        return True
    last_session = days[-1]
    if today > last_session:
        return True
    if today == last_session:
        return n.time() >= close_time(last_session)
    return False


# from: pv scanner/calendar.py:109
def to_weekly(daily: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Daily OHLCV -> calendar weeks ending Friday.

    The current, unfinished week gets its volume pro-rated to the week's real
    session count so the weekly volume ratio is comparable. Completed short
    (holiday) weeks are left alone and not flagged partial.
    """
    d = daily[["Open", "High", "Low", "Close", "Volume"]].copy()
    d["Volume"] = d["Volume"].astype(float)          # pandas-3 fix
    g = d.resample("W-FRI")
    w = pd.DataFrame({
        "Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(),
        "Close": g["Close"].last(), "Volume": g["Volume"].sum(), "ndays": g["Close"].count(),
    }).dropna(subset=["Close"])
    w = w[w["ndays"] > 0].copy()
    w["Volume"] = w["Volume"].astype(float)
    w["partial"] = False
    if len(w):
        last = w.index[-1]
        if not week_is_finished(last, now):
            n = int(w.at[last, "ndays"])
            full = max(n, sessions_in_week(last))
            if n < full:
                w.at[last, "Volume"] = float(w.at[last, "Volume"]) * full / n
            w.at[last, "partial"] = True
    return w
