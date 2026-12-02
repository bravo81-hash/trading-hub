"""The A14 rule page (approved 2026-11-02) as the Journal scores it: the constants and checks of OD desk/a14rules.py
that read fills only. The scanner side (next id, strikes, lots) is C5's. Information only.
"""
from __future__ import annotations

import datetime as dt

from trading_hub.core import clock

FROM = "2026-11-02"  # nothing before this is scored on these rules
TARGET = 7.0  # % of margin: the Trade plan's close, whatever the entry DTE
STOP_NAV = 1.5  # % of NAV lost at the card's stop, at Full size
ENTRY_DTE, DTE_LO, DTE_HI = 49, 42, 56
TIME_BEFORE = 2  # the card's time stop for ids entered before FROM
CAP = 4  # open ids per ticker and account
WINDOWS = (0, 2, 4)  # adjustments before DELTA_FROM: Monday, Wednesday, Friday, US dates
DELTA_BAND, DELTA_FROM = 3.0, "2026-11-12"
ENTRY_DAY = 4  # Friday
MID_SIZES, MID_FROM = ("Full size", "Three-quarter size"), "2026-11-12"
TILT_SD, TILT_LINE = 0.2, 1.0
WEEK_TARGET, TARGET_WEEKS = 1.0, 13


# from: OD desk/a14rules.py:55 (_shut; NYSE full-day closures from core/clock instead of accounts.US_HOLIDAYS)
def _shut(d):
    return d.weekday() < 5 and not clock.is_trading_day(d)


# from: OD desk/a14rules.py:42 (rule)
def rule(stop=20, time_dte=7, cap=None):
    """The rule page as data, for the pages that print it."""
    return {"from": FROM, "target": TARGET, "stop_nav": STOP_NAV, "stop": stop, "worst_nav": round(100 * STOP_NAV / stop, 2), "entry_dte": ENTRY_DTE,
            "dte_lo": DTE_LO, "dte_hi": DTE_HI, "time_dte": time_dte, "cap": CAP if cap is None else cap, "delta_band": DELTA_BAND, "delta_from": DELTA_FROM,
            "mid_sizes": list(MID_SIZES), "mid_from": MID_FROM, "entry_day": ENTRY_DAY, "tilt_sd": TILT_SD, "tilt_line": TILT_LINE,
            "week_target": WEEK_TARGET, "target_weeks": TARGET_WEEKS}


# from: OD desk/a14rules.py:50 (tilt)
def tilt(vs20):
    """Shift of the tent in sd units: up with the index over 1% above its 20-day average, down over 1% below, else centred."""
    return 0.0 if vs20 is None or abs(vs20) <= TILT_LINE else TILT_SD if vs20 > 0 else -TILT_SD


# from: OD desk/a14rules.py:59 (weekly)
def weekly(d):
    """A week's own expiry: the Friday, or the Thursday when that Friday is a market holiday (Christmas week, Good Friday)."""
    return d.weekday() == 4 or (d.weekday() == 3 and _shut(d + dt.timedelta(days=1)))


# from: OD desk/a14rules.py:64 (entry_day)
def entry_day(d):
    """The rule's entry day in d's week: the Friday, or the Thursday when the market is shut on the Friday."""
    return weekly(d) and not _shut(d)


# from: OD desk/a14rules.py:69 (entry_next)
def entry_next(d):
    """The next entry day on or after d."""
    while not entry_day(d):
        d += dt.timedelta(days=1)
    return d


# from: OD desk/a14rules.py:76 (session)
def session(d):
    """A US trading day."""
    return d.weekday() < 5 and not _shut(d)


# from: OD desk/a14rules.py:81 (week_of)
def week_of(d):
    """The Monday of d's week: the rule opens one id per ticker in each."""
    return d - dt.timedelta(days=d.weekday())


# from: OD desk/a14rules.py:264 (score_fields)
def score_fields(rows, pos, size_on=None):
    """On each A14 position, what its fills alone can't say: how many ids it joined, and its adjustments outside the windows."""
    mine = [r for r in rows if r["strategy"] == "A14"]
    for r in mine:
        r["size_then"] = (size_on(r["entry_us"], f"A14 {r['ticker']}") if size_on else None) if r.get("entry_us") else None
        r["ladder_n"] = sum(1 for x in mine if x["acct"] == r["acct"] and x["ticker"] == r["ticker"] and x["entry"] <= r["entry"] and (x["close"] is None or x["close"] > r["entry"]))
        ev = []
        for k in r["keys"]:
            p = pos.get(k)
            if p:
                ev += p["events"][1:-1] if p["flat"] else p["events"][1:]
        us = lambda e: e - dt.timedelta(hours=14)  # noqa: E731
        r["off_window"] = sum(1 for e in ev if us(e).date().isoformat() < DELTA_FROM and us(e).weekday() not in WINDOWS)  # the delta rule can't be read from fills
        wk = week_of(dt.date.fromisoformat(r["entry_us"])) if r.get("entry_us") else None
        r["week_n"] = None if wk is None else sum(1 for x in mine if x["acct"] == r["acct"] and x["ticker"] == r["ticker"] and x.get("entry_us") and x["entry"] <= r["entry"]
                                                  and week_of(dt.date.fromisoformat(x["entry_us"])) == wk)


# from: OD desk/a14rules.py:283 (checks)
def checks(r, entered, cap_on=None):
    """The rule page as Journal checks, each [id, passed, live]. Older ids are scored only in hindsight."""
    live, out = entered >= FROM, []
    if r.get("plan_pct") is not None:
        out.append(["a14size", r["plan_pct"] <= STOP_NAV, live])
    if r.get("lots0") is not None:
        out.append(["a14add", r["lots_peak"] <= r["lots0"], live])
    if r.get("dte0") is not None:
        out.append(["a14dte", DTE_LO <= r["dte0"] <= DTE_HI, live])
    d = dt.date.fromisoformat(entered)
    if entry_day(d) or entered < MID_FROM:
        out.append(["a14day", entry_day(d), live])
    elif r.get("size_then") is not None:  # midweek: the bar's size for the ticker that session, kept by desk/process.py
        out.append(["a14day", r["size_then"] in MID_SIZES, live])
    if r.get("week_n") is not None:
        out.append(["a14week", r["week_n"] <= 1, entered >= MID_FROM])
    if r.get("ladder_n") is not None:
        cap = cap_on("ids:A14", entered) if cap_on else None  # the id cap in force the day it was entered: a later change never marks it down
        out.append(["a14cap", r["ladder_n"] <= (CAP if cap is None else int(cap)), live])
    if r.get("off_window") is not None:
        out.append(["a14window", r["off_window"] == 0, live and entered < DELTA_FROM])  # after it the delta band gates, which fills can't show
    return out
