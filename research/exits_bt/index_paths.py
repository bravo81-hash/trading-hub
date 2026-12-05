"""Daily P&L paths (% of max loss, after costs) for the Index structures whose model was checked against quotes
(A14, F49, put BWB), every Friday since Oct 2009, held to expiry. Exit rules are then applied to the saved paths
(index_exits.py), so every rule is scored on the same trades. Model prices, not fills."""
import pickle
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "index_bt"))
import numpy as np  # noqa: E402
import data, engine as E, structures as S  # noqa: E402

D = data.load()


def a14_risk(tr):
    K = [l[2] for l in tr.legs]
    return max(K[1] - K[2] - (K[0] - K[1]) + tr.v0, tr.v0, 0.05)


SPECS = {
    "A14 SPX 49": ("SPX", lambda i: S.a14(D, "SPX", i, 49), a14_risk),
    "A14 RUT 49": ("RUT", lambda i: S.a14(D, "RUT", i, 49), a14_risk),
    "F49 SPX": ("SPX", lambda i: S.f49(D, "SPX", i), None),
    "F49 RUT": ("RUT", lambda i: S.f49(D, "RUT", i), None),
    "Put BWB SPX 60": ("SPX", lambda i: S.put_bwb(D, "SPX", i, 60), None),
    "Put BWB SPX 90": ("SPX", lambda i: S.put_bwb(D, "SPX", i, 90), None),
    "Put BWB RUT 60": ("RUT", lambda i: S.put_bwb(D, "RUT", i, 60), None),
}


def paths(name):
    u, build, riskf = SPECS[name]
    out = []
    for i in E.fridays(D):
        legs = build(i)
        if legs is None:
            continue
        tr = E.Trade(D, u, i, legs, name)
        I = tr.path(0)
        if I is None:
            continue
        risk = (riskf(tr) if riskf else tr.max_loss()) * 100
        v = tr.value(I)
        c = E.cost(u, tr.n_contracts, tr.S0, D)
        pnl = (v - v[0]) * 100 - 2 * c
        pnl[0] += c
        held = np.array([(D["date"][j] - D["date"][i]).days for j in I])
        dleft = np.array([(tr.first - D["date"][j]).days for j in I])
        out.append({"date": D["days"][i], "ret": 100 * pnl / risk, "held": held, "dleft": dleft, "S": D[u][I],
                    "S0": tr.S0, "short": legs[1][2], "upper": legs[0][2], "lower": legs[2][2],
                    "ivts": D["vix"][I] / D["vix3m"][I], "front": D["vix9d_raw"][I] / D["vix"][I],
                    "sma20": D[u + "_sma20"][I], "risk": risk})
    return out


if __name__ == "__main__":
    res = {n: paths(n) for n in SPECS}
    for n, p in res.items():
        print(n, len(p), p[0]["date"], p[-1]["date"])
    pickle.dump(res, open("/tmp/bt/exit_paths.pkl", "wb"))
