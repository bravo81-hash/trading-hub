"""Market regime banner from SPY / QQQ / IWM, VIX and a watchlist breadth proxy.

Per the chat, index volume did NOT predict 5-10 day direction (SPY since 1993;
QQQ and IWM the same). It is shown here as context only, never as a signal.

v2: distribution days no longer move the regime score (the chat: 5+ in 25
sessions was followed by normal returns); they are shown as information only.
A panic day (proxy) is shown as mildly bullish context: SPY +1.0% over 10 days
vs +0.4% normal, but 41% of the time it fell another 3% first.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


# from: pv scanner/regime.py:18
def distribution_days(df: pd.DataFrame, lookback: int = 25, min_drop_pct: float = 0.2) -> pd.Series:
    """Boolean series: down >= min_drop_pct on higher volume than the prior day."""
    ret = df["Close"].pct_change() * 100
    dd = (ret <= -abs(min_drop_pct)) & (df["Volume"] > df["Volume"].shift(1)) & (df["Volume"] > 0)
    return dd


# from: pv scanner/regime.py:25
def index_read(df: pd.DataFrame, lookback: int = 25, min_drop_pct: float = 0.2) -> dict:
    c = df["Close"]
    ma50 = c.rolling(50).mean()
    ma200 = c.rolling(200).mean()
    dd = distribution_days(df, lookback, min_drop_pct)
    last = float(c.iloc[-1])
    hi = float(df["High"].iloc[-252:].max())
    return {
        "close": last,
        "chg_pct": float(c.pct_change().iloc[-1] * 100),
        "vs50": float((last / ma50.iloc[-1] - 1) * 100) if pd.notna(ma50.iloc[-1]) else np.nan,
        "vs200": float((last / ma200.iloc[-1] - 1) * 100) if pd.notna(ma200.iloc[-1]) else np.nan,
        "ma50_above_200": bool(ma50.iloc[-1] > ma200.iloc[-1]) if pd.notna(ma200.iloc[-1]) else None,
        "dist_days": int(dd.iloc[-lookback:].sum()),
        "off_high_pct": (last / hi - 1) * 100,
        "vol_ratio": float(df["Volume"].iloc[-1] / df["Volume"].iloc[-51:-1].mean()) if df["Volume"].iloc[-51:-1].mean() > 0 else np.nan,
    }


# from: pv scanner/regime.py:44
def breadth_proxy(frames: dict[str, pd.DataFrame], tickers: list[str], panic_share: float = 0.9) -> dict | None:
    """Share of the watchlist's dollar volume in falling stocks on the last bar.

    A stand-in for the NYSE 90% down-volume 'panic day' (true NYSE up/down
    volume is not in the free data). Uses only stocks, not ETFs.
    """
    down = total = 0.0
    n = 0
    last_dates = [frames[t].index[-1] for t in tickers if t in frames and len(frames[t]) > 2]
    if not last_dates:
        return None
    day = max(last_dates)
    for t in tickers:
        df = frames.get(t)
        if df is None or len(df) < 3 or df.index[-1] != day:
            continue
        c0, c1, v = df["Close"].iloc[-2], df["Close"].iloc[-1], df["Volume"].iloc[-1]
        dv = float(c1 * v)
        total += dv
        n += 1
        if c1 < c0:
            down += dv
    if total <= 0 or n < 10:
        return None
    share = down / total
    return {"down_share": share, "panic": share >= panic_share, "n": n, "date": day}


# from: pv scanner/regime.py:72
def regime_summary(frames: dict[str, pd.DataFrame], settings: dict, stock_tickers: list[str]) -> dict:
    cfg = settings.get("regime", {})
    lb = int(cfg.get("dist_lookback", 25))
    drop = float(cfg.get("dist_min_drop_pct", 0.2))
    idx = {}
    for t in cfg.get("indexes", ["SPY", "QQQ", "IWM"]):
        df = frames.get(t)
        if df is not None and len(df) >= 210:
            idx[t] = index_read(df, lb, drop)
    vix = None
    vdf = frames.get(cfg.get("vix", "^VIX"))
    if vdf is not None and len(vdf) > 6:
        vix = {
            "level": float(vdf["Close"].iloc[-1]),
            "chg5": float(vdf["Close"].iloc[-1] - vdf["Close"].iloc[-6]),
            "pct_rank_1y": float((vdf["Close"].iloc[-252:] <= vdf["Close"].iloc[-1]).mean() * 100),
        }
    breadth = breadth_proxy(frames, stock_tickers, float(cfg.get("panic_down_vol_share", 0.9)))

    # Simple tally; context, not timing.
    pts = 0
    for t, r in idx.items():
        pts += 1 if r["vs50"] > 0 else -1
        pts += 1 if r["vs200"] > 0 else -1
    if vix:
        pts += 1 if vix["level"] < 18 else (-2 if vix["level"] >= 30 else (-1 if vix["level"] >= 22 else 0))
    # Distribution days: information only (no points), per the chat.
    if pts >= 4:
        label, colour = "Risk-on", "#238636"
        lean = "Tailwind for long setups."
    elif pts <= -4:
        label, colour = "Risk-off", "#da3633"
        lean = "Headwind for longs: be picky (fresh 50d reclaims and 26w breakouts), smaller size. Washout watch is in play; shorts stay a watch list."
    else:
        label, colour = "Mixed", "#d29922"
        lean = "No strong tailwind either way: let each stock's own volume and weekly bar decide."
    sectors = {}
    spy = frames.get("SPY")
    for t in settings.get("universe", {}).get("etf", []):
        if t in ("SPY", "QQQ", "IWM", "DIA"):
            continue
        df = frames.get(t)
        if df is None or spy is None or len(df) < 70:
            continue
        s = spy["Close"].reindex(df.index).ffill()
        sectors[t] = float(((df["Close"].iloc[-1] / df["Close"].iloc[-64]) - (s.iloc[-1] / s.iloc[-64])) * 100)
    notes = [
        "Distribution days are information only: in the chat, 5+ in 25 sessions was followed by normal returns.",
    ]
    if breadth and breadth.get("panic"):
        notes.insert(0, "Panic-day proxy fired: mildly bullish context. After 90% down-volume days SPY averaged "
                        "+1.0% over 10 days vs +0.4% normal, but 41% of the time it fell another 3% first.")
    return {"indexes": idx, "vix": vix, "breadth": breadth, "label": label, "colour": colour,
            "lean": lean, "points": pts, "notes": notes, "sectors": dict(sorted(sectors.items(), key=lambda kv: -kv[1]))}
