"""C3 tables in the one SQLite file: trade plans (C8) and limit changes (C10). Append-only steps."""
from __future__ import annotations

from trading_hub.core.db import migration

migration("risk_trades:1", """
CREATE TABLE IF NOT EXISTS risk_trade_plans (
    trade_key    TEXT PRIMARY KEY,      -- "<alias>#<ONE trade id>" or a structure key, never an account ID
    target_pct   REAL,                  -- % of ONE margin, NULL = the value on the strategy card
    decide_pct   REAL,
    stop_pct     REAL,
    time_dte     INTEGER,
    adjust       TEXT,                  -- gated, one or never, NULL = the card
    notes        TEXT,
    updated_at   TEXT NOT NULL          -- ISO, aware
);
CREATE TABLE IF NOT EXISTS risk_limit_changes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    made         TEXT NOT NULL,         -- ISO UTC
    key          TEXT NOT NULL,
    old          REAL,
    new          REAL,
    effective    TEXT NOT NULL          -- US session date (ISO) the value applies from
);
CREATE INDEX IF NOT EXISTS risk_limit_changes_key ON risk_limit_changes(key, effective)
""")

# 24 Dec 2026: limits he is trying out. One row, kept until he keeps or clears it; nothing in force reads it.
migration("risk_trades:2", """
CREATE TABLE IF NOT EXISTS risk_limit_trial (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    made         TEXT NOT NULL,         -- ISO UTC
    vals         TEXT NOT NULL          -- JSON {limit key or key@account: number or null}
);
""")
