"""Which parts of the Index board score (index/board.py: edge, P(profit), theta, history, fit) predict what the trade
then made? Every backtested entry gets the board's parts computed the board's way at entry (model, entry-day
surface), with history from trades closed before that day only. Outcome: realised return per day held (% of max loss).
Weights are fitted on 2009-2017 and judged on 2018-2026 against the current heuristic (35/20/15/20/10).
Usage: python score_weights.py [--fix]"""
import itertools
import math
import pickle
import sys
sys.path.insert(0, ".")
import numpy as np
import data, engine as E, features
from common import SPLIT

FIX = "--fix" in sys.argv
D = data.load()
if FIX:
    E.term_fix(True)
F = features.build(D)
res = pickle.load(open(f"/tmp/bt/results{'_fix' if FIX else ''}.pkl", "rb"))
RELIABLE = ["A14 SPX 45", "A14 RUT 60", "F49 SPX", "F49 RUT", "Put BWB SPX 60", "Put BWB SPX 90"]
TWO_EXP = ["Put cal SPX 45/75 -40d", "Put cal SPX 45/75 ATM", "Call cal SPX 45/75 +30d", "Put cal RUT 45/75 -40d", "Fly+call diag SPX 60"]
FAMILY = {"A14 SPX 45": "a14", "A14 RUT 60": "a14", "F49 SPX": "f49", "F49 RUT": "f49", "Put BWB SPX 60": "put_bwb",
          "Put BWB SPX 90": "put_bwb", "Put cal SPX 45/75 -40d": "put_cal", "Put cal SPX 45/75 ATM": "put_cal",
          "Put cal RUT 45/75 -40d": "put_cal", "Call cal SPX 45/75 +30d": "call_cal", "Fly+call diag SPX 60": "fly"}
Z = np.linspace(-4, 4, 81); W = np.exp(-Z * Z / 2); W /= W.sum()
HEUR = {"edge": 35, "pop": 20, "theta": 15, "history": 20, "fit": 10}


def band(v):
    return "backwardation" if v >= 1 else "flat" if v >= 0.9 else "normal" if v > 0.834 else "steep"


def parts(name, t):
    u = res[name]["u"]
    i = t["i0"]
    tr = E.Trade(D, u, i, t["legs"])
    ml = t["risk"] / 100  # points
    left = (tr.first - D["date"][i]).days
    h = max(1.0, min(14, left - 7)) if left > 8 else max(0.5, left / 2)
    rv = D[u + "_rv20"][i]
    if not np.isfinite(rv):
        return None
    sig = rv * math.sqrt(h / 365)
    S = tr.S0 * np.exp(sig * Z - sig * sig / 2)
    I = np.full(len(S), i)
    days = np.broadcast_to(tr.days([i])[0] - h, (len(S), len(tr.legs)))
    v = E.price(D, u, I, S, [(l[0], l[1], l[2]) for l in tr.legs], days)
    pnl = v - tr.v0
    theta = float(E.price(D, u, np.array([i]), np.array([tr.S0]), [(l[0], l[1], l[2]) for l in tr.legs], tr.days([i]) - 1)[0] - tr.v0)
    return {"edge": 100 * float(pnl @ W) / ml / h, "pop": float((pnl > 0) @ W), "theta": 100 * theta / ml,
            "fit": float(np.mean([F["ivts"][i] < 0.90, F["front"][i] < 0.96])), "band": band(F["ivts"][i])}


rows = []
for name in RELIABLE + TWO_EXP:
    T = res[name]["trades"]
    closed = []  # (exit date, band, ret/day)
    for t in T:
        p = parts(name, t)
        if p is None:
            continue
        d0 = D["date"][t["i0"]]
        hist = [r for (xd, b, r) in closed if xd < d0 and b == p["band"]]
        p["history"] = float(np.mean(hist)) if len(hist) >= 20 else np.nan
        p.update(name=name, date=t["date"], out=t["ret"] / t["held"], ret=t["ret"], reliable=name in RELIABLE)
        rows.append(p)
        closed.append((d0 + __import__("datetime").timedelta(days=t["held"]), p["band"], t["ret"] / t["held"]))


def clip(x):
    return np.clip(x, 0, 1)


def norm(p):
    """The board's own 0..1 scaling (index/board.py score())."""
    return {"edge": clip(p["edge"] / 0.30), "pop": clip((p["pop"] - 0.40) / 0.45), "theta": clip(p["theta"] / 0.50),
            "history": np.nan if np.isnan(p["history"]) else clip(p["history"] / 0.30), "fit": p["fit"]}


for p in rows:
    p["v"] = norm(p)
KEYS = ["edge", "pop", "theta", "history", "fit"]


def rank(a):
    return np.argsort(np.argsort(a)).astype(float)


