"""Short-dated SPX jade lizard (tastylive segment, 5 Dec 2026 review): short put and short call at the expected move,
put wing 20 or 30 points, call wing 5 or 10 points, entered 4 / 7 / 10 calendar days before a Friday expiry,
closed at 25% or 50% of the credit at a daily close, otherwise held to expiry. No stop (as in the segment).

Model replay on the same engine as the other Index backtests (Black-76 on the VIX9D..VIX1Y curve, skew fitted on the
ONE fills). At 4-10 days the ATM vol comes from VIX9D; the skew at this tenor is extrapolated, not fitted:
treat every number as "model", never "validated". Widths are SPX points at today's level, kept as the same % of spot.
Also run: the same put side alone (put credit spread at the expected move) and the A14 VIX/VIX3M < 0.90 gate.
"""
from __future__ import annotations

import numpy as np

import data
import engine as E
import structures as ST
from common import block_ci, fmt, stats

D = data.load()
u = "SPX"
LAST = D[u][-1]


def legs(i, dte, pw, cw, call_side=True):
    S = D[u][i]
    em = ST.straddle(D, u, i, dte)
    k = S / LAST
    e = E.exp_from(D, i, dte)
    sp = S - em
    out = [(-1, "P", sp, e), (1, "P", sp - pw * k, e)]
    if call_side:
        sc = S + em
        out += [(-1, "C", sc, e), (1, "C", sc + cw * k, e)]
    return out


ENTRY_DAY = {4: 0, 7: 4, 10: 1}  # Mon, Fri, Tue -> a Friday expiry


def run(dte, pw, cw, tp, call_side=True, gate=False):
    rows = []
    for i, d in enumerate(D["date"]):
        if i < 21 or d.weekday() != ENTRY_DAY[dte]:
            continue
        if gate and not (D["vix"][i] / D["vix3m"][i] < 0.90):
            continue
        tr = E.Trade(D, u, i, legs(i, dte, pw, cw, call_side))
        credit = -tr.v0
        if credit <= 0:
            continue
        risk = tr.max_loss()
        r = E.run(tr, tp=100 * tp * credit / risk, risk=risk)
        if r is None:
            continue
        cw_pts = cw * D[u][i] / LAST
        r.update(date=str(d), credit=credit, risk_pts=risk, no_up=bool(not call_side or credit >= cw_pts))
        rows.append(r)
    return rows


def show(name, rows):
    ret = np.array([r["ret"] for r in rows])
    held = np.array([r["held"] for r in rows])
    dates = [r["date"] for r in rows]
    a = np.array(dates) < "2018-01-01"
    t = np.array(dates) >= "2023-01-01"
    lo, hi = block_ci(ret, dates)
    exp = np.mean([r["why"] == "time" for r in rows])
    noup = np.mean([r["no_up"] for r in rows])
    print(f"{name}\n  all     {fmt(stats(ret, held))}  CI [{lo:+.2f},{hi:+.2f}]  held-to-expiry {exp*100:.0f}%  credit>=call wing {noup*100:.0f}%")
    print(f"  2009-17 {fmt(stats(ret[a], held[a]))}")
    print(f"  2018-26 {fmt(stats(ret[~a], held[~a]))}")
    print(f"  2023-26 {fmt(stats(ret[t], held[t]))}")


if __name__ == "__main__":
    for pw, cw in ((20, 5), (30, 10)):
        for tp in (0.25, 0.50):
            for dte in (4, 7, 10):
                show(f"Jade SPX {dte}d put wing {pw} / call wing {cw}, target {int(tp*100)}% of credit", run(dte, pw, cw, tp))
    print("\nComparison: put side alone (put credit spread at -1 EM, 30 wide), target 25%")
    for dte in (4, 7, 10):
        show(f"PCS SPX {dte}d", run(dte, 30, 10, 0.25, call_side=False))
    print("\nGate: A14's VIX/VIX3M < 0.90, jade 30/10, target 25%")
    for dte in (4, 7, 10):
        show(f"Jade SPX {dte}d gated", run(dte, 30, 10, 0.25, gate=True))
