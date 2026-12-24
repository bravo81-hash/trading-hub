"""The four Greeks drawn over the price, under the risk graph (24 Dec 2026, C18, an idea from OptionNet Explorer).

The same model and the same steps as `model.greeks`, so a line meets the figure on the page at today's price. Pure maths on the legs a graph
was drawn from: nothing is read or kept."""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np

from trading_hub.tradeplan.odds import _cdf

from .model import DAY, MULT, YEAR_S

NAMES = ("delta", "gamma", "theta", "vega")


def _value(s: np.ndarray, legs: list[dict], at: datetime, dv: float = 0.0) -> np.ndarray:
    """US$ value of the legs at each price: `model.value` for a whole line at once."""
    out = np.zeros_like(s)
    for g in legs:
        k, t, vol = g["strike"], max(0.0, (g["exp_at"].timestamp() - at.timestamp()) / YEAR_S), max(0.01, g["vol"] + dv)
        if t <= 1e-8:
            px = np.maximum(s - k, 0.0) if g["right"] == "C" else np.maximum(k - s, 0.0)
        else:
            sd = vol * np.sqrt(t)
            d1 = np.log(s / k) / sd + sd / 2
            px = s * _cdf(d1) - k * _cdf(d1 - sd)
            px = px if g["right"] == "C" else px - s + k
        out += g["qty"] * MULT * px
    return out


def lines(legs: list[dict], levels: list[float], spot: float, days: list[float], now: datetime) -> list[dict]:
    """[{days, delta, gamma, theta, vega}]: US$ per point, per point again, per day and per volatility point, at each price on each day."""
    s, h, first = np.maximum(np.asarray(levels, float), 1e-6), spot * 0.001, min(g["exp_at"] for g in legs)
    out = []
    for d in days:
        at = min(now + timedelta(days=d), first)
        v0, up, dn = (_value(x, legs, at) for x in (s, s + h, np.maximum(s - h, 1e-6)))
        row = {"delta": (up - dn) / (2 * h), "gamma": (up - 2 * v0 + dn) / (h * h), "theta": _value(s, legs, at + DAY) - v0, "vega": _value(s, legs, at, 0.01) - v0}
        out.append({"days": d, **{k: [float(f"{y:.5g}") for y in v] for k, v in row.items()}})
    return out
