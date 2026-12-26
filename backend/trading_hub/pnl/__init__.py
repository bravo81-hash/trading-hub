"""P&L (chunk C2 part 2): today's P&L, NAV history, cash flows, IBKR Flex, weekly/monthly grid, equity curve.

Ported from options-desk ``desk/accounts.py`` + ``desk/flex.py`` (the method Bhavik chose
as the headline) with TWS Matcher's IBKR daily P&L kept as the check column.
Importing the package registers its tables and freshness sources.
"""
from trading_hub.core import db, freshness

db.migration("pnl:1", """
CREATE TABLE IF NOT EXISTS account_daily (
    date        TEXT NOT NULL,      -- US session date (YYYY-MM-DD)
    account     TEXT NOT NULL,      -- IBKR account ID (local DB only, never leaves the API)
    nav         REAL,               -- base currency
    ibkr_daily  REAL,               -- IBKR reqPnL daily P&L (check column only)
    currency    TEXT,
    source      TEXT NOT NULL,      -- 'trading-hub', 'trading-hub (after-hours)', 'IBKR Flex', 'TWS Matcher ...', 'options-desk'
    updated     TEXT NOT NULL,
    PRIMARY KEY (date, account)
);
CREATE TABLE IF NOT EXISTS nav_captures (
    date TEXT NOT NULL, account TEXT NOT NULL, nav REAL NOT NULL,
    PRIMARY KEY (date, account)     -- our own capture of a day a Flex statement later replaced
);
CREATE TABLE IF NOT EXISTS cash_flows (
    id TEXT PRIMARY KEY, date TEXT NOT NULL, account TEXT NOT NULL,
    amount REAL NOT NULL,           -- base currency, + in / - out
    kind TEXT NOT NULL              -- deposit, transfer, config
);
CREATE TABLE IF NOT EXISTS contract_values (
    date TEXT NOT NULL, account TEXT NOT NULL, con_id INTEGER NOT NULL,
    symbol TEXT, value REAL NOT NULL, currency TEXT, updated TEXT NOT NULL,
    PRIMARY KEY (date, account, con_id)
);
CREATE TABLE IF NOT EXISTS pnl_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
""")
# Daily FX from IBKR's own ExchangeRate at each P&L capture (C7 converts AUD NAV with it).
# pair 'AUDUSD' = US dollars per Australian dollar. The day's last capture wins (the close).
db.migration("pnl:2", """
CREATE TABLE IF NOT EXISTS fx_daily (
    date  TEXT NOT NULL,            -- US session date (YYYY-MM-DD)
    pair  TEXT NOT NULL,            -- e.g. AUDUSD
    close REAL NOT NULL,
    PRIMARY KEY (date, pair)
);
""")
# What each ticker made on a day, as the last reading of that session had it: the P&L calendar's "what moved it". Kept from the
# day the hub has this table; NULL = that ticker couldn't be valued, never 0.
db.migration("pnl:3", """
CREATE TABLE IF NOT EXISTS ticker_daily (
    date TEXT NOT NULL, account TEXT NOT NULL, symbol TEXT NOT NULL,
    pnl  REAL,                      -- base currency
    PRIMARY KEY (date, account, symbol)
);
""")


freshness.register("ibkr_pnl", "IBKR P&L", 10)
# A day's statement is out the next morning; two days late means something is wrong.
freshness.register("ibkr_flex", "IBKR Flex statement", 48 * 60, market_hours_only=False)
