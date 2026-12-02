"""Market tables in the one SQLite file, and pandas views of them.

Same shapes as OD's desk.db (desk/db.py:9) so ported code reads the same rows:
index_daily (CBOE closes, IBKR spot / IV30, computed breadth), bars_daily (yfinance OHLCV,
`SYM|adj` for the dividend-adjusted copy), the surface recorder's snaps / quotes /
expiry_summary / tenor_daily, and a small key-value table for caches and timestamps.
"""
from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable, Sequence

import pandas as pd

from trading_hub.core import db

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
        return len(rows)

    def fill_index(self, rows: Iterable[tuple[str, str, float]]) -> int:
        """Like put_index, but never overwrites a close already stored for that date."""
        rows = list(rows)
        self.write("INSERT OR IGNORE INTO index_daily (symbol, date, close) VALUES (?,?,?)", rows, many=True)
        return len(rows)

    def put_bars(self, rows: Iterable[tuple]) -> int:
        rows = list(rows)
        self.write("INSERT OR REPLACE INTO bars_daily VALUES (?,?,?,?,?,?,?)", rows, many=True)
        return len(rows)

    # ---------------------------------------------------------------- pandas views
    # from: OD desk/history.py:57 (series)
    def series(self, symbol: str, start: str | None = None) -> pd.Series:
        """index_daily closes as a float Series indexed by ISO date string."""
        sql, args = "SELECT date, close FROM index_daily WHERE symbol=?", [symbol]
        if start:
            sql += " AND date>=?"
            args.append(start)
        rows = self.query(sql + " ORDER BY date", args)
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
