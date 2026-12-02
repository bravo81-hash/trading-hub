"""Evidence (I2): closed TimeEdge / TimeZone / Triple Cal / Flyagonal trades (OptionStrat history before June, ONE after)
against the market at entry, and the simplest skip rule per feature. Ported from OD desk/analytics.py:459.

Index and CBOE history come from `series(symbol, start)` (C4's index_daily when present). Small sample: every rule here
is a hypothesis to watch, not a proven filter.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .trades import CALENDAR_FAMILY

LOOKBACK = 252  # one year of sessions for z-scores
CBOE_TENORS = [("VIX9D", 9), ("VIX", 30), ("VIX3M", 93), ("VIX6M", 183), ("VIX1Y", 365)]
FEATURES = [
    ("vix_vix3m", "VIX / VIX3M", "higher = flatter / backwardated term structure"),
    ("vix9d_vix", "VIX9D / VIX", "higher = near-term fear above 30-day"),
    ("cont_z", "Contango z (VIX − VIX9D)", "low = front vol unusually high vs 30d"),
    ("vix", "VIX", ""),
    ("vix_chg5", "VIX 5-day change", "rising vol into entry"),
    ("vvix", "VVIX", "vol of vol"),
    ("spx_ret5", "SPX 5-day return %", ""),
    ("vrp", "VIX − realized 10d", "low = options cheap vs realized moves"),
    ("slope_15_22", "Term slope 15→22 DTE (pts)", "TimeEdge abort rule skips entries above 1.0"),
]


# from: OD desk/history.py:68 (cboe_curve_frame)
def cboe_curve_frame(series, start="2011-01-01"):
    """DataFrame date x [VIX9D..VIX1Y] (in vol points), only dates with VIX9D/VIX/VIX3M."""
    cols = {name: series(name, start) for name, _ in CBOE_TENORS}
    df = pd.DataFrame(cols)
    if df.empty or not {"VIX9D", "VIX", "VIX3M"} <= set(df.columns):
        return pd.DataFrame(columns=[n for n, _ in CBOE_TENORS])
    return df.dropna(subset=["VIX9D", "VIX", "VIX3M"])


# from: OD desk/analytics.py:69 (_cboe_interp_frame; not cached here)
def _cboe_interp_frame(series):
    """Arrays for maturity-matched interpolation: rows with the full 9d..1y CBOE curve."""
    df = cboe_curve_frame(series).dropna()
    return (df.index.tolist(), np.array([t for _, t in CBOE_TENORS], dtype=float) / 365.0,
            df[[n for n, _ in CBOE_TENORS]].to_numpy(dtype=float) / 100.0)


# from: OD desk/analytics.py:80 (_interp_rows)
def _interp_rows(tenors, vals, t):
    """Total-variance interpolation at maturity t (years), vectorised over every row."""
    if t <= tenors[0]:
        return vals[:, 0].copy()
    if t >= tenors[-1]:
        return vals[:, -1].copy()
    j = int(np.searchsorted(tenors, t))
    t1, t2 = tenors[j - 1], tenors[j]
    w1, w2 = vals[:, j - 1] ** 2 * t1, vals[:, j] ** 2 * t2
    w = w1 + (w2 - w1) * (t - t1) / (t2 - t1)
    return np.sqrt(np.maximum(w, 1e-12) / t)


# from: OD desk/analytics.py:459 (evidence)
def evidence(trades, files, series):
    df = cboe_curve_frame(series, "2024-01-01")
    vvix = series("VVIX", "2024-01-01")
    spx = series("SPX", "2024-01-01")
    if df.empty:
        return {"error": "No CBOE history yet (VIX9D/VIX/VIX3M in index_daily).", "status": "missing"}
    rv10 = None
    if len(spx) > 15:
        rv10 = (np.log(spx / spx.shift(1)).rolling(10).std() * math.sqrt(252) * 100)
    cz = (df["VIX"] - df["VIX9D"])
    czz = (cz - cz.rolling(LOOKBACK).mean().shift(1)) / cz.rolling(LOOKBACK).std().shift(1)
    dates = df.index.tolist()
    sd, st, sv = _cboe_interp_frame(series)
    slope = pd.Series((_interp_rows(st, sv, 22 / 365) - _interp_rows(st, sv, 15 / 365)) * 100, index=sd)

    def asof(s, d):
        if s is None or not len(s):
            return None
        s2 = s.loc[:d].dropna()
        return float(s2.iloc[-1]) if len(s2) else None

    def build(lag):
        rows = []
        for t in trades:
            if t["strategy"] not in CALENDAR_FAMILY or t["status"] != "Closed" or t["pnl"] is None or not t["opened"]:
                continue
            d = t["opened"].isoformat()
            idx = [x for x in dates if x <= d]
            if lag:
                idx = idx[:-lag]
            if len(idx) < 6:
                continue
            at = idx[-1]
            r0 = df.loc[at]
            r5 = df.loc[idx[-6]]
            feat = {
                "vix_vix3m": r0["VIX"] / r0["VIX3M"], "vix9d_vix": r0["VIX9D"] / r0["VIX"],
                "cont_z": asof(czz, at), "vix": r0["VIX"], "vix_chg5": r0["VIX"] - r5["VIX"],
                "vvix": asof(vvix, at), "spx_ret5": None, "vrp": None, "slope_15_22": asof(slope, at),
            }
            s_now, s_5 = asof(spx, at), asof(spx, idx[-6])
            if s_now and s_5:
                feat["spx_ret5"] = (s_now / s_5 - 1) * 100
            rv = asof(rv10, at)
            if rv:
                feat["vrp"] = r0["VIX"] - rv
            rows.append({**{k: (round(v, 4) if isinstance(v, float) else v) for k, v in feat.items()},
                         "date": d, "closed": t["closed"].isoformat() if t["closed"] else None, "strategy": t["strategy"],
                         "name": t["name"], "pnl": t["pnl"], "ret_pct": t["ret_pct"], "source": t["source"], "win": t["pnl"] > 0})
        return rows

    def features(ev):
        feats = []
        for key, label, hint in FEATURES:
            x = ev.dropna(subset=[key])
            if len(x) < 8:
                continue
            w, l = x[x.win], x[~x.win]
            best = None
            for side in ("above", "below"):
                for q in np.linspace(0.1, 0.9, 17):
                    thr = float(x[key].quantile(q))
                    skip = x[key] > thr if side == "above" else x[key] < thr
                    kept, skipped = x[~skip], x[skip]
                    if len(skipped) < 3 or len(kept) < 5:
                        continue
                    gain = -skipped.pnl.sum()  # P&L improvement from skipping those trades
                    cand = {"side": side, "threshold": round(thr, 3), "skipped": int(len(skipped)),
                            "skipped_losers": int((~skipped.win).sum()), "skipped_winners": int(skipped.win.sum()),
                            "pnl_skipped": round(float(skipped.pnl.sum()), 0), "pnl_kept": round(float(kept.pnl.sum()), 0)}
                    if best is None or gain > -best["pnl_skipped"]:
                        best = cand
            feats.append({"key": key, "label": label, "hint": hint, "n": int(len(x)), "win_n": int(len(w)), "loss_n": int(len(l)),
                          "win_median": None if not len(w) else round(float(w[key].median()), 3),
                          "loss_median": None if not len(l) else round(float(l[key].median()), 3),
                          "best_rule": best})
        return feats

    rows = build(0)
    if not rows:
        return {"error": "No closed calendar-family trades found in the journal files.", "files": files}
    ev = pd.DataFrame(rows)
    prior = build(1)
    nd = pd.DataFrame(prior)
    by = ev.groupby("strategy").agg(n=("pnl", "size"), wins=("win", "sum"), pnl=("pnl", "sum")).reset_index()
    return {"files": files, "n": len(ev), "trades": ev.sort_values("date").to_dict("records"),
            "features": features(ev), "by_strategy": by.to_dict("records"),
            "next_day": {"n": len(nd), "trades": nd.sort_values("date").to_dict("records"), "features": features(nd)} if prior else None,
            "note": "Entry-day values use the close of the session the trade was opened in (entries are within the last hour). "
                    "Small sample: treat any rule as a hypothesis to watch, not a proven filter. "
                    "This tab counts OptionStrat trades before ONE took over as well as ONE trades; the Journal lists ONE trades only, so its totals differ."}
