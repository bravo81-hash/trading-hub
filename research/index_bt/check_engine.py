"""The engine must reproduce review/backtest.py's A14 numbers on the same shape and rule."""
import sys; sys.path.insert(0, ".")
import numpy as np
import data, engine as E, structures as S
from trading_hub.review import backtest as bt
D = data.load()
P = bt.a14_paths(D, "SPX", 45)
old = {p["i0"]: bt.exit_at(p, tp=7, sl=20, time_dte=7)[0] for p in P}
diff = []
for i in list(old)[::10]:
    tr = E.Trade(D, "SPX", i, S.a14(D, "SPX", i, 45))
    K = [l[2] for l in tr.legs]
    risk = max(K[1] - K[2] - (K[0] - K[1]) + tr.v0, tr.v0, 0.05)
    r = E.run(tr, tp=7, sl=20, time_dte=7, risk=risk)
    diff.append(r["ret"] - old[i])
print("max |diff| engine vs backtest.py:", np.abs(diff).max(), "n", len(diff))
tr = E.Trade(D, "SPX", i, S.a14(D, "SPX", i, 45)); K=[l[2] for l in tr.legs]
print("engine max loss", tr.max_loss(), "formula", max(K[1]-K[2]-(K[0]-K[1])+tr.v0, tr.v0))
