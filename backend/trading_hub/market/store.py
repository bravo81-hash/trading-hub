"""Market tables in the one SQLite file, and pandas views of them.

Same shapes as OD's desk.db (desk/db.py:9) so ported code reads the same rows:
index_daily (CBOE closes, IBKR spot / IV30, computed breadth), bars_daily (yfinance OHLCV,
`SYM|adj` for the dividend-adjusted copy), the surface recorder's snaps / quotes /
expiry_summary / tenor_daily, and a small key-value table for caches and timestamps.
"""
from __future__ import annotations

import json
import logging
import math
import sqlite3
import threading
from collections.abc import Iterable, Sequence
from datetime import date

import pandas as pd

from trading_hub.core import bars, clock, db

# from: OD desk/db.py:9 (schema), market.py:59 (bars_daily)
db.migration("market:1", """
CREATE TABLE IF NOT EXISTS index_daily (symbol TEXT, date TEXT, close REAL, PRIMARY KEY (symbol, date));
CREATE TABLE IF NOT EXISTS bars_daily (symbol TEXT, date TEXT, o REAL, h REAL, l REAL, c REAL, v REAL, PRIMARY KEY (symbol, date));
CREATE TABLE IF NOT EXISTS market_meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS snaps (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, ts TEXT, date TEXT, spot REAL, n_quotes INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS quotes (snap_id INTEGER, expiry TEXT, dte REAL, strike REAL, right TEXT, bid REAL, ask REAL, mid REAL, iv REAL, delta REAL, gamma REAL, vega REAL, theta REAL, ib_iv REAL, fwd REAL);
CREATE INDEX IF NOT EXISTS ix_quotes ON quotes (snap_id, expiry);
CREATE TABLE IF NOT EXISTS expiry_summary (snap_id INTEGER, symbol TEXT, date TEXT, expiry TEXT, dte REAL, t REAL, atm_strike REAL, atm_iv REAL, p25_iv REAL, p10_iv REAL, c25_iv REAL, atm_put_mid REAL, atm_call_mid REAL);
CREATE INDEX IF NOT EXISTS ix_es ON expiry_summary (symbol, date);
CREATE TABLE IF NOT EXISTS tenor_daily (symbol TEXT, date TEXT, tenor INTEGER, atm_iv REAL, p25_iv REAL, p10_iv REAL, c25_iv REAL, PRIMARY KEY (symbol, date, tenor))
""")


# Bad-close flags (Grok's 6 Dec audit): a price-index close that jumps more than 25% from the day before and
# (when the next day is stored) jumps back is a bad print, not a market move (SPX's worst day, Oct 1987, was -20.5%).
# The row stays in index_daily untouched; the flag only hides it from series() readers, and can be cleared.
db.migration("market:2", """
CREATE TABLE IF NOT EXISTS index_suspect (symbol TEXT, date TEXT, close REAL, prev REAL, next REAL, reason TEXT, flagged TEXT,
  PRIMARY KEY (symbol, date))
""")

log = logging.getLogger(__name__)
PRICE_INDEXES = {"SPX", "RUT", "NDX", "DJI", "XSP"}  # vol indices (VIX can double in a day) and breadth % are not checked
MAX_CLOSE_JUMP = 0.25  # |log return|, same bound as index.a14.MAX_INDEX_LOG_RETURN


def find_bad_closes(rows: Sequence[tuple[str, float]]) -> list[dict]:
    """rows = [(date, close)] in date order -> the closes that look like bad prints.

    A close is bad when it is not a positive number, or when it jumps more than MAX_CLOSE_JUMP from the previous good
    close and, if a later close exists, that later close is back within MAX_CLOSE_JUMP of the previous good close."""
    out, prev = [], None
    for i, (d, c) in enumerate(rows):
        if c is None or not math.isfinite(c) or c <= 0:
            out.append({"date": d, "close": c, "prev": prev, "next": None, "reason": "not a positive price"})
            continue
        if prev is not None and abs(math.log(c / prev)) > MAX_CLOSE_JUMP:
            nxt = next((x for _d, x in rows[i + 1:] if x is not None and math.isfinite(x) and x > 0), None)
            if nxt is None or abs(math.log(nxt / prev)) <= MAX_CLOSE_JUMP:
                out.append({"date": d, "close": c, "prev": prev, "next": nxt,
                            "reason": f"{100 * (c / prev - 1):+.1f}% from the day before" + ("" if nxt is None else ", back the next day")})
                continue
        prev = c
    return out


