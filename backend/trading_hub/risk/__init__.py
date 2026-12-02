"""Risk tab, trades and what-ifs (C3: C5-C10). Domain logic only; HTTP lives in api/risk_trades.py.

Every number here is model-priced (Black-Scholes, r = q = 0, as in OD) from each leg's own IV:
label it "model" in the UI. Nothing in this package places, sizes or blocks a trade.
"""
from trading_hub.core import freshness

freshness.register("risk_marks", "Option marks (Risk)", 5)
