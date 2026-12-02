# from: pv tests/synth.py (ported for C6: imports point at trading_hub.stocks)
"""Hand-built price paths that should (or should not) trigger each setup."""

from __future__ import annotations

import numpy as np
import pandas as pd

END = "2026-11-20"  # a Friday, so the last bar closes a week


def frame(closes, vols, highs=None, lows=None, opens=None, end=END) -> pd.DataFrame:
    closes = np.asarray(closes, float)
    vols = np.asarray(vols, float)
    idx = pd.bdate_range(end=end, periods=len(closes))
    opens = np.r_[closes[0], closes[:-1]] if opens is None else np.asarray(opens, float)
    highs = np.maximum(opens, closes) * 1.01 if highs is None else np.asarray(highs, float)
    lows = np.minimum(opens, closes) * 0.99 if lows is None else np.asarray(lows, float)
    return pd.DataFrame({"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": vols}, index=idx)


def flat_spy(n=300) -> pd.Series:
    return pd.Series(100.0, index=pd.bdate_range(end=END, periods=n))


def _set_last(df, o, h, l, c, v, i=-1):
    df.iloc[i, df.columns.get_indexer(["Open", "High", "Low", "Close", "Volume"])] = [o, h, l, c, v]
    return df


def breakout(n=300, vol_mult=2.5):
    t = np.arange(n - 1)
    closes = 100 + 3 * np.sin(t / 6.0)
    df = frame(np.r_[closes, 108.0], np.r_[np.full(n - 1, 1e6), 1e6])
    return _set_last(df, 103.0, 108.2, 102.8, 108.0, vol_mult * 1e6)


def downtrend(n=300, start=150.0, end=100.0):
    closes = np.linspace(start, end, n)
    return frame(closes, np.full(n, 1e6))


def heavy_selloff_to_low():
    df = downtrend()
    return _set_last(df, 99.0, 99.5, 93.5, 94.0, 3e6)


def quiet_slide():
    df = downtrend()
    df.iloc[-6:-1, df.columns.get_loc("Volume")] = 0.8e6
    prev = df["Close"].iloc[-2]
    return _set_last(df, prev, prev + 0.2, 98.8, 99.0, 0.6e6)


def washout_reversal():
    df = downtrend()
    _set_last(df, 99.5, 100.0, 93.5, 94.0, 3e6, i=-2)
    return _set_last(df, 94.5, 98.0, 94.0, 97.5, 2e6)


def failed_rally(n=300):
    closes = np.r_[np.linspace(150, 100, n - 5), [101.0, 102.5, 103.5, 104.0, 100.5]]
    vols = np.r_[np.full(n - 5, 1e6), [0.7e6, 0.7e6, 0.7e6, 0.7e6, 1.1e6]]
    df = frame(closes, vols)
    df.iloc[-2, df.columns.get_loc("High")] = 105.0
    return _set_last(df, 103.8, 104.0, 100.2, 100.5, 1.1e6)
