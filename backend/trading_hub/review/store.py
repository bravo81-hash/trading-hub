"""Review tables in the one SQLite file, and a small OD-style `query` / `write` wrapper.

Same table shapes as OD's desk.db (desk/journal.py:31, desk/process.py:20) and PV's journal.sqlite
(scanner/journal.py:37, scanner/options_journal.py:36,82), so ported code reads the same rows.
Tables other chunks own (account_daily NAV, fx_daily, index_daily, bars_daily) are only read, and
only when they exist: a missing table reads as "no data", never as zero.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Sequence

from trading_hub.core import db

# from: OD desk/journal.py:31 (init), desk/process.py:20 (init), PV scanner/journal.py:37 (_con),
#       PV scanner/options_journal.py:36,82 (_con, _icon). Column lists identical to the old apps.
db.migration("review:1", """
CREATE TABLE IF NOT EXISTS trade_pnl (date TEXT, trade_key TEXT, name TEXT, account TEXT, underlying TEXT,
    pnl REAL, margin REAL, updated TEXT, PRIMARY KEY (date, trade_key));
CREATE TABLE IF NOT EXISTS journal_notes (trade_key TEXT PRIMARY KEY, note TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS journal_settings (key TEXT PRIMARY KEY, value REAL, updated TEXT);
CREATE TABLE IF NOT EXISTS journal_tags (decision TEXT, phase TEXT, mood TEXT, confidence INTEGER, tired INTEGER,
    updated TEXT, PRIMARY KEY (decision, phase));
CREATE TABLE IF NOT EXISTS journal_tickets (id TEXT PRIMARY KEY, created TEXT, strategy TEXT, ticker TEXT, account TEXT, worst REAL,
    stop_pct REAL, plan REAL, nav REAL, checklist TEXT, mood TEXT, confidence INTEGER, tired INTEGER, note TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS journal_overrides (id TEXT PRIMARY KEY, decision TEXT, kind TEXT, rule TEXT, why TEXT, rules_said TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS journal_reviews (decision TEXT PRIMARY KEY, cause TEXT, emotion TEXT, rule_broken TEXT, lesson TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS journal_planlog (date TEXT, trade_key TEXT, act TEXT, label TEXT, adj TEXT, pct REAL, updated TEXT,
    PRIMARY KEY (date, trade_key));
CREATE TABLE IF NOT EXISTS market_calls (date TEXT PRIMARY KEY, mine TEXT, app TEXT, risk REAL, made TEXT);
CREATE TABLE IF NOT EXISTS process_day (date TEXT PRIMARY KEY, over TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS process_sizes (date TEXT PRIMARY KEY, sizes TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS pv_calls (scan_date TEXT, ticker TEXT, setup TEXT, side TEXT, grade TEXT, exp_edge REAL, oos_edge REAL,
    edge20 REAL, size TEXT, close REAL, spy_close REAL, logged_at TEXT, source TEXT, one_line TEXT,
    ret5 REAL, spy5 REAL, normal5 REAL, ret10 REAL, spy10 REAL, normal10 REAL, ret20 REAL, spy20 REAL, normal20 REAL,
    PRIMARY KEY (scan_date, ticker, setup, side));
CREATE TABLE IF NOT EXISTS options_cards (date TEXT, ticker TEXT, state TEXT, key TEXT, name TEXT, liquidity TEXT, account TEXT,
    spot REAL, net_mid REAL, net_nat REAL, max_loss REAL, max_profit REAL, legs TEXT, expiry TEXT, source TEXT, ret20 REAL,
    close_exp REAL, pnl_exp REAL, pnl_pct REAL, status TEXT, one_sided REAL, hedge REAL,
    PRIMARY KEY (date, ticker, state, key, account));
CREATE TABLE IF NOT EXISTS income_cards (date TEXT, ticker TEXT, key TEXT, account TEXT, liquidity TEXT, spot REAL, net_mid REAL,
    net_nat REAL, leaps_strike REAL, leaps_expiry TEXT, short_strike REAL, short_expiry TEXT, collected REAL, net_delta REAL,
    upside_loss REAL, source TEXT, status TEXT, entry TEXT, PRIMARY KEY (date, ticker, key, account));
CREATE TABLE IF NOT EXISTS optionstrat_trades (id INTEGER PRIMARY KEY AUTOINCREMENT, grp TEXT, name TEXT, underlying TEXT,
    status TEXT, opened TEXT, closed TEXT, pnl REAL, ret_pct REAL, strategy TEXT, file TEXT, imported TEXT);
CREATE TABLE IF NOT EXISTS review_meta (k TEXT PRIMARY KEY, v TEXT)
""")


class Db:
    """OD's desk/db.py surface (`query`, `write`, `get_meta`, `set_meta`) over the shared connection.
    Hold `lock` for every use (state.State.lock); a fresh `:memory:` Db is used by tests and demo mode."""

    def __init__(self, con: sqlite3.Connection, lock: threading.RLock | None = None):
        self.con = con
        self.lock = lock or threading.RLock()
        db.migrate(con)  # a module imported after the file was opened still gets its tables

    @classmethod
    def memory(cls) -> "Db":
        con = sqlite3.connect(":memory:", check_same_thread=False)
        con.row_factory = sqlite3.Row
        return cls(con)

    # from: OD desk/db.py:53 (query)
    def query(self, sql: str, args: Sequence = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, tuple(args)).fetchall()]

    # from: OD desk/db.py:44 (write)
    def write(self, sql: str, rows: Sequence | Iterable[Sequence] | None = None, many: bool = False) -> None:
        with self.lock, self.con:
            if many:
                self.con.executemany(sql, [tuple(r) for r in rows or []])
            else:
                self.con.execute(sql, tuple(rows or ()))

    def has_table(self, name: str) -> bool:
        return bool(self.query("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)))

    def columns(self, table: str) -> list[str]:
        return [r["name"] for r in self.query(f"PRAGMA table_info({table})")]

    # from: OD desk/db.py:58 (get_meta)
    def get_meta(self, k: str, default: str | None = None) -> str | None:
        r = self.query("SELECT v FROM review_meta WHERE k=?", (k,))
        return r[0]["v"] if r else default

    # from: OD desk/db.py:63 (set_meta)
    def set_meta(self, k: str, v) -> None:
        self.write("INSERT OR REPLACE INTO review_meta (k, v) VALUES (?, ?)", (k, v if isinstance(v, str) else json.dumps(v)))


def from_state(st) -> Db:
    """The app's Db (shared connection and lock)."""
    d = st.extras.get("review_db")
    if d is None or d.con is not st.con:
        d = st.extras["review_db"] = Db(st.con, st.lock)
    return d
