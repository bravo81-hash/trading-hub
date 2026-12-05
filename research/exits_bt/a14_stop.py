"""A14: does the -20% hard stop pay for itself? Tail and ladder-drawdown view of the stop variants, gated entries.
Drawdown: one id opened every gated Friday, each the same risk; equity = running sum of closed returns by exit date,
in units of one id's risk (x 1.5% NAV / 20 for the NAV cost at the approved size)."""
import datetime as dt
import pickle
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "index_bt"))
import numpy as np  # noqa: E402
from index_exits import P, exit_of, gate, SPLIT  # noqa: E402
from common import RNG  # noqa: E402

BASE = dict(tp=7, time_dte=7, pace=(21, 0.2))
VARS = [("stop -20 (now)", dict(sl=20)), ("stop -30", dict(sl=30)), ("stop -40", dict(sl=40)), ("stop -50", dict(sl=50)),
        ("no stop", {}), ("no stop + exit VIX/VIX3M>=1.0", dict(regime=1.0)),
        ("stop -40 + exit VIX/VIX3M>=1.0", dict(sl=40, regime=1.0)),
        ("stop -30 + exit VIX/VIX3M>=1.0", dict(sl=30, regime=1.0))]


def run(name, g="gated"):
    ps = [p for p in P[name] if gate(p, g)]
    base = None
    print(f"\n== {name} ({g}, n={len(ps)})")
    for vn, v in VARS:
        res = [exit_of(p, **BASE, **v) for p in ps]
        r = np.array([x[0] for x in res])
        ex = [dt.date.fromisoformat(p["date"]) + dt.timedelta(days=x[1]) for p, x in zip(ps, res)]
        o = np.argsort(ex)
        eq = np.cumsum(r[o])
        dd = (np.maximum.accumulate(eq) - eq).max()
        dates = np.array([p["date"] for p in ps])
        b = dates >= SPLIT
        if base is None:
            base = r
        # quarter-block CI of the mean difference vs the current rule
        keys = np.array([d[:4] + str((int(d[5:7]) - 1) // 3) for d in dates]); uk = np.unique(keys)
        idx = [np.flatnonzero(keys == k) for k in uk]
        diffs = [np.mean((r - base)[np.concatenate([idx[j] for j in RNG.integers(0, len(uk), len(uk))])]) for _ in range(1000)]
        lo, hi = np.percentile(diffs, [2.5, 97.5])
        print(f"  {vn:32s} avg {r.mean():+5.2f}% (vs now {r.mean()-base.mean():+5.2f} [{lo:+.2f},{hi:+.2f}]) 18-26 {r[b].mean():+5.2f} "
              f"| worst {r.min():+6.1f} cvar5 {np.sort(r)[:len(r)//20].mean():+6.1f} | ladder max DD {dd:5.0f}% of 1 id = {dd*1.5/20:4.1f}% NAV"
              f" | trades losing >30%: {100*(r<-30).mean():.1f}%")


for n in ("A14 SPX 49", "A14 RUT 49"):
    run(n)
