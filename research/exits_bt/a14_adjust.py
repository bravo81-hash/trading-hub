"""A14 adjustments: does re-centring the tent (same lots, same expiry) help, on top of the card exits?
Uses review/backtest.py a14_managed (close the tent, reopen the desk's shape around today's close).
The live rule (delta beyond +-3 a lot, under +3%, never at 21 DTE or less) is approximated by a 1.5% index move from
the tent's centre (about what moves an SPX id 3 deltas a lot), no adjustment inside 22 DTE. Gated entries only."""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "index_bt"))
import numpy as np  # noqa: E402
import data  # noqa: E402
from trading_hub.review import backtest as bt  # noqa: E402

D = data.load()

import inspect, textwrap  # an up-only variant of a14_managed: re-centre only when the index has risen (shorts up)
_src = inspect.getsource(bt.a14_managed).replace("def a14_managed(", "def a14_up_only(").replace(
    "off = recenter is not None and abs(D[u][i] / centre - 1) * 100 >= recenter",
    "off = recenter is not None and (D[u][i] / centre - 1) * 100 >= recenter")
assert "(D[u][i] / centre - 1) * 100 >= recenter" in _src
_ns = {**bt.__dict__}
exec(_src, _ns)
a14_up_only = _ns["a14_up_only"]


def entries(u, dte):
    out = []
    for i0, d0 in enumerate(D["date"]):
        if d0.weekday() != 4 or i0 < 21:
            continue
        if bt._span(D, i0, d0 + dt.timedelta(days=dte)) is None:
            continue
        out.append(i0)
    return out


VARS = [
    ("no adjustments, hold to stop", dict(recenter=None, decide=None)),
    ("re-centre at 1.5% move, >21 DTE (≈ live rule)", dict(recenter=1.5, decide=None, min_dte=22)),
    ("re-centre at 2.5% move, >21 DTE", dict(recenter=2.5, decide=None, min_dte=22)),
    ("re-centre at 1.5% move, >11 DTE", dict(recenter=1.5, decide=None, min_dte=11)),
    ("re-centre at 1.5%, max 1 adjustment", dict(recenter=1.5, decide=None, min_dte=22, max_adj=1)),
    ("exit at -6 instead (no adjust)", dict(recenter=None, decide=-6, min_dte=999)),
    ("UP ONLY: shorts up after a 1.5% rise, >21 DTE", dict(recenter=1.5, decide=None, min_dte=22, up=True)),
    ("UP ONLY: shorts up after a 2.5% rise, >21 DTE", dict(recenter=2.5, decide=None, min_dte=22, up=True)),
]
for u in ("SPX", "RUT"):
    ii = entries(u, 49)
    g = np.array([D["vix"][i] / D["vix3m"][i] < 0.90 and D["vix9d_raw"][i] / D["vix"][i] < 0.96 for i in ii])
    dates = np.array([D["days"][i] for i in ii])
    print(f"\n== A14 {u} 49 DTE, gated entries n={g.sum()}  (card: +7 / -20 / 7 DTE / pace)")
    for name, kw in VARS:
        kw = dict(kw)
        f = a14_up_only if kw.pop('up', False) else bt.a14_managed
        res = f(D, u, 49, tp=7, sl=20, time_dte=7, pace=(21, 0.2), **kw)
        assert len(res) == len(ii)
        r = np.array([x[0] for x in res])[g]; d = np.array([x[1] for x in res])[g]; n = np.array([x[3] for x in res])[g]
        b = dates[g] >= "2018-01-01"
        print(f"  {name:46s} avg {r.mean():+5.2f}%  09-17 {r[~b].mean():+5.2f}  18-26 {r[b].mean():+5.2f}  /day {100*r.sum()/d.sum():+5.1f}bp "
              f" p5 {np.percentile(r,5):+6.1f} worst {r.min():+6.1f}  adj/trade {n.mean():.2f}")
