"""SPX 111 (bear trap) against recorded TWS quotes (options-desk surface recorder, 15:40 ET, SPX, 9 Oct - 11 Dec 2026),
before any Step 2 build (docs/research/new-strategies.md: ON HOLD). The 111 is single-expiry, but its naked ~12 delta put
sits far out on the put wing, where the model's skew was fitted on ONE fills, so the A14/F49 check doesn't cover it.

Shape (Gemini's Step 1 spec): long 1 put ~30 delta, short 1 put 50 SPX pts below (kept as the same % of spot), short 1
put ~12 delta. 45 and 60 DTE. Prints: (1) model / quoted IV of the far-OTM short put; (2) entry credit, model vs quotes;
(3) P&L drift and daily-change correlation as % of Reg-T margin; (4) a -20% crash stress per lot at today's spot.
Run: DESK_DB=/tmp/bt/desk_pc.db python check_111.py [--fix]"""
import datetime as dt
import sqlite3
import sys
from collections import defaultdict
sys.path.insert(0, ".")
import numpy as np
import data, engine as E
from trading_hub.review import backtest as bt

D = data.load()
if "--fix" in sys.argv:
    E.term_fix(True)
    print("(term-structure correction ON)")
con = sqlite3.connect(f"file:{data.DB}?mode=ro", uri=True)
last = {}
for sid, d, spot in con.execute("select id, date, spot from snaps where symbol='SPX' order by ts"):
    last[d] = (sid, spot)
Q = {}
for d, (sid, spot) in last.items():
    ch = defaultdict(dict)
    for e, dte, k, r, mid, iv, fwd in con.execute("select expiry, dte, strike, right, mid, iv, fwd from quotes where snap_id=?", (sid,)):
        ch[e][(k, r)] = (mid, iv, fwd, dte)
    Q[d] = (spot, ch)


def ed(e):
    return dt.date(int(e[:4]), int(e[4:6]), int(e[6:]))


def bs(F, K, T, iv):
    return float(bt.put_price(F, K, T, iv))


def leg(d, K, exp_date, right="P", exact=False):
    """Quote-based put price for strike K on day d: the recorded mid when that strike was recorded, else Black-76 on the
    day's quoted smile for that expiry (IV interpolated between recorded strikes, never extrapolated). The recorder keeps
    a subset of strikes, so snapping to recorded strikes would distort the 50-point spread. Returns (price, expiry, iv,
    dte) or None. exact: the expiry must be the same one (later days); else the nearest listed expiry within 7 days."""
    spot, ch = Q[d]
    if exact:
        e = exp_date if isinstance(exp_date, str) else exp_date.strftime("%Y%m%d")
        if e not in ch:
            return None
    else:
        e = min(ch, key=lambda x: abs((ed(x) - exp_date).days))
        if abs((ed(e) - exp_date).days) > 7:
            return None
    v = ch[e].get((K, right))
    pts = sorted((k, iv, fwd, dte) for (k, r), (mid, iv, fwd, dte) in ch[e].items() if r == right and iv and fwd)
    if v and v[0]:
        return v[0], e, v[1], v[3]
    if len(pts) < 4 or not (pts[0][0] <= K <= pts[-1][0]):
        return None
    iv = float(np.interp(K, [p[0] for p in pts], [p[1] for p in pts]))
    return bs(pts[0][2], K, max(pts[0][3], 0.5) / 365, iv), e, iv, pts[0][3]


def build(i, dte):
    S = D["SPX"][i]
    k = S / D["SPX"][-1]
    lp = E.strike_for_delta(D, "SPX", i, dte, -0.30, "P")
    np_ = E.strike_for_delta(D, "SPX", i, dte, -0.12, "P")
    e = E.exp_from(D, i, dte)
    r5 = lambda x: 5 * round(x / 5)
    return [(1, "P", r5(lp), e), (-1, "P", r5(lp - 50 * k), e), (-1, "P", r5(np_), e)]


def regt(S, K, credit):
    """Reg-T margin per lot (points) for the one naked put; the put debit spread's width is covered by the credit."""
    return max(0.15 * S - max(S - K, 0), 0.10 * K) + max(credit, 0)


