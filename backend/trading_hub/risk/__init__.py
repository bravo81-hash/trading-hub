"""Risk tab. Two chunks share this package.

C2 (risk book): Greeks per ticker and expiry, assignment radar, IV rank, accounts and margin, ported from
TWS Matcher ``market_metrics.py`` (the settlement part went to ``positions/settlement.py`` in C1).
C3 (trades & what-ifs, C5-C10): model-priced risk graphs, gap what-if, plans, capital use and limits;
domain logic here, HTTP in api/risk_trades.py. Every C3 number is model-priced (Black-Scholes, r = q = 0,
as in OD) from each leg's own IV and is labelled "model". Nothing in this package places, sizes or
blocks a trade.

Importing the package registers C2's table and freshness source and C3's freshness source.
C3's own tables are registered by ``risk/store.py`` as migration ``risk_trades:1``.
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

# C3: option marks fed to the model (risk/inputs.py).
freshness.register("risk_marks", "Option marks (Risk)", 12)  # fed every 5-minute risk cycle
