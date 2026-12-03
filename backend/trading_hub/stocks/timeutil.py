"""US market clock helpers for the Stocks tab, on top of `core.clock` / `core.calendar`.

Ported from PV `scanner/timeutil.py`. Same API, but "now" comes from `core.clock.now_et`
(aware ET) and the holiday / early-close calendar is the shared NYSE one (P1, N5).
"""

from __future__ import annotations

from datetime import datetime, time

from trading_hub.core import clock

ET = clock.ET
MEL = clock.MELBOURNE

# Typical cumulative share of a US stock's daily volume by ET clock time
# (U-shaped intraday profile: heavy open, quiet midday, heavy close).
_CUM_PROFILE = [
    (time(9, 30), 0.00), (time(10, 0), 0.13), (time(10, 30), 0.21), (time(11, 0), 0.28),
    (time(11, 30), 0.34), (time(12, 0), 0.39), (time(12, 30), 0.44), (time(13, 0), 0.48),
    (time(13, 30), 0.53), (time(14, 0), 0.58), (time(14, 30), 0.63), (time(15, 0), 0.70),
    (time(15, 30), 0.79), (time(16, 0), 1.00),
]


# from: pv scanner/timeutil.py:21
def now_et(now: datetime | None = None) -> datetime:
    return clock.now_et(now)


# from: pv scanner/timeutil.py:25
def both_zones(dt: datetime | None = None) -> str:
    """'14:42 ET · 06:42 Melbourne (Mon 23 Nov)'"""
    dt = now_et(dt)
    m = dt.astimezone(MEL)
    return f"{dt:%a %d %b %H:%M} ET · {m:%a %d %b %H:%M} Melbourne"


# from: pv scanner/timeutil.py:32
def session_close(day) -> time:
    """v2.4.3: NYSE close (ET) for that date: 13:00 on early-close days, else 16:00 (lazy import: calendar imports us)."""
    from .weekly import close_time
    return close_time(day)


# from: pv scanner/timeutil.py:38
def is_trading_day(day) -> bool:
    import pandas as pd
    return clock.is_trading_day(pd.Timestamp(day).date())


# from: pv scanner/timeutil.py:45
def is_session_open(now: datetime | None = None) -> bool:
    """09:30 to the day's real close (13:00 ET on early-close days, v2.4.3), NYSE trading days only."""
    n = now_et(now)
    if n.weekday() >= 5 or not is_trading_day(n.date()):
        return False
    return time(9, 30) <= n.time() < session_close(n.date())


# from: pv scanner/timeutil.py:53
def session_fraction(now: datetime | None = None) -> float:
    """Share of a normal day's volume already traded (1.0 outside hours). On an early-close day the elapsed share of
    the shortened session is mapped onto the normal intraday profile (v2.4.3)."""
    n = now_et(now)
    if not is_session_open(n):
        return 1.0
    close = session_close(n.date())
    mins = (n.hour * 60 + n.minute) - 570
    length = close.hour * 60 + close.minute - 570
    m = 570 + mins * 390 / length                     # minutes since midnight on the normal 09:30-16:00 clock
    for (t0, f0), (t1, f1) in zip(_CUM_PROFILE, _CUM_PROFILE[1:]):
        s0 = t0.hour * 60 + t0.minute
        s1 = t1.hour * 60 + t1.minute
        if s0 <= m < s1:
            return max(0.05, f0 + (f1 - f0) * (m - s0) / (s1 - s0))
    return 1.0


# from: pv scanner/timeutil.py:72
def scan_window_note(now: datetime | None = None) -> str:
    n = now_et(now)
    if n.weekday() >= 5:
        return "Weekend: the scan uses Friday's completed bars."
    if n.time() < time(9, 30):
        return "Pre-market: the scan uses the last completed session."
    close = session_close(n.date())
    if not is_trading_day(n.date()):
        return "Market holiday: the scan uses the last completed session."
    if n.time() >= close:
        return "After the close: today's bars are complete." + (" (Early close, 13:00 ET.)" if close.hour == 13 else "")
    if close.hour == 13:
        return "Early-close day (13:00 ET = 05:00 Melbourne): today's bar is still forming; volume is projected to a full day."
    if n.time() >= time(14, 30):
        return "Late session (14:30-16:00 ET / 06:30-08:00 Melbourne): today's bar is nearly done; volume is projected to a full day."
    return "Intraday: today's bar is still forming; volume is projected to a full day, so treat signals as provisional."
