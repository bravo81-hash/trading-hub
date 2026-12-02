"""Risk book (chunk C2): Greeks per ticker and expiry, assignment radar, IV rank, accounts and margin.

Ported from TWS Matcher ``market_metrics.py`` (the settlement part went to
``positions/settlement.py`` in C1). Importing the package registers its table
and freshness source.
"""
from trading_hub.core import db, freshness

db.migration("risk:1", """
CREATE TABLE IF NOT EXISTS iv_daily (
    symbol      TEXT PRIMARY KEY,
    day         TEXT NOT NULL,      -- US trading date (YYYY-MM-DD) the stats were fetched for
    data        TEXT NOT NULL       -- JSON {iv, iv_rank, iv_percentile, chg, ...}
);
""")

# TM collected Greeks every 5 minutes; allow two missed cycles before "stale".
freshness.register("ibkr_risk", "IBKR Greeks & margin", 10)
