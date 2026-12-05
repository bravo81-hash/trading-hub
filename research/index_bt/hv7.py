"""HV7 (Live Market Console / HV7 Tactical HUD) model backtest, 5 Dec 2026.

Rule as published: SPX session low >= 2% under the prior close AND VIX session high >= 27, same regular session.
Enter 10-15 min before the close: put BWB on the first Friday expiry >= 7 DTE, long ~50 delta / short 2x ~35 delta /
long ~20 delta. Target = 5% of margin (here: of model max loss) plus costs, GTC. No stop, no adjustments. Also exit
when SPX closes above the upper long and (P&L >= 3% or the position's 1-day theta is negative); else hold to expiry.
Claimed: Apr 2012 - May 2022, 91 trades, 93% win, PF 14.17.

Model replay on the same engine as the other Index backtests (Black-76 on the VIX curve, fitted skew). At 7-13 DTE the
ATM vol is from VIX9D and the skew is extrapolated: every number is "model", never "validated". Entry at the close
(the rule enters ~10 min before it). VIX session highs: TradingView CBOE:VIX daily bars (data/VIX_hc.json, fetched 5 Dec 2026).
Control: the same structure entered on every Friday with no signal.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import numpy as np

import data
import engine as E
from common import block_ci, fmt, stats

D = data.load()
u = "SPX"
days = D["days"]
with sqlite3.connect(f"file:{data.DB}?mode=ro", uri=True) as c:
    low = dict(c.execute("select date, l from bars_daily where symbol='^GSPC'"))
VIXHC = json.load(open(data.HERE / "data" / "VIX_hc.json"))
S = D[u]


def snap(k):
    return round(k / 5) * 5


def expiry(i):
    d = D["date"][i]
    e = d + dt.timedelta(days=(4 - d.weekday()) % 7)
    while (e - d).days < 7:
        e += dt.timedelta(days=7)
    return e


def legs(i):
    e = expiry(i)
    n = (e - D["date"][i]).days
    ku = snap(E.strike_for_delta(D, u, i, n, -0.50, "P"))
    ks = snap(E.strike_for_delta(D, u, i, n, -0.35, "P"))
    kl = snap(E.strike_for_delta(D, u, i, n, -0.20, "P"))
    if not ku > ks > kl:
        return None
    return [(1, "P", ku, e), (-2, "P", ks, e), (1, "P", kl, e)]


def signal(i, mode):
    if i < 1:
        return False
    prev = S[i - 1]
    vh = VIXHC.get(days[i])
    if mode == "close":
        return S[i] <= 0.98 * prev and D["vix"][i] * 100 >= 27
    lo = low.get(days[i])
    if lo is None or vh is None:
        return False
    return lo <= 0.98 * prev and vh[0] >= 27


def trade(i, tp=5.0):
    lg = legs(i)
    if lg is None:
        return None
    tr = E.Trade(D, u, i, lg)
    risk = tr.max_loss()
    I = tr.path(0)
    if I is None:
        return None
    v = tr.value(I)
    v1 = tr.value(I, shift_days=1.0)
    cost = E.cost(u, tr.n_contracts, tr.S0, D)
    pnl = (v - v[0]) * 100 - 2 * cost
    pnl[0] += cost
    r = 100 * pnl / (risk * 100)
    for k in range(1, len(I)):
        why = None
        if r[k] >= tp:
            why = "target"
        elif S[I[k]] > lg[0][2] and (r[k] >= 3 or v1[k] < v[k]):
            why = "above wing"
        if why:
            return {"ret": float(r[k]), "held": max((D["date"][I[k]] - D["date"][i]).days, 1), "why": why, "date": days[i], "j": int(I[k])}
    return {"ret": float(r[-1]), "held": max((D["date"][I[-1]] - D["date"][i]).days, 1), "why": "expiry", "date": days[i], "j": int(I[-1])}


def run(mode, one_at_a_time=True, entries=None):
    rows, busy_to = [], -1
    idx = entries if entries is not None else [i for i in range(21, len(days)) if signal(i, mode)]
    for i in idx:
        if one_at_a_time and i <= busy_to:
            continue
        t = trade(i)
        if t:
            rows.append(t)
            busy_to = t["j"]
    return rows


def show(name, rows):
    ret = np.array([r["ret"] for r in rows])
    held = np.array([r["held"] for r in rows])
    dates = [r["date"] for r in rows]
    a = np.array(dates) < "2018-01-01"
    lo, hi = block_ci(ret, dates)
    win = 100 * np.mean(ret > 0)
    pf = ret[ret > 0].sum() / max(-ret[ret < 0].sum(), 1e-9)
    w = np.sort(ret)[:3]
    print(f"{name}\n  all     {fmt(stats(ret, held))}  CI [{lo:+.2f},{hi:+.2f}]  win {win:.0f}%  PF {pf:.2f}  worst {', '.join(f'{x:+.0f}%' for x in w)}")
    for lab, m in (("2011-17", a), ("2018-26", ~a)):
        if m.sum():
            print(f"  {lab} {fmt(stats(ret[m], held[m]))}  win {100*np.mean(ret[m]>0):.0f}%")
    from collections import Counter
    print("  exits", dict(Counter(r["why"] for r in rows)))


if __name__ == "__main__":
    print(f"data {days[0]} .. {days[-1]}")
    show("HV7 as published (SPX low -2%, VIX high 27), one at a time", run("intraday"))
    show("HV7 every signal day (overlapping)", run("intraday", one_at_a_time=False))
    show("HV7 strict (close -2%, VIX close 27), one at a time", run("close"))
    claim = run("intraday", one_at_a_time=False, entries=[i for i in range(21, len(days))
                if "2012-04-01" <= days[i] <= "2022-05-31" and signal(i, "intraday")])
    show("HV7 claimed window Apr 2012 - May 2022, every signal", claim)
    show("Control: same BWB every Friday, no signal", run("x", entries=E.fridays(D)))
    hv = [i for i in E.fridays(D) if D["vix"][i] * 100 >= 27]
    show("Control: same BWB on Fridays with VIX >= 27 (no drop needed)", run("x", entries=hv))
    for r in run("intraday"):
        if r["ret"] < -40:
            print("  big loss", r["date"], f"{r['ret']:+.0f}%", r["why"])
