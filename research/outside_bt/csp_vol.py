"""Gemini S3 (a 25-delta SPY put sold every 21 sessions): how much of its result is the volatility it assumes.
DESK_DB = a copy of options-desk's recorded quotes, to compare the assumption with real ones."""
import os
import sqlite3

import numpy as np
import pandas as pd
from lib import A, idx, irx
from scipy.stats import norm

if os.environ.get("DESK_DB"):
    q = pd.read_sql("select s.date d, e.dte, e.p25_iv p from expiry_summary e join snaps s on s.id = e.snap_id "
                    "where s.symbol = 'SPX' and e.dte between 20 and 45 and e.p25_iv is not null order by d, dte", sqlite3.connect(os.environ["DESK_DB"]))
    day = pd.Series({d: np.interp(30, x.dte, x.p) for d, x in q.groupby("d")})
    day = day * (100 if day.max() < 3 else 1)
    vix = A["^VIX"].reindex(pd.to_datetime(day.index)).values
    print(f"{len(day)} recorded days, 25-delta put volatility / VIX: {(day.values / vix).mean():.3f}, less VIX: {(day.values - vix).mean():+.1f} points")

spy, vix, rf = (A[t].reindex(idx).ffill()["2007-01-03":] for t in ("SPY", "^VIX", "^IRX"))
i = np.arange(0, len(spy) - 21, 21)
S, X, rr, cash = spy.values[i], spy.values[i + 21], rf.values[i] / 100, (1 + irx.reindex(spy.index).ffill() / 252).cumprod().values
C, T, d1 = cash[i + 21] / cash[i] - 1, 30 / 365, norm.ppf(0.75)
for f in (1.075, 1.0, 0.95, 0.9, 0.85):
    s = vix.values[i] / 100 * f
    K = S * np.exp(-d1 * s * T ** 0.5 + (rr + s * s / 2) * T)
    p = K * np.exp(-rr * T) * norm.cdf(s * T ** 0.5 - d1) - S * 0.25
    fee = np.maximum(0.015 * p, 0.05 * S / spy.iloc[-1]) + 0.0065 * S / spy.iloc[-1]
    y = (p - fee - np.maximum(K - X, 0)) / K
    Z = np.c_[np.ones(len(y)), X / S - 1 - C]
    b, rs, _, _ = np.linalg.lstsq(Z, y, rcond=None)
    t = b[0] / (rs[0] / (len(y) - 2) * np.linalg.inv(Z.T @ Z)[0, 0]) ** 0.5
    print(f"put volatility = VIX x {f}: {100 * ((1 + y + C).prod() ** (252 / 21 / len(y)) - 1):.1f}% a year, beyond its market share {1200 * b[0]:+.1f}% (t = {t:.1f})")
