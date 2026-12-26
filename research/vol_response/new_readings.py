"""Nine volatility readings the hub doesn't use, tried on the index trades (27 Dec 2026). Declared before looking.

For each trade and reading: the worst third of 2009-17 is skipped and the rest scored on 2018-26, on both volatility models of
research/index_bt. `scare` prints the one that held for F49 in detail, with its neighbours.

Run from research/index_bt/ after run_structures.py (with and without --fix), which leaves its trades in /tmp/bt:
  DESK_DB=COPY.db PYTHONPATH=.:../../backend python ../vol_response/new_readings.py > ../vol_response/new_readings.txt
"""
from __future__ import annotations

import pickle

import data
import features
import numpy as np
import pandas as pd
from common import SPLIT, diff_ci

TRADES = ("A14 SPX 45", "A14 RUT 60", "F49 SPX", "F49 RUT", "Put BWB SPX 60", "Put BWB SPX 90")


def readings(D: dict) -> dict[str, pd.Series]:
    n = len(D["days"])
    vix, v3, spx = pd.Series(D["vix"] * 100), pd.Series(D["vix3m"] * 100), pd.Series(D["SPX"])
    ret, term = np.log(spx / spx.shift(1)), vix / v3
    rv = lambda k: ret.rolling(k).std() * np.sqrt(252) * 100  # noqa: E731
    v6 = data.series("VIX6M").reindex(D["days"]).ffill().reset_index(drop=True)
    # a forecast of the next 21 sessions' volatility from the last 5, 21 and 63, refitted monthly on finished months only
    X, y = np.c_[np.ones(n), rv(5), rv(21), rv(63)], (np.sqrt((ret ** 2).rolling(21).mean() * 252) * 100).shift(-21).to_numpy()
    forecast, b = np.full(n, np.nan), None
    for i in range(400, n):
        if b is None or i % 21 == 0:
            k = np.isfinite(X[:i - 21]).all(1) & np.isfinite(y[:i - 21])
            b = np.linalg.lstsq(X[:i - 21][k], y[:i - 21][k], rcond=None)[0]
        forecast[i] = X[i] @ b
    since, c = [], 252
    for r in term:
        c = 0 if r >= 1 else min(c + 1, 252)
        since.append(c)
    return {"VIX/VIX3M, change in 5 days": term - term.shift(5), "VIX, change in 10 days": vix / vix.shift(10) - 1, "days since inversion": pd.Series(since),
            "VIX3M/VIX6M": v3 / v6, "RVX/VIX": pd.Series(D["rvx"] / D["vix"]), "RV5/RV21": rv(5) / rv(21), "VVIX/VIX": pd.Series(D["vvix"]) / vix,
            "VIX less forecast": vix - forecast, "VIX / 60-day high": vix / vix.rolling(60).max()}


def main() -> None:
    D = data.load()
    F, R = features.build(D), readings(D)
    for model in ("", "_fix"):
        with open(f"/tmp/bt/results{model}.pkl", "rb") as f:
            res = pickle.load(f)
        for name in TRADES:
            T = res[name]["trades"]
            r, i0, day = (np.array([t[k] for t in T]) for k in ("ret", "i0", "date"))
            gated = (F["ivts"][i0] < .9) & (F["front"][i0] < .96)
            for label, g in (("all", np.ones(len(r), bool)), ("gated", gated)):
                for k, x in R.items():
                    x = x.to_numpy()[i0]
                    ok = np.isfinite(x) & g
                    old, new = ok & (day < SPLIT), ok & (day >= SPLIT)
                    third = np.digitize(x, np.percentile(x[old], [100 / 3, 200 / 3]))
                    skip = third == int(np.argmin([r[old & (third == j)].mean() for j in range(3)]))
                    lo, hi = diff_ci(r[new], skip[new], day[new])
                    held = hi < 0 and r[new & ~skip].mean() > r[new].mean()
                    print(f"{model or 'std':5}{name:15} {label:6}{k:29} kept {r[new & ~skip].mean():+.2f}% skipped {r[new & skip].mean():+.2f}%"
                          f"  difference {lo:+.1f} to {hi:+.1f}{'  HELD' if held else ''}")
        vix = pd.Series(D["vix"])
        for name in ("F49 SPX", "F49 RUT"):
            T = res[name]["trades"]
            r, i0, day = (np.array([t[k] for t in T]) for k in ("ret", "i0", "date"))
            for look in (40, 60, 90):
                x = (vix / vix.rolling(look).max()).to_numpy()[i0]
                ok = (F["ivts"][i0] < 1) & np.isfinite(x) & (day >= SPLIT)
                print(f"{model or 'std':5}{name} scare, {look} sessions: " + " | ".join(f"under {c:.0%} {r[ok & (x < c)].mean():+.1f}%, over {r[ok & (x >= c)].mean():+.1f}%" for c in (.65, .7, .75)))


if __name__ == "__main__":
    main()
