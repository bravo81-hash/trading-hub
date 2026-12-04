"""Check the backtest's pricing model against recorded TWS quotes (options-desk surface recorder, 15:40 ET,
9 Oct - 3 Dec 2026, SPX and RUT): (1) leg IV model vs quote by moneyness and DTE; (2) each structure's entry price,
model vs quote mids; (3) P&L paths: each structure opened on a recorded day and marked on every later recorded day,
model vs quotes. Short sample (36 days) but it covers the October-November vol spike."""
import datetime as dt
import math
import sqlite3
import sys
from collections import defaultdict
sys.path.insert(0, ".")
import numpy as np
import data, engine as E, structures as S
from trading_hub.review import backtest as bt

D = data.load()
if "--fix" in sys.argv:
    E.term_fix(True)
    print("(term-structure correction ON)")
con = sqlite3.connect(f"file:{data.DB}?mode=ro", uri=True)
snaps = con.execute("select id, symbol, date, spot from snaps order by ts").fetchall()
last = {}
for sid, sym, d, spot in snaps:  # the last snapshot of each day
    last[(sym, d)] = (sid, spot)
Q = {}
for (sym, d), (sid, spot) in last.items():
    rows = con.execute("select expiry, dte, strike, right, mid, iv, fwd from quotes where snap_id=?", (sid,)).fetchall()
    ch = defaultdict(dict)
    for e, dte, k, r, mid, iv, fwd in rows:
        ch[e][(k, r)] = (mid, iv, fwd, dte)
    Q[(sym, d)] = (spot, ch)

def ed(e):
    return dt.date(int(e[:4]), int(e[4:6]), int(e[6:]))


def bs(F, K, T, iv, r):
    p = float(bt.put_price(F, K, T, iv))
    return p if r == "P" else p + F - K

def real_leg(sym, d, K, exp_date, right, exact=False):
    """Quote-based price of one contract on day d: the mid when that exact contract was recorded, else Black-76 on
    the day's quoted smile for that expiry (IV interpolated across the recorded strikes, never extrapolated).
    exact=False: first map (exp_date, K) to the nearest listed expiry and the nearest recorded strike (entry day).
    Returns (price, expiry, strike, iv) or None."""
    spot, ch = Q[(sym, d)]
    if not ch:
        return None
    if exact:
        e = exp_date.strftime("%Y%m%d")
        if e not in ch:
            return None
    else:
        e = min(ch, key=lambda x: abs((ed(x) - exp_date).days))
        if abs((ed(e) - exp_date).days) > 7:
            return None
        ks = sorted({k for (k, r) in ch[e]})
        K = min(ks, key=lambda x: abs(x - K))
    v = ch[e].get((K, right))
    if v and v[0]:
        return v[0], e, K, v[1]
    pts = sorted((k, iv, fwd, dte) for (k, r), (mid, iv, fwd, dte) in ch[e].items() if iv and fwd)
    if len(pts) < 4 or not (pts[0][0] <= K <= pts[-1][0]):
        return None
    ks = np.array([p[0] for p in pts]); ivs = np.array([p[1] for p in pts])
    F, dte = pts[0][2], pts[0][3]
    iv = float(np.interp(K, ks, ivs))
    return bs(F, K, max(dte, 0.5) / 365, iv, right), e, K, iv



# ---------------------------------------------------------------- 1. leg IV
print("== 1. Model IV / quoted IV (median ratio; n) by right, moneyness bucket (ln(K/F)/sqrt(T)), DTE ==")
agg = defaultdict(list)
for (sym, d), (spot, ch) in Q.items():
    if d not in D["di"]:
        continue
    i = D["di"][d]
    for e, cs in ch.items():
        for (k, r), (mid, iv, fwd, dte) in cs.items():
            if not iv or not fwd or dte < 7 or dte > 140:
                continue
            m = math.log(k / fwd) / math.sqrt(dte / 365)
            if (r == "P" and m > 0.05) or (r == "C" and m < -0.05):
                continue  # out of the money side only
            miv = float(bt.leg_iv(D, sym, i, dte, np.array(k), S=fwd))
            mb = "<-1.0" if m < -1 else "-1..-0.5" if m < -0.5 else "-0.5..-0.1" if m < -0.1 else "ATM" if m < 0.1 else "0.1..0.3" if m < 0.3 else ">0.3"
            db = "7-30" if dte <= 30 else "31-60" if dte <= 60 else "61-140"
            agg[(sym, r, mb, db)].append(miv / iv)
for key in sorted(agg):
    v = np.array(agg[key])
    if len(v) >= 30:
        print(f"{key[0]} {key[1]} m {key[2]:>10s} dte {key[3]:>6s}: model/quote {np.median(v):.3f} (IQR {np.percentile(v,25):.2f}-{np.percentile(v,75):.2f}) n={len(v)}")

