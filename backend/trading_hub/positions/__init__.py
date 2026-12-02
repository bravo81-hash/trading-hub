"""Positions & reconciliation (chunk C1): IBKR truth, ONE checked against it.

Ported from TWS Matcher. Each module says what it came from and what changed.
Importing the package registers its tables and freshness sources.
"""
from trading_hub.core import db, freshness

db.migration("positions:1", """
CREATE TABLE IF NOT EXISTS positions_kv (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,      -- JSON
    updated_at  TEXT NOT NULL       -- ISO time, UTC
);
CREATE TABLE IF NOT EXISTS settlement_prints (
    symbol      TEXT NOT NULL,
    expiry      TEXT NOT NULL,      -- YYYYMMDD
    data        TEXT NOT NULL,      -- JSON {open, high, low, close, bar_date, provisional}
    PRIMARY KEY (symbol, expiry)
);
""")

freshness.register("ibkr_positions", "IBKR positions", 5)
freshness.register("one_report", "ONE report", 24 * 60, market_hours_only=False)
