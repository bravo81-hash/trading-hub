"""Stocks tables in the app's one SQLite file (registered as `stocks:n` migrations).

PV kept these in `data/journal.sqlite`; the IV history (E5, G5) now lives in the shared DB.
"""
from __future__ import annotations

import sqlite3

from trading_hub.core import db

# from: pv scanner/options_data.py:678 and scanner/iv_auto.py:159 (same columns and keys)
db.migration("stocks:1", """
CREATE TABLE IF NOT EXISTS iv_hist (date TEXT, ticker TEXT, family TEXT, atm_iv REAL, hv20 REAL, hv60 REAL,
    source TEXT, PRIMARY KEY (date, ticker, family));
CREATE TABLE IF NOT EXISTS iv_sweep_fail (date TEXT, ticker TEXT, reason TEXT, PRIMARY KEY (date, ticker))
""")


def connect(settings: dict) -> sqlite3.Connection:
    """A short-lived connection to the app DB (WAL, so it is safe next to the app's own connection)."""
    path = settings.get("_db_path")
    if not path:
        path = db.db_path()
    return db.open_db(path)
