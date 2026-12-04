"""Backtest every Index structure on Friday entries since late 2009 with one pre-declared exit rule each
(chosen before looking at results; the small grid in grid.py is a sensitivity check only). Saves results.pkl."""
import pickle
import sys
sys.path.insert(0, ".")
import numpy as np
import data, engine as E, structures as S
from common import stats, block_ci, split, fmt
from trading_hub.review import backtest as bt

D = data.load()
if "--fix" in sys.argv:
    E.term_fix(True)
    print("(term-structure correction ON)")

def a14_spec(u, dte):
    def risk(tr):
        K = [l[2] for l in tr.legs]
        return max(K[1] - K[2] - (K[0] - K[1]) + tr.v0, tr.v0, 0.05)
    return dict(build=lambda i: S.a14(D, u, i, dte), rule=dict(tp=7 if dte > 21 else 5, sl=20, time_dte=7), risk=risk)

def f49_spec(u):
    def mk(i):
        return S.f49(D, u, i)
    return dict(build=mk, rule=dict(tp=7, time_dte=14), below_short=True)

SPECS = {
    "A14 SPX 45": ("SPX", a14_spec("SPX", 45)),
    "A14 RUT 60": ("RUT", a14_spec("RUT", 60)),
    "F49 SPX": ("SPX", f49_spec("SPX")),
    "F49 RUT": ("RUT", f49_spec("RUT")),
    "Put BWB SPX 60": ("SPX", dict(build=lambda i: S.put_bwb(D, "SPX", i, 60), rule=dict(tp=10, time_dte=21))),
    "Put BWB SPX 90": ("SPX", dict(build=lambda i: S.put_bwb(D, "SPX", i, 90), rule=dict(tp=10, time_dte=21))),
    "Put BWB RUT 60": ("RUT", dict(build=lambda i: S.put_bwb(D, "RUT", i, 60), rule=dict(tp=10, time_dte=21))),
    "Fly+call diag SPX 130": ("SPX", dict(build=lambda i: S.fly_diag(D, "SPX", i, 130, 30), rule=dict(tp=10, time_dte=60))),
    "Fly+call diag SPX 60": ("SPX", dict(build=lambda i: S.fly_diag(D, "SPX", i, 60, 30), rule=dict(tp=10, time_dte=21))),
    "Put cal SPX 45/75 -40d": ("SPX", dict(build=lambda i: S.calendar(D, "SPX", i, 45, 30, -0.40, "P"), rule=dict(tp=15, sl=25, time_dte=14))),
    "Put cal SPX 45/75 ATM": ("SPX", dict(build=lambda i: S.calendar(D, "SPX", i, 45, 30, -0.50, "P"), rule=dict(tp=15, sl=25, time_dte=14))),
    "Call cal SPX 45/75 +30d": ("SPX", dict(build=lambda i: S.calendar(D, "SPX", i, 45, 30, 0.30, "C"), rule=dict(tp=15, sl=25, time_dte=14))),
    "Put cal RUT 45/75 -40d": ("RUT", dict(build=lambda i: S.calendar(D, "RUT", i, 45, 30, -0.40, "P"), rule=dict(tp=15, sl=25, time_dte=14))),
}

def backtest(name, u, spec, entries=None):
    out = []
    for i in entries or E.fridays(D):
        legs = spec["build"](i)
        if legs is None:
            continue
        tr = E.Trade(D, u, i, legs, name)
        risk = spec["risk"](tr) if "risk" in spec else None
        fn = None
        if spec.get("below_short"):
            ks = legs[1][2]
            fn = lambda j, ks=ks: D[u][j] < ks
        r = E.run(tr, risk=risk, stop_fn=fn, **spec["rule"])
        if r is None:
            continue
        r.update(i0=i, date=D["days"][i], cond=bt._cond(D, u, i), v0=tr.v0, S0=tr.S0, legs=legs)
        out.append(r)
    return out

if __name__ == "__main__":
    res = {}
    for name, (u, spec) in SPECS.items():
        rs = backtest(name, u, spec)
        res[name] = {"u": u, "rule": spec["rule"], "trades": rs}
        r = np.array([x["ret"] for x in rs]); d = np.array([x["held"] for x in rs]); dates = [x["date"] for x in rs]
        lo, hi = block_ci(r, dates)
        a, b = split(dates)
        print(f"{name:24s} {fmt(stats(r, d))} CI[{lo:+.2f},{hi:+.2f}] risk med ${np.median([x['risk'] for x in rs]):,.0f}")
        print(f"{'  2009-17':24s} {fmt(stats(r[a], d[a]))}\n{'  2018-26':24s} {fmt(stats(r[b], d[b]))}")
    pickle.dump(res, open("/tmp/bt/results%s.pkl" % ("_fix" if "--fix" in sys.argv else ""), "wb"))