# index_daily without the flagged bad prints (index_suspect); every reader of closes goes through this.
SERIES_SQL = ("SELECT d.date AS date, d.close AS close FROM index_daily d WHERE d.symbol=? "
              "AND NOT EXISTS (SELECT 1 FROM index_suspect x WHERE x.symbol=d.symbol AND x.date=d.date)")


class Store:
    """Thin wrapper over the shared connection; hold `lock` for every use (state.State.lock)."""

    def __init__(self, con: sqlite3.Connection, lock: threading.RLock | None = None):
        self.con = con
        self.lock = lock or threading.RLock()

    # ---------------------------------------------------------------- raw access
    def query(self, sql: str, args: Sequence = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, tuple(args)).fetchall()]

    def write(self, sql: str, rows: Sequence | Iterable[Sequence] | None = None, many: bool = False) -> int | None:
        with self.lock, self.con:
            if many:
                self.con.executemany(sql, list(rows or []))
                return None
            return self.con.execute(sql, tuple(rows or ())).lastrowid

    def get_meta(self, k: str, default: str | None = None) -> str | None:
        r = self.query("SELECT v FROM market_meta WHERE k=?", (k,))
        return r[0]["v"] if r else default

    def set_meta(self, k: str, v) -> None:
        self.write("INSERT OR REPLACE INTO market_meta (k, v) VALUES (?, ?)", (k, str(v)))

    # ---------------------------------------------------------------- writes
    def put_index(self, rows: Iterable[tuple[str, str, float]]) -> int:
        rows = list(rows)
        self.write("INSERT OR REPLACE INTO index_daily (symbol, date, close) VALUES (?,?,?)", rows, many=True)
        self.check_closes({r[0] for r in rows})
        return len(rows)

    def fill_index(self, rows: Iterable[tuple[str, str, float]], now=None) -> int:
        """Yahoo's daily index closes (SPX, RUT, NDX, DJI) into index_daily.

        11 Dec 2026 (freshness audit): this was INSERT OR IGNORE, so the first close stored for a date stuck. A pull at
        15:50 ET stored the 15:50 price as the day's close and the real close never replaced it (SPX 9 Dec stored
        7208.17 vs 7258.07), which skewed the 200-day average, realised vol and readiness. Now a finished session's
        close always takes the latest pull (Yahoo's settled close), and today's still-forming bar is not stored until
        after the close. Returns the rows written."""
        from trading_hub.core import calendar as nyse
        last_done = nyse.last_completed_session(clock.now_et(now)).isoformat()
        keep = [r for r in rows if str(r[1])[:10] <= last_done]
        self.write("INSERT OR REPLACE INTO index_daily (symbol, date, close) VALUES (?,?,?)", keep, many=True)
        self.check_closes({r[0] for r in keep})
        return len(keep)

    def fill_vix_provisional(self, rows: Iterable[tuple[str, str, float]], now=None) -> int:
        """11 Dec 2026 (one verdict): CBOE posts its VIX / VIX3M / VIX9D files a session late, so after the bell the
        header's big-move signals and readiness sat on the day before while the chain was on today. Yahoo's close for
        a FINISHED session fills the dates CBOE hasn't posted yet (never earlier history); CBOE's file replaces it when
        it lands (put_index is INSERT OR REPLACE). meta `vix_provisional` names what is Yahoo's for the as-of labels."""
        from trading_hub.core import calendar as nyse
        last_done = nyse.last_completed_session(clock.now_et(now)).isoformat()
        keep, prov = [], {}
        for sym, d, close in rows:
            d = str(d)[:10]
            through = self.get_meta(f"cboe_through:{sym}") or ""
            if d <= last_done and d > through and close and close == close:
                keep.append((sym, d, float(close)))
                prov[sym] = max(prov.get(sym, ""), d)
        if keep:
            self.write("INSERT OR REPLACE INTO index_daily (symbol, date, close) VALUES (?,?,?)", keep, many=True)
        self.set_meta("vix_provisional", json.dumps(prov))
        return len(keep)

    def check_closes(self, symbols: Iterable[str] | None = None) -> list[dict]:
        """Re-check stored price-index closes and refresh their bad-close flags. Never changes index_daily."""
        syms = PRICE_INDEXES if symbols is None else PRICE_INDEXES & set(symbols)
        found: list[dict] = []
        for sym in sorted(syms):
            rows = [(r["date"], r["close"]) for r in self.query("SELECT date, close FROM index_daily WHERE symbol=? ORDER BY date", (sym,))]
            bad = find_bad_closes(rows)
            now = clock.now_et().isoformat(timespec="seconds")
            with self.lock, self.con:
                self.con.execute("DELETE FROM index_suspect WHERE symbol=?", (sym,))
                self.con.executemany("INSERT INTO index_suspect VALUES (?,?,?,?,?,?,?)",
                                     [(sym, b["date"], b["close"], b["prev"], b["next"], b["reason"], now) for b in bad])
            for b in bad:
                log.warning("index_daily %s %s close %s flagged as a bad print (%s); kept in the table, left out of series()", sym, b["date"], b["close"], b["reason"])
            found += [{"symbol": sym, **b} for b in bad]
        return found

    def suspects(self) -> list[dict]:
        return self.query("SELECT * FROM index_suspect ORDER BY symbol, date")

    def put_bars(self, rows: Iterable[tuple], now=None) -> int:
        """Saves the bars and, per symbol, when its newest one was fetched: a bar from before the close must not pass for the
        close (core/bars.py, 23 Dec 2026)."""
        rows, at = list(rows), clock.now_et(now).timestamp()
        newest: dict[str, tuple] = {}
        for r in rows:
            if not r[0].endswith("|adj") and r[1] >= newest.get(r[0], r)[1]:
                newest[r[0]] = tuple(r)
        marks = []
        for sym, r in newest.items():
            old = self.query("SELECT o, h, l, c FROM bars_daily WHERE symbol=? AND date=?", (sym, r[1]))
            same = bool(old) and tuple(old[0].values()) == tuple(r[2:6])
            t = bars.fetch_time(date.fromisoformat(str(r[1])[:10]), same, self.bars_at(sym), at)
            if t is not None:
                marks.append((f"bars_at:{sym}", str(round(t))))
        self.write("INSERT OR REPLACE INTO bars_daily VALUES (?,?,?,?,?,?,?)", rows, many=True)
        self.write("INSERT OR REPLACE INTO market_meta (k, v) VALUES (?, ?)", marks, many=True)
        return len(rows)

    def bars_at(self, symbol: str) -> float | None:
        """When this symbol's newest bar was fetched, None when nobody recorded it."""
        v = self.get_meta(f"bars_at:{symbol}")
        return float(v) if v else None

    # ---------------------------------------------------------------- pandas views
    # from: OD desk/history.py:57 (series)
    def series(self, symbol: str, start: str | None = None) -> pd.Series:
        """index_daily closes as a float Series indexed by ISO date string."""
        sql, args = SERIES_SQL, [symbol]
        if start:
            sql += " AND d.date>=?"
            args.append(start)
        rows = self.query(sql + " ORDER BY d.date", args)
        return pd.Series({r["date"]: r["close"] for r in rows}, dtype=float)

    def dseries(self, symbol: str) -> pd.Series:
        """series() with a DatetimeIndex, NaNs dropped (OD vixcond._ser / warnings._ser)."""
        s = self.series(symbol).dropna()
        s.index = pd.to_datetime(s.index)
        return s

    # from: OD desk/warnings.py:20 (_bars)
    def bars(self, symbol: str, adj: bool = False) -> pd.DataFrame:
        """bars_daily rows as a DataFrame (o h l c v) with a DatetimeIndex; empty when none."""
        key = symbol + "|adj" if adj else symbol
        rows = self.query("SELECT date, o, h, l, c, v FROM bars_daily WHERE symbol=? ORDER BY date", (key,))
        df = pd.DataFrame(rows)
        if df.empty:
            return df
        df.index = pd.to_datetime(df.pop("date"))
        return df

    def closes(self, symbol: str, adj: bool = False) -> pd.Series:
        b = self.bars(symbol, adj)
        return b["c"].dropna() if len(b) else pd.Series(dtype=float)

    # from: OD desk/history.py:68 (cboe_curve_frame)
    def cboe_curve_frame(self, start: str = "2011-01-01") -> pd.DataFrame:
        from trading_hub.sources.cboe import CBOE_TENORS
        cols = {name: self.series(name, start) for name, _ in CBOE_TENORS}
        return pd.DataFrame(cols).dropna(subset=["VIX9D", "VIX", "VIX3M"])