def model_val(d, legs, spot):
    i = D["di"][d]
    days = np.array([[(ed(l[3]) - D["date"][i]).days for l in legs]], float)
    return float(E.price(D, "SPX", np.array([i]), np.array([spot]), [(l[0], l[1], l[2]) for l in legs], days)[0])


def real_val(d, legs):
    t = 0.0
    for q, r, K, e in legs:
        x = leg(d, K, e, r, exact=True)
        if x is None:
            return None
        t += q * x[0]
    return t


ds = sorted(d for d in Q if d in D["di"])
print(f"recorded SPX days: {len(ds)} ({ds[0]} .. {ds[-1]})")
for dte in (45, 60):
    ivr, cr_m, cr_q, err, gap, cm, cq = [], [], [], [], [], [], []
    for a, d0 in enumerate(ds):
        i = D["di"][d0]
        spot0 = Q[d0][0]
        snapped = []
        for q, r, K, e in build(i, dte):
            x = leg(d0, K, e, r)
            if x is None:
                break
            snapped.append((q, r, K, x[1]))
            if len(snapped) == 3 and x[2]:
                ivr.append(float(bt.leg_iv(D, "SPX", i, x[3], np.array(K), S=spot0)) / x[2])
        if len(snapped) != 3:
            continue
        m0, r0 = model_val(d0, snapped, spot0), real_val(d0, snapped)
        if r0 is None:
            continue
        cr_m.append(-m0); cr_q.append(-r0)
        mg = regt(spot0, snapped[2][2], -r0)
        err.append(100 * (m0 - r0) / mg)
        pm, pr = m0, r0
        for d1 in ds[a + 1:]:
            if ed(snapped[0][3]) <= dt.date.fromisoformat(d1):
                break
            m1, r1 = model_val(d1, snapped, Q[d1][0]), real_val(d1, snapped)
            if r1 is None:
                continue
            gap.append(100 * ((m1 - m0) - (r1 - r0)) / mg)
            cm.append(m1 - pm); cq.append(r1 - pr)
            pm, pr = m1, r1
    if not err:
        print(f"111 SPX {dte}D: no recorded entries"); continue
    cr_m, cr_q, e0, g = map(np.array, (cr_m, cr_q, err, gap))
    cc = np.corrcoef(cm, cq)[0, 1] if len(cm) > 5 else float("nan")
    print(f"111 SPX {dte}D entries {len(e0)}: 12d put model/quote IV median {np.median(ivr):.3f} (IQR {np.percentile(ivr,25):.2f}-{np.percentile(ivr,75):.2f})")
    print(f"   entry credit pts: model median {np.median(cr_m):.2f}, quotes {np.median(cr_q):.2f} (model/quote {np.median(cr_m / np.where(cr_q == 0, np.nan, cr_q)):.2f}); "
          f"entry error {np.median(e0):+.2f}% of Reg-T margin (IQR {np.percentile(e0,25):+.2f}..{np.percentile(e0,75):+.2f})")
    print(f"   P&L gap vs quotes: median {np.median(g):+.2f}% mean {g.mean():+.2f}% of margin, n={len(g)} | corr of daily changes {cc:.2f}")

# ---- -20% crash stress per lot on the newest recorded day that prices all 3 legs (intrinsic at the gap, before any vol move)
for dte in (45, 60):
    for d in reversed(ds):
        i, spot = D["di"][d], Q[d][0]
        xs = [(q, r, K, leg(d, K, e, r)) for q, r, K, e in build(i, dte)]
        if all(x[3] for x in xs):
            break
    snapped = [(q, r, K, x[1]) for q, r, K, x in xs]
    cr = -real_val(d, snapped)
    S2 = 0.8 * spot
    loss = -(sum(q * max(K - S2, 0) for q, r, K, e in snapped) + cr) * 100
    mg = regt(spot, snapped[2][2], cr) * 100
    print(f"stress {dte}D on {d} (SPX {spot:.0f}): strikes {[x[2] for x in snapped]}, quoted credit {cr:.2f} pts; "
          f"-20% gap loss ${loss:,.0f} a lot (intrinsic only, vol rise adds more before expiry) vs Reg-T margin ${mg:,.0f}. "
          f"Lots per $100k NAV at a 10% stress cap: {10000 / loss:.2f}")
