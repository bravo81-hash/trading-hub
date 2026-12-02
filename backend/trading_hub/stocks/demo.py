"""Synthetic OHLCV for tests and the offline demo (PVS_DEMO=1). Not market data."""

from __future__ import annotations

import numpy as np
import pandas as pd


def random_walk(n: int = 600, seed: int = 0, start: float = 100.0, drift: float = 0.0003,
                vol: float = 0.018, base_volume: float = 2e6, end: str = "2026-11-20") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=end, periods=n)
    rets = rng.normal(drift, vol, n)
    close = start * np.exp(np.cumsum(rets))
    open_ = close * (1 - rng.normal(0, vol / 3, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    volume = base_volume * np.exp(rng.normal(0, 0.25, n))
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume}, index=idx)


def calm_range(n: int = 600, seed: int = 11, start: float = 470.0, end: str = "2026-11-20",
               base_volume: float = 6e7) -> pd.DataFrame:
    """v2.4.4: a mean-reverting series whose last ~7 weeks are unusually quiet (Range / Chop, low ADX, ATR% in the bottom
    of its own year): the calm-range case the ITM diagonal (income) is for. Synthetic, not market data."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=end, periods=n)
    vol = np.where(np.arange(n) < n - 35, 0.013, 0.0045)
    lvl = np.log(start)
    x = np.zeros(n)
    x[0] = lvl
    for i in range(1, n):
        anchor = lvl + 0.0004 * min(i, n - 120)
        x[i] = x[i - 1] + 0.08 * (anchor - x[i - 1]) + rng.normal(0, vol[i])
    close = np.exp(x)
    open_ = close * (1 - rng.normal(0, vol / 3, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    volume = base_volume * np.exp(rng.normal(0, 0.25, n))
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume}, index=idx)


def demo_frames(tickers: list[str], seed: int = 7, calm: tuple = ()) -> dict[str, pd.DataFrame]:
    """`calm` (v2.4.4): tickers that get the calm_range series instead (the app's demo uses SPY)."""
    out = {}
    for i, t in enumerate(tickers):
        df = calm_range() if t in calm else random_walk(seed=seed + i, start=50 + 10 * (i % 20), drift=0.0002 * ((i % 5) - 2))
        out[t] = df
    if "^VIX" in tickers:
        out["^VIX"] = random_walk(seed=99, start=18, drift=0, vol=0.05, base_volume=0)
    return out


# Names for the demo scan: real tickers, synthetic bars. A few get a scripted last bar so every list in the UI has rows.
DEMO_NAMES = ["NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "AMD", "AVGO", "NFLX", "CRM", "ORCL", "ADBE", "INTC",
              "JPM", "BAC", "XOM", "CVX", "UNH", "LLY", "COST", "WMT", "HD", "DIS", "BA", "PLTR", "COIN", "SMCI", "MU", "UBER"]
_SCRIPT = {"NVDA": "BRK", "AMD": "BRK", "PLTR": "BRK", "AVGO": "BRK_LIGHT", "NFLX": "BRK_LIGHT", "COIN": "WASH", "INTC": "WASH",
           "BA": "QUIET", "DIS": "QUIET", "SMCI": "HEAVY_LOW"}


def _script_last_bar(df: pd.DataFrame, kind: str) -> pd.DataFrame:
    """Rewrite the last bar so the engine sees a breakout / washout / slide today. Synthetic, DEMO only."""
    df = df.copy()
    prior = df.iloc[:-1]
    hi26 = float(prior["Close"].tail(130).max())
    lo26 = float(prior["Close"].tail(130).min())
    avg_v = float(prior["Volume"].tail(50).mean())
    last = df.index[-1]

    def put(close, rng_lo, rng_hi, vol_mult):
        df.loc[last, ["Open", "High", "Low", "Close", "Volume"]] = [(rng_lo + rng_hi) / 2, rng_hi, rng_lo, close, avg_v * vol_mult]

    if kind in ("BRK", "BRK_LIGHT"):
        c = hi26 * 1.03
        put(c, c * 0.985, c * 1.004, 2.4 if kind == "BRK" else 0.8)
    elif kind == "WASH":
        c = lo26 * 0.985
        put(c * 1.03, c * 0.97, c * 1.045, 2.3)
    elif kind in ("QUIET", "HEAVY_LOW"):
        c = lo26 * 0.985
        put(c, c * 0.99, c * 1.012, 0.85 if kind == "QUIET" else 2.2)
    return df


def demo_showcase(extra: list[str] | None = None, seed: int = 7) -> dict[str, pd.DataFrame]:
    """A fixed synthetic universe. Per-ticker seeds are stable, so adding a held or pasted name
    does not rewrite everyone else's bars (and so option strikes still line up)."""
    catalog = DEMO_NAMES + ["QQQ", "SPY", "IWM", "^VIX"]
    frames = demo_frames(catalog, seed=seed)
    for i, t in enumerate(dict.fromkeys(extra or [])):
        if t not in frames:
            frames[t] = random_walk(seed=seed + 300 + i, start=50 + 10 * (i % 20))
    for t, kind in _SCRIPT.items():
        if t in frames:
            frames[t] = _script_last_bar(frames[t], kind)
    return frames
