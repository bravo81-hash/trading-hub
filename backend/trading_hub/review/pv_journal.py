"""PV track record (G10a calls, G10c entries): what the PV scanner said, and what happened next. Look-only.
Ported from PV scanner/journal.py; rows live in the hub database (pv_calls) instead of data/journal.sqlite.

Each live scan (C6 calls `record`) appends the day's long calls and the no-new-longs names, one row per ticker / setup /
side / day. Later scans fill the 5/10/20-day outcomes from the same bars: the stock, SPY, and the stock's normal return.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from trading_hub.core import clock

HORIZONS = (5, 10, 20)
COLS = ["scan_date", "ticker", "setup", "side", "grade", "exp_edge", "oos_edge", "edge20", "size", "close",
        "spy_close", "logged_at", "source", "one_line"] + \
       [f"{k}{h}" for h in HORIZONS for k in ("ret", "spy", "normal")]


# from: PV scanner/timeutil.py:25 (both_zones)
def both_zones(now: datetime | None = None) -> str:
    """'Mon 23 Nov 14:42 ET · Tue 24 Nov 06:42 Melbourne'"""
    t = clock.now_et(now)
    m = t.astimezone(clock.MELBOURNE)
    return f"{t:%a %d %b %H:%M} ET · {m:%a %d %b %H:%M} Melbourne"


# from: PV scanner/journal.py:45 (_f)
def _f(x):
    try:
        x = float(x)
        return x if np.isfinite(x) else None
    except (TypeError, ValueError):
        return None


# from: PV scanner/journal.py:53 (log_calls)
def log_calls(db, picks: pd.DataFrame, frames: dict, now=None) -> int:
    if picks is None or picks.empty:
        return 0
    # every long call (all experimental grades A/B/W) plus the no-new-longs filter
    sel = picks[picks["side"].isin(["LONG", "BEAR", "SHORT"])]
    if sel.empty:
        return 0
    spy = frames.get("SPY")
    now = both_zones(now)
    con = db.con
    n = 0
    with db.lock, con:
        for _, r in sel.iterrows():
            d = pd.Timestamp(r["date"]).normalize()
            sc = None
            if spy is not None and d in spy.index:
                sc = float(spy.loc[d, "Close"])
            cur = con.execute(
                "INSERT OR IGNORE INTO pv_calls (scan_date, ticker, setup, side, grade, exp_edge, oos_edge, edge20, size, close, "
                "spy_close, logged_at, source, one_line) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (d.strftime("%Y-%m-%d"), r["ticker"], r["setup"], r["side"], r["grade"], _f(r.get("exp_edge")),
                 _f(r.get("oos_edge")), _f(r.get("edge20")), r["size"], _f(r["close"]), sc, now, r.get("source", ""),
                 r.get("one_line", "")))
            n += cur.rowcount
    return n


# from: PV scanner/journal.py:81 (fill_outcomes)
def fill_outcomes(db, frames: dict, analysed: dict | None = None) -> int:
    """Fill 5/10/20-day outcomes that have become known. Returns how many cells were filled."""
    con = db.con
    with db.lock:
        rows = con.execute("SELECT scan_date, ticker, setup, side, ret20, ret10, ret5 FROM pv_calls WHERE ret20 IS NULL").fetchall()
    spy = frames.get("SPY")
    filled = 0
    with db.lock, con:
        for scan_date, t, setup, side, *_ in rows:
            df = frames.get(t)
            if df is None or df.empty:
                continue
            d = pd.Timestamp(scan_date)
            if d not in df.index:
                continue
            k = df.index.get_loc(d)
            c = df["Close"].to_numpy(dtype=float)
            f = analysed.get(t, (None,))[0] if analysed else None
            sets = {}
            for h in HORIZONS:
                if k + h >= len(c):
                    continue
                sets[f"ret{h}"] = (c[k + h] / c[k] - 1) * 100
                if spy is not None and d in spy.index:
                    sk = spy.index.get_loc(d)
                    if sk + h < len(spy):
                        sets[f"spy{h}"] = (float(spy["Close"].iloc[sk + h]) / float(spy["Close"].iloc[sk]) - 1) * 100
                if f is not None and f"fwd{h}" in f:
                    sets[f"normal{h}"] = float(np.nanmean(f[f"fwd{h}"].to_numpy()))
                else:
                    fw = (df["Close"].shift(-h) / df["Close"] - 1) * 100
                    sets[f"normal{h}"] = float(np.nanmean(fw.to_numpy()))
            if sets:
                con.execute(f"UPDATE pv_calls SET {', '.join(k + '=?' for k in sets)} "
                            "WHERE scan_date=? AND ticker=? AND setup=? AND side=?",
                            (*sets.values(), scan_date, t, setup, side))
                filled += len([k for k in sets if k.startswith("ret")])
    return filled


# from: PV scanner/journal.py:121 (record)
def record(db, picks: pd.DataFrame, frames: dict, analysed: dict | None = None) -> dict:
    new = log_calls(db, picks, frames)
    filled = fill_outcomes(db, frames, analysed)
    return {"new": new, "filled": filled, "path": "trading_hub.db:pv_calls", "total": int(len(load(db)))}


# from: PV scanner/journal.py:127 (load)
def load(db) -> pd.DataFrame:
    with db.lock:
        return pd.read_sql_query("SELECT * FROM pv_calls ORDER BY scan_date DESC, side, grade, ticker", db.con)


# from: PV scanner/journal.py:137 (grades_ready)
def grades_ready(db, min_n: int = 30, horizon: int = 20, df: pd.DataFrame | None = None) -> dict:
    """v2.3 (review Q1): the A/B/W letter is shown only once the LIVE journal holds >= min_n finished long calls
    for every grade. Until then the app shows the walk-forward edge number and these counts instead of a letter.
    -> {"ready": bool, "counts": {"A": n, "B": n, "W": n}, "min_n": min_n}"""
    try:
        d = load(db) if df is None else df
    except Exception:
        d = pd.DataFrame(columns=COLS)
    counts = {g: 0 for g in ("A", "B", "W")}
    col = f"ret{horizon}"
    if d is not None and not d.empty and col in d:
        done = d[(d["side"] == "LONG") & d[col].notna()]
        for g, n in done["grade"].astype(str).value_counts().items():
            if g in counts:
                counts[g] = int(n)
    return {"ready": all(n >= min_n for n in counts.values()), "counts": counts, "min_n": min_n}


# from: PV scanner/journal.py:155 (summary)
def summary(df: pd.DataFrame, horizon: int = 20, min_n: int = 30) -> dict:
    """Live track record by grade and by setup at one horizon."""
    if df is None or df.empty or f"ret{horizon}" not in df:
        return {"horizon": horizon, "rows": [], "pending": int(0 if df is None else len(df)), "min_n": min_n}
    d = df.copy()
    d["group"] = np.where(d["side"] == "LONG", "Long " + d["grade"].astype(str), "No new longs")
    done = d[d[f"ret{horizon}"].notna()].copy()
    done["vs_normal"] = done[f"ret{horizon}"] - done[f"normal{horizon}"]
    done["vs_spy"] = done[f"ret{horizon}"] - done[f"spy{horizon}"]
    rows = []
    for by in ("group", "setup"):
        for key, g in done.groupby(by):
            n = int(len(g))
            rows.append({"by": by, "key": key, "n": n,
                         "hit": round(float((g["vs_normal"] > 0).mean() * 100), 1),
                         "up": round(float((g[f"ret{horizon}"] > 0).mean() * 100), 1),
                         "edge": round(float(g["vs_normal"].mean()), 2),
                         "vs_spy": round(float(g["vs_spy"].mean()), 2) if g["vs_spy"].notna().any() else None,
                         "note": "too few to judge" if n < min_n else ""})
    return {"horizon": horizon, "rows": rows, "pending": int(d[f"ret{horizon}"].isna().sum()), "total": int(len(d)),
            "min_n": min_n, "first": str(d["scan_date"].min()), "last": str(d["scan_date"].max())}
