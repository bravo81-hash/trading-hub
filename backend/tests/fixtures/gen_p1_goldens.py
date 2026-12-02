"""Regenerates fixtures/p1_goldens.json from the old apps (not run by pytest).

Run from a folder holding read-only copies of the old apps laid out as
pv/ (pv_scanner_v2), fly/ (spx_fly_app), od/ (options-desk), tm/ (TWS Matcher);
needs numpy, pandas and scipy. Never copy the old apps into this repo.
"""
import ast
import json
import math
import sys
import types

import numpy as np
import pandas as pd

for p in ("pv", "fly", "tm", "od/desk"):
    sys.path.insert(0, p)
sys.modules["daily_pnl"] = types.ModuleType("daily_pnl")  # TM import not needed for the maths

import market_metrics as tm  # noqa: E402  TM
import pricing as fly  # noqa: E402  FLY
import regime as flyr  # noqa: E402  FLY
import volmath as odv  # noqa: E402  OD
from scanner import calendar as pvc  # noqa: E402  PV
from scanner import options_math as pvm  # noqa: E402  PV

# OD desk/a14.py _ncdf/put_price, extracted verbatim (the module needs OD's database)
ns = {"np": np, "math": math}
for node in ast.parse(open("od/desk/a14.py").read()).body:
    if isinstance(node, ast.FunctionDef) and node.name in ("_ncdf", "put_price"):
        exec(compile(ast.Module([node], []), "a14", "exec"), ns)

out = {}
cases = [(100, 100, 0.25, 0.04, 0.0, 0.3), (250, 270, 0.1, 0.05, 0.01, 0.6),
         (7600, 6800, 130 / 365, 0.04, 0.013, 0.22), (42, 40, 0.5, 0.10, 0.0, 0.20)]
out["fly_bs"] = [[S, K, T, r, q, v, R, fly.bs_greeks(S, K, T, r, q, v, R)] for S, K, T, r, q, v in cases for R in "CP"]
out["pv_bs"] = [[S, K, T, r, q, v, R, pvm.bs_price(S, K, T, r, v, R, q), pvm.bs_greeks(S, K, T, r, v, R, q)]
                for S, K, T, r, q, v in cases for R in "CP"]
ivc = [(4.0, 100, 105, 0.3, 0.04, 0.0, "C"), (12.5, 7600, 7000, 0.2, 0.04, 0.013, "P"),
       (1.1, 100, 90, 30 / 365, 0.0, 0.0, "P")]
out["iv"] = [[p, S, K, T, r, q, R, fly.implied_vol(p, S, K, T, r, q, R), pvm.implied_vol(p, S, K, T, r, R, q)]
             for p, S, K, T, r, q, R in ivc]
out["od_iv"] = [[p, S, K, T, R, odv.implied_vol(p, S, K, T, R)] for p, S, K, T, r, q, R in ivc if r == 0]
term = fly.VolTerm(vix=18, vix3m=19, vix9d=16, vix6m=21)
out["atm_iv"] = [[d, fly.atm_iv(d, term)] for d in (1, 9, 20, 30, 60, 93, 130, 180, 250)]
out["skew"] = [[K, fly.skewed_iv(7600, K, 130, 0.04, 0.013, term)] for K in (6000, 6800, 7300, 7600, 8000, 8400)]
out["metrics"] = fly.option_metrics(7600, 6800, 130, "P", term, 0.04, 0.013, iv_shock=3.0)
out["sfd"] = [fly.strike_for_delta(7600, 130, -0.30, 0.2, 0.04, 0.013, "P"),
              fly.strike_for_delta(7600, 45, 0.25, 18, 0.04, 0.013, "C")]
out["tm_theta"] = [[S, K, T, v, R, rate, div, tm.bs_theta_per_day(S, K, T, v, R, rate, div)]
                   for S, K, T, v, R, rate, div in [(100, 105, .5, .2, "C", .04, .015), (100, 105, .5, .2, "P", .04, .015),
                                                    (7600, 7000, 20 / 365, .18, "P", .04, 0.0)]]
out["a14_put"] = [[F, K, T, s, float(ns["put_price"](F, K, T, s))]
                  for F, K, T, s in [(7600, 7400, 49 / 365, 0.17), (2400, 2300, 40 / 365, 0.22), (7600, 7000, 1e-7, 0.2)]]
rng = np.random.default_rng(7)
close = list(100 * np.exp(np.cumsum(rng.normal(0, 0.012, 80))))
high = [c * (1 + abs(x)) for c, x in zip(close, rng.normal(0, 0.006, 80))]
low = [c * (1 - abs(x)) for c, x in zip(close, rng.normal(0, 0.006, 80))]
out["series"] = {"close": close, "high": high, "low": low}
out["pv_hv"] = [pvm.hist_vol(close, 20), pvm.hist_vol(close, 60)]
out["fly_rv"] = [flyr.realised_vol(pd.Series(close), 10), flyr.realised_vol(pd.Series(close), 20)]
out["fly_atr"] = [flyr.atr_pct(pd.DataFrame({"High": high, "Low": low, "Close": close}), 14),
                  flyr.atr_pct(pd.DataFrame({"Close": close}), 14)]
out["fly_pct"] = flyr.true_percentile(pd.Series(close), close[-1])
out["od_pct"] = odv.percentile(close, close[-1])
out["od_z"] = odv.zscore(close, close[-1])
out["od_fwd"] = odv.forward_vol(0.10, 15 / 365, 0.12, 22 / 365)
out["od_itv"] = odv.interp_total_variance([(0.1, 0.2), (0.3, 0.25)], 0.2)
out["pv_hol"] = sorted(d.date().isoformat() for d in pvc.holidays("2010-01-01", "2032-12-31"))
out["pv_early"] = sorted(d.date().isoformat() for y in range(2010, 2033) for d in pvc.early_closes(y))
with open("p1_goldens.json", "w") as f:
    json.dump(out, f, indent=1, default=float)