# ---------------------------------------------------------------- 2+3. structures
BUILD = {
    "A14 SPX 45": ("SPX", lambda i: S.a14(D, "SPX", i, 45)),
    "A14 RUT 60": ("RUT", lambda i: S.a14(D, "RUT", i, 60)),
    "F49 SPX": ("SPX", lambda i: S.f49(D, "SPX", i)),
    "Put BWB SPX 60": ("SPX", lambda i: S.put_bwb(D, "SPX", i, 60)),
    "Put BWB SPX 90": ("SPX", lambda i: S.put_bwb(D, "SPX", i, 90)),
    "Fly+call diag SPX 60": ("SPX", lambda i: S.fly_diag(D, "SPX", i, 60, 30)),
    "Put cal SPX 45/75 -40d": ("SPX", lambda i: S.calendar(D, "SPX", i, 45, 30, -0.40, "P")),
    "Put cal SPX 45/75 ATM": ("SPX", lambda i: S.calendar(D, "SPX", i, 45, 30, -0.50, "P")),
    "Call cal SPX 45/75 +30d": ("SPX", lambda i: S.calendar(D, "SPX", i, 45, 30, 0.30, "C")),
    "TimeEdge put cal SPX 15/22 ATM": ("SPX", lambda i: S.calendar(D, "SPX", i, 15, 7, -0.50, "P")),
    "Put cal RUT 45/75 -40d": ("RUT", lambda i: S.calendar(D, "RUT", i, 45, 30, -0.40, "P")),
}

def model_val(sym, d, legs, spot):
    i = D["di"][d]
    I = np.array([i])
    days = np.array([[(l[3] - D["date"][i]).days for l in legs]], float)
    return float(E.price(D, sym, I, np.array([spot]), [(l[0], l[1], l[2]) for l in legs], days)[0])

def real_val(sym, d, legs):
    tot = 0.0
    for q, r, K, e in legs:
        x = real_leg(sym, d, K, e, r, exact=True)
        if x is None:
            return None
        tot += q * x[0]
    return tot

print("\n== 2. Entry price: model - quotes, in % of the structure's max loss (positive = model says you pay more / receive less) ==")
print("== 3. P&L path: (model P&L - quoted P&L) / max loss, for every later recorded day; and correlation of daily changes ==")
days_by = defaultdict(list)
for (sym, d) in Q:
    if d in D["di"]:
        days_by[sym].append(d)
for name, (sym, build) in BUILD.items():
    ds = sorted(days_by[sym])
    err0, gap, chg_m, chg_r = [], [], [], []
    for a, d0 in enumerate(ds):
        i = D["di"][d0]
        legs = build(i)
        if legs is None:
            continue
        spot0 = Q[(sym, d0)][0]
        # snap legs to listed contracts so both prices are for the same contracts
        snapped = []
        for q, r, K, e in legs:
            x = real_leg(sym, d0, K, e, r)
            if x is None:
                break
            snapped.append((q, r, x[2], ed(x[1])))
        if len(snapped) != len(legs):
            continue
        tr = E.Trade(D, sym, i, snapped)
        ml = tr.max_loss()
        m0, r0 = model_val(sym, d0, snapped, spot0), real_val(sym, d0, snapped)
        if r0 is None:
            continue
        err0.append(100 * (m0 - r0) / ml)
        pm, pr = m0, r0
        for d1 in ds[a + 1:]:
            if min(l[3] for l in snapped) <= dt.date.fromisoformat(d1):
                break
            m1, r1 = model_val(sym, d1, snapped, Q[(sym, d1)][0]), real_val(sym, d1, snapped)
            if r1 is None:
                continue
            gap.append(100 * ((m1 - m0) - (r1 - r0)) / ml)
            chg_m.append(m1 - pm); chg_r.append(r1 - pr)
            pm, pr = m1, r1
    if not err0:
        print(f"{name:24s} no recorded entries")
        continue
    e0, g = np.array(err0), np.array(gap)
    cc = np.corrcoef(chg_m, chg_r)[0, 1] if len(chg_m) > 5 else float("nan")
    print(f"{name:24s} entries {len(e0):2d}: entry err median {np.median(e0):+5.1f}% (IQR {np.percentile(e0,25):+.1f}..{np.percentile(e0,75):+.1f}) | "
          f"P&L gap median {np.median(g) if len(g) else float('nan'):+5.1f}% mean {g.mean() if len(g) else float('nan'):+5.1f}% n={len(g)} | corr of changes {cc:.2f}")
