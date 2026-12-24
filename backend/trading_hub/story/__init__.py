"""What happened to a trade (24 Dec 2026): every open, adjustment, roll and close on one line, the trade replayed day by day, and why it
made or lost money. Read from ONE's report, the daily closes and the hub's own marks. Look-only: nothing here can reach an order path."""
from trading_hub.core.db import migration

# One row per open trade and session: the last fully priced reading of the day, leg by leg (review/journal.snapshot_open keeps only the P&L).
migration("trade_marks:1", """
CREATE TABLE IF NOT EXISTS trade_marks (
    date       TEXT NOT NULL,           -- US session date
    trade_key  TEXT NOT NULL,           -- journal key (ONE group without its number # trade id)
    at         TEXT NOT NULL,           -- ISO, US Eastern
    spot       REAL NOT NULL,
    legs       TEXT NOT NULL,           -- JSON [[expiry, strike, right, qty, mid]]
    PRIMARY KEY (date, trade_key)
)
""")
