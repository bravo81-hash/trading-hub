"""Do HYG/IEF or MOVE add anything once the term-structure gates are applied? Entries passing VIX/VIX3M < 0.90 and
VIX9D/VIX < 0.96; within them, skip the 2009-17 worst tercile of each credit/bond-vol reading and score 2018-26."""
import pickle, sys
sys.path.insert(0, "."); sys.path.insert(0, "../research/index_bt")
import numpy as np
import data, features
from common import SPLIT, diff_ci
FIX = "--fix" in sys.argv
D = data.load(); F = features.build(D)
res = pickle.load(open(f"/tmp/bt/results{'_fix' if FIX else ''}.pkl", "rb"))
for name in ["A14 SPX 45", "A14 RUT 60", "F49 SPX", "F49 RUT", "Put BWB SPX 60", "Put cal SPX 45/75 ATM", "Call cal SPX 45/75 +30d", "Fly+call diag SPX 60"]:
    T = res[name]["trades"]
    r = np.array([t["ret"] for t in T]); i0 = np.array([t["i0"] for t in T]); dates = np.array([t["date"] for t in T])
    g = (F["ivts"][i0] < 0.90) & (F["front"][i0] < 0.96)
    disc, test = (dates < SPLIT) & g, (dates >= SPLIT) & g
    print(f"{name:24s} gated: 09-17 avg {r[disc].mean():+.2f} (n {disc.sum()}), 18-26 avg {r[test].mean():+.2f} (n {test.sum()}); ungated 18-26 {r[dates >= SPLIT].mean():+.2f}")
    for fk in ("hyg_ief_20d", "hyg_ief_vs50", "move", "move_pct", "move_20d", "move_vix"):
        x = F[fk][i0]; ok = ~np.isnan(x)
        cuts = np.percentile(x[disc & ok], [100 / 3, 200 / 3]); terc = np.digitize(x, cuts)
        w = int(np.argmin([r[disc & ok & (terc == k)].mean() for k in range(3)]))
        ts = test & ok; skip = terc == w
        gain = r[ts & ~skip].mean() - r[ts].mean()
        lo, hi = diff_ci(r[ts], skip[ts], dates[ts])
        print(f"    + skip {['low','mid','high'][w]:4s} {fk:13s}: 18-26 gain {gain:+.2f}  CI skipped-kept [{lo:+.2f},{hi:+.2f}] {'HOLDS' if gain > 0 and hi < 0 else ''}")
