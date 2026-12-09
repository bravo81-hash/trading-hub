"""Walk-forward (out-of-sample) evidence and a backtest of the app's own calls.

For each calendar year Y (after at least `min_years` of history):
  * evidence for Y is built only from signals whose 20-day forward window ended
    before 1 Jan Y, with each stock's "normal" 20-day return also measured on
    those earlier bars only (expanding window);
  * the app's real `evaluate()` is run on every bar of Y with that evidence
    (features are causal, so row i only sees bars <= i);
  * calls are kept at least `dedupe` bars apart per stock, side and setup, and
    scored by the next 20 trading days vs that stock's normal 20-day return
    as known on the call's day (expanding: only windows that had closed by then)
    and vs SPY;
  * a call feeds later evidence and the reliability only once its 20-day
    window has closed (a late-December call settles in January: it waits a year).
The reliability factor for year Y = realised / predicted edge of the earlier
out-of-sample long calls settled before 1 Jan Y (clipped 0..1), so even the
grade rescaling uses only the past. 9 Dec (Gemini audit): the normal used to be
the full-history average, which let later years into earlier calls' excess. Live points use the full history; this module supplies the OOS numbers
shown beside them.

Survivor bias applies: the stocks are today's lists, with today's market caps.
Research and education only.
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd

from .engine import LEARN_PATTERNS, evaluate, evidence_map
from .evidence import summarise

LONG_CODES = ("BRK26", "MA50", "WASH")
BEAR_CODES = ("QUIET", "FAIL")


# from: pv scanner/backtest.py:35
def _stats(x: np.ndarray, fwd: np.ndarray | None = None, spy_x: np.ndarray | None = None) -> dict:
    x = np.asarray(x, dtype=float)
    n = int(len(x))
    if n == 0:
        return {"n": 0, "edge": None, "hit": None, "t": None, "vs_spy": None}
    sd = float(np.std(x, ddof=1)) if n > 1 else np.nan
    out = {"n": n, "edge": round(float(np.mean(x)), 3), "hit": round(float((x > 0).mean() * 100), 1),
           "t": round(float(np.mean(x) / (sd / np.sqrt(n))), 2) if n > 1 and sd > 0 else None}
    out["vs_spy"] = round(float(np.nanmean(spy_x)), 3) if spy_x is not None and np.isfinite(spy_x).any() else None
    return out


# from: pv scanner/backtest.py:47
def _events(analysed: dict, sizes: dict, horizon: int, dedupe: int) -> pd.DataFrame:
    """Every deduped pattern instance with its raw forward return and row index."""
    col = f"fwd{horizon}"
    out = []
    for t, (f, p) in analysed.items():
        sz = (sizes.get(t) or {}).get("size", "small")
        if sz == "index" or col not in f:
            continue
        fwd = f[col].to_numpy()
        for code in LEARN_PATTERNS:
            sig = p.get(f"SIG_{code}")
            if sig is None:
                continue
            m = sig.fillna(False).to_numpy().astype(bool)
            if code == "WKUP":
                m &= f["wk_end"].to_numpy().astype(bool)
            last = -10**9
            for k in np.flatnonzero(m & np.isfinite(fwd)):
                if k - last >= dedupe:
                    out.append((t, sz, code, k, f.index[k], fwd[k]))
                    last = k
    return pd.DataFrame(out, columns=["ticker", "size", "code", "k", "date", "fwd"])


# from: pv scanner/backtest.py:71
def _evidence_for_year(ev_rows: pd.DataFrame, analysed: dict, cutoff: pd.Timestamp, horizon: int) -> dict:
    """Evidence using only bars whose forward window closed before `cutoff`."""
    col = f"fwd{horizon}"
    bases, known_k = {}, {}
    for t, (f, _) in analysed.items():
        idx = f.index
        # last row k whose window [k, k+horizon] ended before the cutoff
        pos = int(idx.searchsorted(cutoff)) - 1 - horizon
        known_k[t] = pos
        if pos >= 0:
            v = f[col].to_numpy()[: pos + 1]
            v = v[np.isfinite(v)]
            bases[t] = float(v.mean()) if len(v) else np.nan
    if ev_rows.empty:
        return {"rows": []}
    sub = ev_rows[ev_rows["k"] <= ev_rows["ticker"].map(known_k).fillna(-1)].copy()
    sub["base"] = sub["ticker"].map(bases)
    sub = sub[np.isfinite(sub["base"])]
    sub["excess"] = sub["fwd"] - sub["base"]
    summ = summarise(sub[["ticker", "size", "code", "date", "fwd", "excess", "base"]])
    return {"rows": summ.replace({np.nan: None}).to_dict("records")}


# from: pv scanner/backtest.py:94
def _cells(calls: list[dict]) -> tuple[list[dict], dict | None]:
    """OOS edge per (label, size), (setup, size) and size 'all', plus the long-call pool."""
    if not calls:
        return [], None
    df = pd.DataFrame(calls)
    rows = []
    for keycol in ("label", "setup"):
        for (k, sz), g in df.groupby([keycol, "size"]):
            rows.append({"setup": k, "size": sz, "n": int(len(g)), "edge": round(float(g["excess"].mean()), 3)})
        for k, g in df.groupby(keycol):
            rows.append({"setup": k, "size": "all", "n": int(len(g)), "edge": round(float(g["excess"].mean()), 3)})
    uniq = {(r["setup"], r["size"]): r for r in rows}
    L = df[df["side"] == "LONG"]
    pool = {"n": int(len(L)), "edge": round(float(L["excess"].mean()), 3)} if len(L) else None
    return list(uniq.values()), pool


# from: pv scanner/backtest.py:111
def _rs_rank(analysed: dict, names: list[str]) -> pd.DataFrame:
    if not names:
        return pd.DataFrame()
    rs = pd.concat({t: analysed[t][0]["rs"] for t in names}, axis=1)
    return rs.rank(axis=1, pct=True) * 100


# from: pv scanner/backtest.py:118
def walk_forward(analysed: dict, sizes: dict, settings: dict, index_like=None, min_years: int = 3,
                 horizon: int = 20, dedupe: int = 10, progress=None, spy: pd.Series | None = None,
                 return_calls: bool = False) -> dict:
    t0 = time.time()
    is_idx = index_like or (lambda t: False)
    names = [t for t in analysed if not is_idx(t) and (sizes.get(t) or {}).get("size") != "index"]
    if not names:
        return {}
    col = f"fwd{horizon}"
    start = min(analysed[t][0].index[0] for t in names)
    end = max(analysed[t][0].index[-1] for t in names)
    t3 = start + pd.DateOffset(years=min_years)
    first_year = t3.year if (t3.month, t3.day) == (1, 1) else t3.year + 1   # first full year after min_years of history
    years = list(range(first_year, end.year + 1))
    if not years:
        return {}
    ev_rows = _events({t: analysed[t] for t in names}, sizes, horizon, dedupe)
    rsr = _rs_rank(analysed, names)
    spy_fwd = None
    if spy is not None and len(spy):
        spy_fwd = (spy.shift(-horizon) / spy - 1) * 100
    # each stock's normal 20-day return as known at the close of bar i: the mean over bars j <= i - horizon, whose
    # window [j, j + horizon] had closed by then (never the full history, which would lean on later years)
    known_normal = {}
    for t in names:
        v = analysed[t][0][col].to_numpy(dtype=float)
        fin = np.isfinite(v)
        known_normal[t] = (np.cumsum(np.where(fin, v, 0.0)), np.cumsum(fin))

    def normal_at(t, i):
        k = i - horizon
        if k < 0:
            return np.nan
        s_, n_ = known_normal[t][0][k], known_normal[t][1][k]
        return float(s_ / n_) if n_ else np.nan
    gcfg = settings.get("grades") or {}
    rel = float(gcfg.get("default_reliability", 1.0))
    calls, rel_by_year, ev_n_by_year = [], {}, {}
    nD = int((settings.get("rules") or {}).get("active_daily_bars", 5))
    last_kept: dict = {}            # (ticker, side, setup) -> row of the last kept call (spans year ends)
    for yi, Y in enumerate(years):
        cutoff = pd.Timestamp(year=Y, month=1, day=1)
        ev_y = _evidence_for_year(ev_rows, {t: analysed[t] for t in names}, cutoff, horizon)
        cells, pool = _cells([c for c in calls if c["settle"] < cutoff])   # earlier calls whose window has closed
        ev_y["oos"] = {"reliability": rel, "cells": cells, "pool": pool}
        evmap = evidence_map(ev_y)
        rel_by_year[Y] = round(rel, 3)
        ev_n_by_year[Y] = int(sum(r["n"] for r in ev_y["rows"] if r["size"] == "all"))
        y_end = pd.Timestamp(year=Y + 1, month=1, day=1)
        for t in names:
            f, p = analysed[t]
            idx = f.index
            lo, hi = int(idx.searchsorted(cutoff)), int(idx.searchsorted(y_end))
            lo = max(lo, 200)            # need the 200-day average and 26w windows
            if hi <= lo:
                continue
            sig = np.zeros(len(f), dtype=bool)
            for code in LONG_CODES + BEAR_CODES:
                sig |= p[f"SIG_{code}"].fillna(False).to_numpy().astype(bool)
            active = pd.Series(sig).rolling(nD, min_periods=1).max().to_numpy().astype(bool)
            wk = p["SIG_WKUP"].fillna(False).to_numpy().astype(bool) & f["wk_end"].to_numpy().astype(bool)
            active |= pd.Series(wk).rolling(12, min_periods=1).max().to_numpy().astype(bool)
            fwd = f[col].to_numpy()
            for i in range(lo, hi):
                if not active[i] or not np.isfinite(fwd[i]):
                    continue
                d = idx[i]
                rp = rsr[t].get(d) if t in rsr else None
                pk = evaluate(t, f, p, settings, i, size=sizes.get(t), evmap=evmap,
                              rs_pct=None if rp is None or pd.isna(rp) else float(rp))
                if pk.side not in ("LONG", "BEAR", "SHORT"):
                    continue
                wk_with = any(h.get("code") == "WKUP" for h in pk.hits) and pk.side == "LONG"
                label = pk.setup + ("+WK" if wk_with else "")
                key = (t, pk.side, label)
                if key in last_kept and i - last_kept[key] < dedupe:
                    continue
                last_kept[key] = i
                base = normal_at(t, i)
                if not np.isfinite(base):
                    continue                 # no settled history for this stock yet: no benchmark, so no score
                sx = float(spy_fwd.get(d, np.nan)) if spy_fwd is not None else np.nan
                calls.append({
                    "year": Y, "date": d, "ticker": t, "size": pk.size, "side": pk.side, "setup": pk.setup,
                    "label": label, "grade": pk.grade, "exp": pk.exp_edge, "pred_raw": (pk.exp_edge or 0) / rel if rel > 0 else None,
                    "fwd": float(fwd[i]), "excess": float(fwd[i] - base), "settle": idx[min(i + horizon, len(idx) - 1)], "vs_spy": float(fwd[i] - sx) if np.isfinite(sx) else np.nan,
                })
        # reliability for next year: realised / predicted over all earlier OOS long calls
        L = [c for c in calls if c["side"] == "LONG" and c["pred_raw"] and c["pred_raw"] > 0 and c["settle"] < y_end]
        if len(L) >= 50:
            pr = float(np.mean([c["pred_raw"] for c in L]))
            rel = float(np.clip(np.mean([c["excess"] for c in L]) / pr, 0, 1)) if pr > 0 else rel
        if progress:
            progress((yi + 1) / len(years), f"Walk-forward {Y}: {len(calls)} calls so far")

    df = pd.DataFrame(calls)
    out = {"years": years, "min_years": min_years, "horizon": horizon, "dedupe": dedupe,
           "reliability_by_year": rel_by_year, "evidence_n_by_year": ev_n_by_year,
           "secs": round(time.time() - t0, 1), "n_calls": int(len(df))}
    L = [c for c in calls if c["side"] == "LONG" and c["pred_raw"] and c["pred_raw"] > 0]
    if len(L) >= 50:
        pr = float(np.mean([c["pred_raw"] for c in L]))
        out["reliability"] = round(float(np.clip(np.mean([c["excess"] for c in L]) / pr, 0, 1)), 3) if pr > 0 else None
    else:
        out["reliability"] = None
    cells, pool = _cells(calls)
    out["cells"], out["pool"] = cells, pool
    if df.empty:
        return out

    def tab(sub: pd.DataFrame, by: list[str] | None):
        if sub.empty:
            return []
        if not by:
            return [_stats(sub["excess"].to_numpy(), spy_x=sub["vs_spy"].to_numpy())]
        rows = []
        for keys, g in sub.groupby(by):
            keys = keys if isinstance(keys, tuple) else (keys,)
            r = dict(zip(by, [k.item() if hasattr(k, "item") else k for k in keys]))
            r.update(_stats(g["excess"].to_numpy(), spy_x=g["vs_spy"].to_numpy()))
            rows.append(r)
        return rows

    longs, bears = df[df["side"] == "LONG"], df[df["side"].isin(["BEAR", "SHORT"])]
    ab = longs[longs["grade"].isin(["A", "B"])]
    out.update({
        "long_all": tab(longs, None)[0] if len(longs) else _stats(np.array([])),
        "long_ab": tab(ab, None)[0] if len(ab) else _stats(np.array([])),
        "bear_all": tab(bears, None)[0] if len(bears) else _stats(np.array([])),
        "by_year": tab(longs, ["year"]),
        "by_year_ab": tab(ab, ["year"]),
        "by_grade": tab(longs, ["grade"]),
        "by_setup": tab(longs, ["label"]),
        "by_size": tab(longs, ["size"]),
        "by_setup_size": tab(longs, ["setup", "size"]) + tab(longs.assign(size="all"), ["setup", "size"])
                         + tab(bears, ["setup", "size"]) + tab(bears.assign(size="all"), ["setup", "size"]),
        "bear_by_year": tab(bears, ["year"]),
    })
    # how often A and B fire
    n_weeks = max(1.0, sum((min(pd.Timestamp(year=y + 1, month=1, day=1), end) - pd.Timestamp(year=y, month=1, day=1)).days
                           for y in years) / 7)
    freq = {}
    for g in ("A", "B", "W"):
        sub = longs[longs["grade"] == g]
        freq[g] = {"n": int(len(sub)), "per_week": round(len(sub) / n_weeks, 2),
                   "per_year": {int(y): int(c) for y, c in sub.groupby("year").size().items()}}
    out["freq"] = freq
    out["n_stocks"] = len(names)
    if return_calls:
        out["_calls"] = df
    return out


# from: pv scanner/backtest.py:255
def oos_table(oos: dict, key: str, label: str) -> pd.DataFrame:
    rows = (oos or {}).get(key) or []
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df = df.rename(columns={"n": "Calls", "edge": "20d edge vs normal", "hit": "Beat normal %", "t": "t",
                            "vs_spy": "20d vs SPY"})
    return df
