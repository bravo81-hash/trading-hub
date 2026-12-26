"""The surface days only options-desk recorded (27 Dec 2026): 9 October to 2 December 2026 are in its data/desk.db and nowhere else.

Read once, read-only, into the hub's own tables (the same columns). A day the hub recorded itself always wins, and nothing is imported
twice. Each imported day keeps the time it was taken and says where it came from.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

from trading_hub import legacy
from trading_hub.core import clock

log = logging.getLogger(__name__)
NOTE = "options-desk"
DONE = "old_surface"            # market_meta: what was brought in, and when
COLS = {
    "quotes": "expiry, dte, strike, right, bid, ask, mid, iv, delta, gamma, vega, theta, ib_iv, fwd",
    "expiry_summary": "symbol, date, expiry, dte, t, atm_strike, atm_iv, p25_iv, p10_iv, c25_iv, atm_put_mid, atm_call_mid",
}
TENOR = "symbol, date, tenor, atm_iv, p25_iv, p10_iv, c25_iv"


def bring_in(store, path: Path) -> list[str]:
    """Copies every (symbol, date) the hub lacks. All of it or, on an error, none. Returns the dates added."""
    old = sqlite3.connect(f"{Path(path).absolute().as_uri()}?mode=ro", uri=True)
    try:
        # the last one of a day, as options-desk's own pages used
        snaps = old.execute("SELECT id, symbol, ts, date, spot, n_quotes FROM snaps WHERE id IN (SELECT MAX(id) FROM snaps GROUP BY symbol, date) ORDER BY date, symbol").fetchall()
        added: set[str] = set()
        with store.lock, store.con:
            have = {tuple(r) for r in store.con.execute("SELECT symbol, date FROM snaps")}
            for sid, sym, ts, day, spot, n in snaps:
                if sym not in ("SPX", "RUT") or (sym, day) in have:
                    continue
                parts = {t: old.execute(f"SELECT {c} FROM {t} WHERE snap_id=?", (sid,)).fetchall() for t, c in COLS.items()}
                if not parts["quotes"]:
                    continue
                new = store.con.execute("INSERT INTO snaps (symbol, ts, date, spot, n_quotes, note) VALUES (?,?,?,?,?,?)", (sym, ts, day, spot, n, NOTE)).lastrowid
                for t, c in COLS.items():
                    store.con.executemany(f"INSERT INTO {t} (snap_id, {c}) VALUES (?{',?' * len(c.split(','))})", [(new, *r) for r in parts[t]])
                store.con.executemany(f"INSERT OR IGNORE INTO tenor_daily ({TENOR}) VALUES (?,?,?,?,?,?,?)",
                                      old.execute(f"SELECT {TENOR} FROM tenor_daily WHERE symbol=? AND date=?", (sym, day)).fetchall())
                added.add(day)
        return sorted(added)
    finally:
        old.close()


def run_once(store, settings: dict, home: Path | None = None) -> list[str] | None:
    """At start-up. None when it was done before or there is no old database on this computer."""
    cfg = settings.get("legacy") or {}
    if cfg.get("enabled") is False or store.get_meta(DONE):
        return None
    db = legacy._find(home or Path.home(), list(cfg.get("od_dirs") or []) + legacy.OD_DIRS, "data/desk.db")
    if not db:
        return None
    days = bring_in(store, db)
    store.set_meta(DONE, json.dumps({"at": clock.now_et().isoformat(timespec="seconds"), "days": days}))
    log.info("volatility surface: %d days brought in from options-desk", len(days))
    return days
