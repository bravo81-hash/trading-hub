"""Settlement prints for expired legs that ONE hasn't settled yet.  (A5)

# from: TWS Matcher market_metrics.py (settlement part only). Changes: async
# ib_async calls, the cache lives in SQLite (table settlement_prints) instead of
# settlement_cache.json, and "today" is the US trading date (clock.us_date),
# not date.today().

What an expired option settles against. AM-settled index options settle on a
Special Opening Quotation built from the constituents' opening prints
(SPX -> SET, RUT -> RLS, VIX -> VRO). That number is on its own ticker, not the
chain, and it is NOT the index's own open; the open is the closest proxy IBKR
gives, so it is labelled approximate. Everything else (the weeklies this book
trades, and ETF options) settles against the 4pm close, which the daily bar is.
"""
from __future__ import annotations

import json
import logging
import math
import sqlite3
import threading
import time
from collections import defaultdict
from datetime import date
from typing import Any

from trading_hub.core import clock
from trading_hub.core.tws import answer

log = logging.getLogger(__name__)

# Cash-settled, European index options: never assigned early, never become stock.
CASH_SETTLED_ROOTS = {"SPX", "SPXW", "RUT", "RUTW", "NDX", "NDXP", "XSP",
                      "VIX", "VIXW", "DJX", "MXEA", "MXEF"}
AM_SETTLED_ROOTS = {"SPX", "RUT", "NDX", "DJX", "MXEA", "MXEF", "VIX", "VIXW"}
INDEX_EXCHANGE = {"SPX": "CBOE", "RUT": "RUSSELL", "NDX": "NASDAQ",
                  "VIX": "CBOE", "DJX": "CBOE", "XSP": "CBOE"}

# Today's "close" is only the last trade so far, so it is never cached for good.
# IB paces historical data, so hold it in memory for a few minutes.
PROVISIONAL_TTL = 300
_provisional: dict = {}
DBL_MAX = 1.7976931348623157e308


def settlement_basis(trading_class, underlying=None) -> str:
    """Which daily-bar field settled this option: 'open' (AM/SOQ) or 'close'.

    The trading class decides on its own (RUTW is a PM weekly even though RUT
    monthlies settle AM); the underlying is used only when there is no class.
    """
    root = str(trading_class or underlying or "").upper()
    return "open" if root in AM_SETTLED_ROOTS else "close"


def is_cash_settled(trading_class, underlying=None) -> bool:
    """Cash-settled legs vanish into a cash debit; the rest deliver shares."""
    return any(r and str(r).upper() in CASH_SETTLED_ROOTS for r in (trading_class, underlying))


def _num(x) -> float | None:
    """IBKR uses DBL_MAX (and NaN) for 'not set'. Return a real float or None."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v) or abs(v) >= DBL_MAX / 10:
        return None
    return v


def _bar_day(bar) -> str | None:
    d = getattr(bar, "date", None)
    if hasattr(d, "strftime"):
        return d.strftime("%Y%m%d")
    s = str(d or "").strip()[:10].replace("-", "")
    return s if len(s) == 8 and s.isdigit() else None


def duration_for(oldest: str, today: date | None = None) -> str:
    """Just enough daily history to cover the oldest date asked for."""
    today = today or clock.us_date()
    try:
        days = (today - date(int(oldest[:4]), int(oldest[4:6]), int(oldest[6:8]))).days
    except (TypeError, ValueError, IndexError):
        days = 10
    return f"{max(10, days + 6)} D" if days <= 350 else "2 Y"


def pick_print(bars: list, expiries: set[str], today: str) -> dict:
    """Map each expiry to the last daily bar at or before it.

    An AM-settled monthly can carry the Saturday in its OSI symbol and a holiday
    moves the print, so settle on the last session at or before the date.
    """
    series = sorted(((d, b) for d, b in ((_bar_day(b), b) for b in bars) if d), key=lambda x: x[0])
    out = {}
    for exp in expiries:
        usable = [(d, b) for d, b in series if d <= exp]
        if not usable:
            continue
        day, bar = usable[-1]
        out[exp] = {"open": _num(bar.open), "high": _num(bar.high), "low": _num(bar.low),
                    "close": _num(bar.close), "bar_date": day, "provisional": day >= today}
    return out


class PrintCache:
    """Past sessions' prints never change, so they are kept for good in SQLite."""

    def __init__(self, con: sqlite3.Connection, lock: threading.RLock):
        self.con, self.lock = con, lock

    def get(self, sym: str, exp: str) -> dict | None:
        with self.lock:
            row = self.con.execute("SELECT data FROM settlement_prints WHERE symbol=? AND expiry=?",
                                   (sym, exp)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, sym: str, exp: str, rec: dict) -> None:
        with self.lock:
            self.con.execute("INSERT OR REPLACE INTO settlement_prints(symbol, expiry, data) VALUES (?,?,?)",
                             (sym, exp, json.dumps(rec)))
            self.con.commit()


async def collect_settlement_closes(ib: Any, wants, cache: PrintCache | None = None) -> dict:
    """Daily OHLC for each (underlying, expiry) an expired leg needs pricing on.

    Returns ``{(SYMBOL, 'YYYYMMDD'): {open, high, low, close, bar_date, provisional}}``.
    One historical request per symbol covers every date asked of it. Index
    contracts need their own exchange (RUT -> RUSSELL). A symbol that fails is
    absent from the result, and every caller falls back to the worthless case.
    """
    from ib_async import Index, Stock

    wants = {(str(sym).upper(), str(exp)) for sym, exp in wants if sym and exp}
    if not wants:
        return {}
    today = clock.us_date().strftime("%Y%m%d")
    out: dict = {}
    pending = defaultdict(set)
    now = time.time()
    for sym, exp in wants:
        hit = cache.get(sym, exp) if cache else None
        if hit:
            out[(sym, exp)] = hit
            continue
        fresh = _provisional.get((sym, exp))
        if fresh and now - fresh[0] < PROVISIONAL_TTL:
            out[(sym, exp)] = fresh[1]
            continue
        pending[sym].add(exp)

    for sym, expiries in pending.items():
        try:
            contract = (Index(sym, INDEX_EXCHANGE[sym], "USD") if sym in INDEX_EXCHANGE
                        else Stock(sym, "SMART", "USD"))
            details = await answer(ib.reqContractDetailsAsync(contract), sym)
            if not details:
                continue
            bars = await ib.reqHistoricalDataAsync(details[0].contract, "", duration_for(min(expiries)),
                                                   "1 day", "TRADES", True, 1)
        except Exception as exc:  # a missing print must never take the cycle down
            log.warning("settlement print for %s failed: %s", sym, exc)
            continue
        for exp, rec in pick_print(bars or [], expiries, today).items():
            out[(sym, exp)] = rec
            if rec["provisional"]:
                _provisional[(sym, exp)] = (now, rec)
            elif cache:
                cache.put(sym, exp, rec)
    return out
