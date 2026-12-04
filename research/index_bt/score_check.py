"""Score the proposed weights against the heuristic on the 2018-2026 entries (never used to pick them):
ranking (cross-sectional), the top pick, and whether the score level says when to trade (within each structure)."""
import pickle, sys
sys.path.insert(0, ".")
import numpy as np
from common import SPLIT
FIX = "--fix" in sys.argv
rows = pickle.load(open(f"/tmp/bt/score_rows{'_fix' if FIX else ''}.pkl", "rb"))
KEYS = ["edge", "pop", "theta", "history", "fit"]
W = {"heuristic": dict(edge=35, pop=20, theta=15, history=20, fit=10),
     "proposed": dict(edge=15, pop=0, theta=30, history=35, fit=20),
     "proposed, no edge": dict(edge=0, pop=0, theta=35, history=40, fit=25)}

def score(p, w):
    have = {k: p["v"][k] for k in KEYS if not np.isnan(p["v"][k])}
    tw = sum(w[k] for k in have) or 1
    return 100 * sum(w[k] * v for k, v in have.items()) / tw

def rk(a): return np.argsort(np.argsort(a)).astype(float)
def sp(x, y): return float(np.corrcoef(rk(x), rk(y))[0, 1])

for label, sel in (("single-expiry put shapes", lambda p: p["reliable"]), ("all structures", lambda p: True)):
    sub = [p for p in rows if sel(p)]
    for per, f in (("2009-17", lambda p: p["date"] < SPLIT), ("2018-26", lambda p: p["date"] >= SPLIT)):
        s = [p for p in sub if f(p)]
        g = {}
        for p in s: g.setdefault(p["date"], []).append(p)
        print(f"{label} {per}: average candidate {np.mean([p['out'] for p in s]):+.3f} %/day")
        for nm, w in W.items():
            ics = [sp(np.array([score(p, w) for p in ps]), np.array([p["out"] for p in ps])) for ps in g.values() if len(ps) >= 3]
            top = np.mean([max(ps, key=lambda p: score(p, w))["out"] for ps in g.values()])
            ts = []
            for name in {p["name"] for p in s}:
                q = [p for p in s if p["name"] == name]
                ts.append(sp(np.array([score(p, w) for p in q]), np.array([p["out"] for p in q])))
            # trade only when the score is in the top half of its structure's own past scores (2009-17 median as the line)
            print(f"   {nm:18s} rank IC {np.nanmean(ics):+.3f}  top pick {top:+.3f} %/day  over-time IC (mean of structures) {np.nanmean(ts):+.3f}")