def spearman(x, y):
    m = ~(np.isnan(x) | np.isnan(y))
    if m.sum() < 5 or np.std(x[m]) == 0:
        return np.nan
    return float(np.corrcoef(rank(x[m]), rank(y[m]))[0, 1])


def score(p, w):
    have = {k: p["v"][k] for k in KEYS if not np.isnan(p["v"][k])}
    tw = sum(w[k] for k in have) or 1
    return sum(w[k] * v for k, v in have.items()) / tw


def by_date(sub):
    g = {}
    for p in sub:
        g.setdefault(p["date"], []).append(p)
    return g


def xs_ic(sub, f):
    """Mean over Fridays of the rank correlation across that day's candidates."""
    out = []
    for d, ps in by_date(sub).items():
        if len(ps) >= 3:
            c = spearman(np.array([f(p) for p in ps], float), np.array([p["out"] for p in ps]))
            if not np.isnan(c):
                out.append(c)
    return float(np.mean(out)) if out else np.nan, len(out)


def top1(sub, f):
    """Average realised return/day of the candidate with the best value each Friday (the board's pick)."""
    r = []
    for d, ps in by_date(sub).items():
        r.append(max(ps, key=lambda p: f(p))["out"])
    return float(np.mean(r))


for label, sel in (("single-expiry put shapes (model checked against quotes)", lambda p: p["reliable"]),
                   ("all structures incl. calendars and fly+diagonal (two-expiry model NOT reliable)", lambda p: True)):
    sub = [p for p in rows if sel(p)]
    disc = [p for p in sub if p["date"] < SPLIT]; test = [p for p in sub if p["date"] >= SPLIT]
    print(f"\n==== {label} ({'term-corrected' if FIX else 'model as built'}) ====")
    print("1. Within each structure over time: rank correlation of each part with realised return/day")
    for name in sorted({p["name"] for p in sub}):
        s = [p for p in sub if p["name"] == name]
        line = []
        for k in KEYS:
            a = [p for p in s if p["date"] < SPLIT]; b = [p for p in s if p["date"] >= SPLIT]
            ca = spearman(np.array([p["v"][k] if k != "edge" else p["edge"] for p in a]), np.array([p["out"] for p in a]))
            cb = spearman(np.array([p["v"][k] if k != "edge" else p["edge"] for p in b]), np.array([p["out"] for p in b]))
            line.append(f"{k} {ca:+.2f}/{cb:+.2f}")
        print(f"   {name:24s} " + "  ".join(line))
    print("2. Across the candidates of each Friday (what the board ranks): mean rank correlation, 2009-17 / 2018-26")
    for k in KEYS:
        a = xs_ic(disc, lambda p: p["v"][k] if k != "edge" else p["edge"]); b = xs_ic(test, lambda p: p["v"][k] if k != "edge" else p["edge"])
        print(f"   {k:8s} {a[0]:+.3f} / {b[0]:+.3f}   (Fridays {a[1]}/{b[1]})")
    # weight search on discovery
    best = None
    grid = [w for w in itertools.product(range(0, 101, 10), repeat=5) if sum(w) == 100]
    for w in grid:
        wd = dict(zip(KEYS, w))
        if wd["fit"]:
            continue  # the fit proxy is the same for every candidate on a day: it can't rank them (see 1. for its value over time)
        ic = xs_ic(disc, lambda p: score(p, wd))[0]
        if np.isnan(ic):
            continue
        if best is None or ic > best[0]:
            best = (ic, wd)
    cands = {"heuristic 35/20/15/20/10": HEUR, "equal": {k: 20 for k in KEYS}, "fitted on 2009-17": best[1],
             "edge only": {"edge": 1, "pop": 0, "theta": 0, "history": 0, "fit": 0},
             "history only": {"edge": 0, "pop": 0, "theta": 0, "history": 1, "fit": 0},
             "fit only": {"edge": 0, "pop": 0, "theta": 0, "history": 0, "fit": 1}}
    print("3. Whole score: rank correlation across candidates, and the realised return/day of the board's top pick")
    for nm, w in cands.items():
        a = xs_ic(disc, lambda p: score(p, w))[0]; b = xs_ic(test, lambda p: score(p, w))[0]
        ta, tb = top1(disc, lambda p: score(p, w)), top1(test, lambda p: score(p, w))
        print(f"   {nm:26s} {str(w) if nm.startswith('fitted') else '':60s} IC {a:+.3f} / {b:+.3f}   top pick {ta:+.3f} / {tb:+.3f} %/day")
    print(f"   (average candidate: {np.mean([p['out'] for p in disc]):+.3f} / {np.mean([p['out'] for p in test]):+.3f} %/day)")
pickle.dump(rows, open(f"/tmp/bt/score_rows{'_fix' if FIX else ''}.pkl", "wb"))
