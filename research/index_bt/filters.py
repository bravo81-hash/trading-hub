"""Filter tests with an out-of-sample check. For each structure and reading: tercile cut points and the worst tercile
are chosen on 2009-2017 entries only; the rule 'skip entries in that tercile' is then scored on 2018-2026 entries.
Uncertainty: quarter-block bootstrap of (avg return of skipped - avg of kept) in the test years.
Usage: python filters.py [--fix]   (reads /tmp/bt/results[_fix].pkl from run_structures.py)"""
import pickle
import sys
sys.path.insert(0, ".")
import numpy as np
import data, features
from common import SPLIT, diff_ci

FIX = "--fix" in sys.argv
D = data.load()
F = features.build(D)
res = pickle.load(open(f"/tmp/bt/results{'_fix' if FIX else ''}.pkl", "rb"))
STRUCTS = ["A14 SPX 45", "A14 RUT 60", "F49 SPX", "F49 RUT", "Put BWB SPX 60", "Put BWB SPX 90",
           "Put cal SPX 45/75 ATM", "Call cal SPX 45/75 +30d", "Fly+call diag SPX 60"]


rows = []
for name in STRUCTS:
    T = res[name]["trades"]
    r = np.array([t["ret"] for t in T]); dd = np.array([t["held"] for t in T])
    i0 = np.array([t["i0"] for t in T]); dates = np.array([t["date"] for t in T])
    disc, test = dates < SPLIT, dates >= SPLIT
    u = res[name]["u"]
    for fk, fv in F.items():
        if (fk == "vrp_spx" and u == "RUT") or (fk == "vrp_rut" and u == "SPX") or (fk == "rut20" and u == "SPX") or (fk == "spx20" and u == "RUT"):
            continue
        x = fv[i0]
        ok = ~np.isnan(x)
        dsel = disc & ok
        if dsel.sum() < 150:
            continue
        cuts = np.percentile(x[dsel], [100 / 3, 200 / 3])
        terc = np.digitize(x, cuts)
        means = [r[dsel & (terc == k)].mean() for k in range(3)]
        worst = int(np.argmin(means))
        skip = terc == worst
        tsel = test & ok
        rt, st = r[tsel], skip[tsel]
        tm = [r[tsel & (terc == k)].mean() for k in range(3)]
        lo, hi = diff_ci(rt, st, dates[tsel])
        rows.append(dict(s=name, f=fk, cuts=cuts, worst=worst, d_means=means, t_means=tm,
                         d_gain=r[dsel & ~skip].mean() - r[dsel].mean(), t_gain=rt[~st].mean() - rt.mean(),
                         t_lo=lo, t_hi=hi, t_kept_per_day=rt[~st].sum() / dd[tsel][~st].sum(), t_all_per_day=rt.sum() / dd[tsel].sum()))

lab = ["low", "mid", "high"]
print(f"model: {'term-corrected' if FIX else 'as built'}.  'skip' = tercile with the worst 2009-17 average; test = 2018-26")
print(f"{'structure':24s} {'reading':13s} {'skip':5s} {'cuts':>15s} | 09-17 avg by tercile     | 18-26 avg by tercile     | gain 09-17 / 18-26 | 90% CI skipped-kept 18-26 | verdict")
for x in rows:
    holds = x["t_gain"] > 0 and x["t_hi"] < 0
    weak = x["t_gain"] > 0 and not holds
    v = "HOLDS" if holds else ("weak" if weak else "fails")
    print(f"{x['s']:24s} {x['f']:13s} {lab[x['worst']]:5s} {x['cuts'][0]:7.3g}/{x['cuts'][1]:<7.3g} | "
          + " ".join(f"{m:+6.2f}" for m in x["d_means"]) + "   | " + " ".join(f"{m:+6.2f}" for m in x["t_means"])
          + f"   | {x['d_gain']:+5.2f} / {x['t_gain']:+5.2f}     | [{x['t_lo']:+6.2f},{x['t_hi']:+6.2f}]        | {v}")
pickle.dump(rows, open(f"/tmp/bt/filters{'_fix' if FIX else ''}.pkl", "wb"))
