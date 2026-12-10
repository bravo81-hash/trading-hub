"""Guardrail check (10 Dec 2026, Grok's spec on PR 87): per family, results by VIX/VIX3M band (<0.90, 0.90-0.95,
0.95-1.00, >=1.00) and by SPX vs its 200-day average. Reads /tmp/bt/results.pkl and results_fix.pkl (run_structures.py)."""
import pickle
import sys
sys.path.insert(0, ".")
import numpy as np
from common import stats, block_ci, split

TS = [("<0.90", 0, .90), ("0.90-0.95", .90, .95), ("0.95-1.00", .95, 1.0), (">=1.00", 1.0, 9)]
S200 = [("< -10%", -99, -10), ("-10..-3%", -10, -3), ("-3..-1%", -3, -1), ("-1..0%", -1, 0), (">= 0", 0, 99)]
FAMS = ["A14 SPX 45", "A14 RUT 60", "F49 SPX", "F49 RUT", "Put BWB SPX 60", "Put BWB SPX 90", "Put BWB RUT 60",
        "Fly+call diag SPX 60", "Fly+call diag SPX 130", "Put cal SPX 45/75 ATM", "Call cal SPX 45/75 +30d"]


def row(tr, lab):
    if len(tr) < 8:
        return f"  {lab:10s} n={len(tr):4d}  (too few)"
    r = np.array([x["ret"] for x in tr]); dates = [x["date"] for x in tr]
    s = stats(r); lo, hi = block_ci(r, dates, n=500)
    a, b = split(dates)
    sb = stats(r[b]) if b.sum() else {"n": 0}
    late = f"{sb['avg']:+6.2f}% (n={sb['n']})" if sb["n"] >= 5 else "  -"
    return (f"  {lab:10s} n={s['n']:4d} avg {s['avg']:+6.2f}% CI[{lo:+6.2f},{hi:+6.2f}] win {100*s['win']:3.0f}% "
            f"p5 {s['p5']:+6.1f} cvar10 {s['cvar10']:+6.1f} | 2018-26 {late}")


for tag in ("", "_fix"):
    res = pickle.load(open(f"/tmp/bt/results{tag}.pkl", "rb"))
    print(f"\n######## model {'with tenor correction' if tag else 'as built'}")
    for f in FAMS:
        trs = res[f]["trades"]
        print(f"\n{f}  (all {len(trs)})  by VIX/VIX3M at entry")
        for lab, lo, hi in TS:
            print(row([x for x in trs if lo <= x["cond"]["ivts"] < hi], lab))
        if f.startswith(("A14", "F49", "Put BWB")):
            print(f"{f}  by SPX vs 200-day at entry")
            for lab, lo, hi in S200:
                print(row([x for x in trs if x["cond"]["raw"]["spx200_pct"] is not None and lo <= x["cond"]["raw"]["spx200_pct"] < hi], lab))

    print("\nSPX vs 200-day once both term-structure gates pass (VIX/VIX3M < 0.90, VIX9D/VIX < 0.96)")
    for f in ("A14 SPX 45", "A14 RUT 60", "F49 SPX", "Put BWB SPX 60"):
        g = [x for x in res[f]["trades"] if x["cond"]["ivts"] < 0.90 and (x["cond"]["raw"]["front_r"] or 9) < 0.96
             and x["cond"]["raw"]["spx200_pct"] is not None]
        print(f)
        print(row([x for x in g if x["cond"]["raw"]["spx200_pct"] >= 0], "at/above"))
        print(row([x for x in g if x["cond"]["raw"]["spx200_pct"] < 0], "below"))
