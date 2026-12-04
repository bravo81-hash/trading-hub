"""A14: a hard stop that fires only when the term structure is stressed (VIX/VIX3M at or above a line that day),
against the plain -20% stop and no stop. Gated entries, saved paths."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np  # noqa: E402
import index_exits as X  # noqa: E402


def cond_exit(p, line, sl=20):
    r = p["ret"].copy()
    hit = (r <= -sl) & (p["ivts"] >= line)
    q = dict(p)
    # an exit that only exists on stressed days: emulate with stop_fn-like masking through the regime switch
    base = X.exit_of({**q}, tp=7, time_dte=7, pace=(21, 0.2))
    k_stop = np.flatnonzero(hit[1:])
    if len(k_stop):
        k = k_stop[0] + 1
        # did the card exit earlier?
        if base[1] > p["held"][k] or (base[1] == p["held"][k] and base[2] != "stop"):
            return float(r[k]), max(int(p["held"][k]), 1), "cstop"
    return base


for name in ("A14 SPX 49", "A14 RUT 49"):
    ps = [p for p in X.P[name] if X.gate(p, "gated")]
    d = np.array([p["date"] for p in ps]); b = d >= X.SPLIT
    print(f"== {name} gated n={len(ps)}")
    for label, fn in [("stop -20 always (now)", lambda p: X.exit_of(p, tp=7, sl=20, time_dte=7, pace=(21, 0.2))),
                      ("no stop", lambda p: X.exit_of(p, tp=7, time_dte=7, pace=(21, 0.2))),
                      ("-20 only if VIX/VIX3M >= 0.95", lambda p: cond_exit(p, 0.95)),
                      ("-20 only if VIX/VIX3M >= 1.00", lambda p: cond_exit(p, 1.00)),
                      ("-30 only if VIX/VIX3M >= 0.95", lambda p: cond_exit(p, 0.95, 30))]:
        res = [fn(p) for p in ps]
        r = np.array([x[0] for x in res])
        print(f"  {label:32s} avg {r.mean():+5.2f}  09-17 {r[~b].mean():+5.2f}  18-26 {r[b].mean():+5.2f}  p5 {np.percentile(r,5):+6.1f} "
              f"worst {r.min():+6.1f} cvar5 {np.sort(r)[:len(r)//20].mean():+6.1f}")
