"""Entry-day readings for the filter tests: the A14 backtest's conditions plus credit (HYG/IEF) and bond vol (MOVE).
External series are lagged one session (known at the previous close)."""
import numpy as np
import pandas as pd


def _pct_rank(x, w=252):
    s = pd.Series(x)
    return s.rolling(w, min_periods=200).apply(lambda a: (a[:-1] < a[-1]).mean() * 100, raw=True).to_numpy()


def build(D):
    if "F" in D:
        return D["F"]
    n = len(D["days"])
    hi = D["x_HYGadj"] / D["x_IEF"]
    s = pd.Series(hi)
    F = {
        "vix": D["vix"] * 100,
        "ivts": D["vix"] / D["vix3m"],
        "front": D["vix9d_raw"] / D["vix"],
        "vvix": D["vvix"],
        "skew": D["skew"],
        "vix_pct": D["vix_pct"],
        "spx200": 100 * (D["SPX"] / D["SPX_sma200"] - 1),
        "spx20": 100 * (D["SPX"] / D["SPX_sma20"] - 1),
        "rut20": 100 * (D["RUT"] / D["RUT_sma20"] - 1),
        "vrp_spx": D["vix"] * 100 - 100 * D["SPX_rv20"],
        "vrp_rut": D["rvx"] * 100 - 100 * D["RUT_rv20"],
        "season": D["season"],
        "hyg_ief_20d": 100 * (s / s.shift(20) - 1).to_numpy(),
        "hyg_ief_vs50": 100 * (s / s.rolling(50).mean() - 1).to_numpy(),
        "move": D["x_MOVE"],
        "move_pct": _pct_rank(D["x_MOVE"]),
        "move_20d": 100 * (pd.Series(D["x_MOVE"]) / pd.Series(D["x_MOVE"]).shift(20) - 1).to_numpy(),
        "move_vix": D["x_MOVE"] / (D["vix"] * 100),
    }
    D["F"] = {k: np.asarray(v, float) for k, v in F.items()}
    return D["F"]
