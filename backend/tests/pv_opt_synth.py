# from: pv tests/opt_synth.py (ported for C6: imports point at trading_hub.stocks)
"""Hand-built daily bars for each Options Structurer chart state."""

from __future__ import annotations

import numpy as np

from pv_synth import frame


def _f(closes, vols=None):
    closes = np.asarray(closes, float)
    vols = np.full(len(closes), 2e6) if vols is None else np.asarray(vols, float)
    return frame(closes, vols, highs=closes * 1.01, lows=closes * 0.99, opens=closes)


def fresh_breakout(last_vol=4e6):
    c = np.r_[np.linspace(80, 100, 259), 101.6]          # steady uptrend, last bar clears the prior high by ~1.6%
    v = np.r_[np.full(259, 2e6), last_vol]                # v2.3: on 2x volume (a light breakout is not "fresh")
    return _f(c, v)


def bounce_below_50d():
    c = np.r_[np.linspace(150, 100, 259), 104.0]         # +4% day in a downtrend, still under the 50-day
    return _f(c)


def jumped():
    c = np.r_[np.linspace(80, 100, 259), 106.5]          # +6.5% on the last bar
    return _f(c)


def pullback():
    up = np.linspace(60, 100, 250)
    down = np.linspace(99.2, 97.0, 10)                   # gentle 10-bar dip back to the 20-day MA on light volume
    v = np.r_[np.full(250, 2e6), np.full(10, 1.2e6)]
    return _f(np.r_[up, down], v)


def range_chop():
    t = np.arange(225)
    wide = 100 + 10 * np.sin(t / 6.0)
    flat = 100 + 0.4 * np.sin(np.arange(40) / 2.0)        # last 40 bars: tight and flat after a wide 60-day range
    return _f(np.r_[wide, flat])


def hedge_bounce():
    c = np.r_[np.linspace(100, 90, 257), 90.5, 91.5, 92.5]
    return _f(c)


def downtrend():
    return _f(np.linspace(150, 100, 260))
