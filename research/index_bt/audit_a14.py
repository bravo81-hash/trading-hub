"""Audit of the existing A14 / TimeEdge backtest (review/backtest.py): reproduce, then stress the assumptions."""
import sys
import numpy as np
sys.path.insert(0, "."); 
import data
from common import stats, block_ci, split, fmt
from trading_hub.review import backtest as bt

D = data.load()

def a14(u, dte, rule=None, lag=0):
    P = bt.a14_paths(D, u, dte, lag)
    rule = rule or bt.plan_rule(dte)
    R = [bt.exit_at(p, **rule) for p in P]
    return P, np.array([r[0] for r in R]), np.array([r[1] for r in R])

def show(name, P, r, d):
    dates = [p["cond"]["date"] for p in P]
    lo, hi = block_ci(r, dates)
    a, b = split(dates)
    print(f"{name:28s} {fmt(stats(r, d))}  95%CI avg [{lo:+.2f},{hi:+.2f}]")
    print(f"{'   2009-17':28s} {fmt(stats(r[a], d[a]))}")
    print(f"{'   2018-26':28s} {fmt(stats(r[b], d[b]))}")

print("== 1. Reproduce: plan rule (TP 5/7, stop -20, 7 DTE, pace) ==")
for u, dte in (("SPX", 21), ("SPX", 45), ("RUT", 45), ("RUT", 60)):
    show(f"A14 {u} {dte}", *a14(u, dte))
print("\n== 2. Next-day fill (signal Friday, fill Monday) ==")
for u, dte in (("SPX", 45), ("RUT", 60)):
    show(f"A14 {u} {dte} lag1", *a14(u, dte, lag=1))

print("\n== 3. Costs: slippage x2, x3 (default $25/combo/side SPX + $1.36/contract) ==")
for k in (0.0, 1.0, 2.0, 3.0):
    bt.COST_SCALE = k
    for u, dte in (("SPX", 45), ("RUT", 60)):
        P, r, d = a14(u, dte)
        print(f"cost x{k:.0f} {u} {dte}: {fmt(stats(r, d))}")
bt.COST_SCALE = 1.0

print("\n== 4. Pricing: ATM level and skew (fitted on Jun-Oct 2026 fills) ==")
base = dict(bt.SKEW)
for lab, f in (("ATM -5% (sell cheaper)", (0.95, 1, 1)), ("ATM +5%", (1.05, 1, 1)), ("skew slope x0.8", (1, 0.8, 0.8)), ("skew slope x1.2", (1, 1.2, 1.2))):
    for u in ("SPX", "RUT"):
        a, b, c = base[u]
        bt.SKEW[u] = (a * f[0], b * f[1], c * f[2])
    for u, dte in (("SPX", 45), ("RUT", 60)):
        P, r, d = a14(u, dte)
        print(f"{lab:24s} {u} {dte}: {fmt(stats(r, d))} credit med {np.median([p['credit'] for p in P]):.2f}")
    bt.SKEW.update(base)

print("\n== 5. Gate 'VIX/VIX3M < 0.90' (chosen on the full sample): does it hold out of sample? ==")
for u, dte in (("SPX", 45), ("RUT", 60)):
    P, r, d = a14(u, dte)
    dates = np.array([p["cond"]["date"] for p in P]); iv = np.array([p["cond"]["ivts"] for p in P])
    a, b = split(dates)
    for nm, m in (("2009-17", a), ("2018-26", b)):
        g = iv < 0.90
        print(f"{u} {dte} {nm}: pass {fmt(stats(r[m & g], d[m & g]))}\n{'':16s}fail {fmt(stats(r[m & ~g], d[m & ~g]))}")

print("\n== 6. Calendar (TimeEdge 15/22 ATM put, TP5 SL15) and its gate ==")
cp = bt.cal_paths(D, "SPX")
R = [bt.exit_at(p, **bt.CAL_RULE) for p in cp]
r = np.array([x[0] for x in R]); d = np.array([x[1] for x in R])
show("Calendar SPX all", cp, r, d)
dates = np.array([p["cond"]["date"] for p in cp]); iv = np.array([p["cond"]["ivts"] for p in cp]); tr = np.array([p["cond"]["trend"] for p in cp])
a, b = split(dates)
for nm, m in (("2009-17", a), ("2018-26", b)):
    g = (iv < 0.90) & (tr == "above")
    print(f"cal {nm}: new gate pass {fmt(stats(r[m & g], d[m & g]))}\n{'':12s}fail {fmt(stats(r[m & ~g], d[m & ~g]))}")
