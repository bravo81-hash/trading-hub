"""Event study behind the grades: every pattern x size bucket on the cached history.

For each ticker and pattern, instances at least `dedupe_days` sessions apart are
collected (weekly patterns use the last bar of each week). Edge = the 20-day
forward return after the signal minus that ticker's normal 20-day return
(its average over every day in the sample). Results are pooled by size bucket
and saved to evidence.json; the engine turns them into base points.

Caveats shown wherever these numbers appear: survivor bias (today's lists),
current market caps applied to old dates, close-to-close before costs.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .engine import EVIDENCE_SIDE, LEARN_PATTERNS
from .paths import EVIDENCE_SEED, evidence_path
from .rules import SURVIVOR_NOTE
from .timeutil import both_zones, now_et

SIZES = ("small", "mid", "large")


# from: pv scanner/evidence.py:31
def event_rows(analysed: dict, sizes: dict, dedupe_days: int = 10, horizon: int = 20,
               codes: list[str] | None = None) -> pd.DataFrame:
    codes = codes or list(LEARN_PATTERNS)
    col = f"fwd{horizon}"
    out = []
    for t, (f, p) in analysed.items():
        sz = (sizes.get(t) or {}).get("size", "small")
        if sz == "index" or col not in f:
            continue
        fwd = f[col].to_numpy()
        base = np.nanmean(fwd) if np.isfinite(fwd).any() else np.nan
        if not np.isfinite(base):
            continue
        for code in codes:
            sig = p.get(f"SIG_{code}")
            if sig is None:
                continue
            m = sig.fillna(False).to_numpy().astype(bool)
            if code == "WKUP":
                m &= f["wk_end"].to_numpy().astype(bool)
            idx = np.flatnonzero(m & np.isfinite(fwd))
            last = -10**9
            for k in idx:
                if k - last >= dedupe_days:
                    out.append((t, sz, code, f.index[k], fwd[k], fwd[k] - base, base))
                    last = k
    return pd.DataFrame(out, columns=["ticker", "size", "code", "date", "fwd", "excess", "base"])


# from: pv scanner/evidence.py:60
def summarise(rows: pd.DataFrame) -> pd.DataFrame:
    if rows is None or rows.empty:
        return pd.DataFrame(columns=["code", "size", "n", "avg", "base", "edge", "hit", "t"])
    out = []
    groups = [(sz, rows[rows["size"] == sz]) for sz in SIZES] + [("all", rows)]
    for sz, sub in groups:
        for code, g in sub.groupby("code"):
            n = len(g)
            sd = float(g["excess"].std(ddof=1)) if n > 1 else np.nan
            edge = float(g["excess"].mean())
            out.append({
                "code": code, "size": sz, "n": int(n), "avg": float(g["fwd"].mean()),
                "base": float(g["base"].mean()), "edge": edge, "hit": float((g["fwd"] > 0).mean() * 100),
                "t": float(edge / (sd / np.sqrt(n))) if n > 1 and sd and sd > 0 else np.nan,
            })
    return pd.DataFrame(out)


# from: pv scanner/evidence.py:78
def build(analysed: dict, sizes: dict, dedupe_days: int = 10, horizon: int = 20, label: str = "") -> dict:
    rows = event_rows(analysed, sizes, dedupe_days, horizon)
    summ = summarise(rows)
    dates = [f.index for f, _ in analysed.values() if len(f)]
    stocks = [t for t in analysed if (sizes.get(t) or {}).get("size") != "index"]
    return {
        "generated_at": now_et().isoformat(timespec="seconds"),
        "generated": both_zones(),
        "label": label,
        "n_tickers": len(stocks),
        "size_counts": {s: sum(1 for t in stocks if (sizes.get(t) or {}).get("size") == s) for s in SIZES},
        "date_from": str(min(d[0] for d in dates).date()) if dates else "",
        "date_to": str(max(d[-1] for d in dates).date()) if dates else "",
        "horizon_days": horizon, "dedupe_days": dedupe_days,
        "caveat": SURVIVOR_NOTE + " Sizes use today's market caps for every past date.",
        "rows": summ.replace({np.nan: None}).to_dict("records"),
    }


# from: pv scanner/evidence.py:97
def save(ev: dict, path: Path | None = None) -> Path:
    p = path or evidence_path()
    p.write_text(json.dumps(ev, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    return p


# from: pv scanner/evidence.py:103
def load(path: Path | None = None) -> dict | None:
    p = path or evidence_path()
    if not p.exists():
        if path is not None or not EVIDENCE_SEED.exists():
            return None
        p = EVIDENCE_SEED          # PV's last evidence.json, shipped until the first walk-forward here
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


# from: pv scanner/evidence.py:113
def table(ev: dict | None) -> pd.DataFrame:
    """Wide display table: one row per pattern, n and 20d edge per size bucket."""
    if not ev or not ev.get("rows"):
        return pd.DataFrame()
    df = pd.DataFrame(ev["rows"])
    out = []
    for code, label in LEARN_PATTERNS.items():
        row = {"Pattern": label, "Code": code, "Kind": EVIDENCE_SIDE.get(code, "")}
        for sz in (*SIZES, "all"):
            r = df[(df["code"] == code) & (df["size"] == sz)]
            row[f"{sz} n"] = int(r["n"].iloc[0]) if len(r) else 0
            row[f"{sz} edge"] = float(r["edge"].iloc[0]) if len(r) and r["edge"].iloc[0] is not None else np.nan
        out.append(row)
    return pd.DataFrame(out)
