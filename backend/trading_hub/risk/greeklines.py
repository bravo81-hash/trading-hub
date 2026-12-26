"""The Greeks drawn over the price, under the risk graph (24 Dec 2026, C18, an idea from OptionNet Explorer), and since 26 Dec 2026 (C20)
the second degree ones and vega weighted to 30 days.

Weighted vega, as Ron Bertino explains it (Trading Dominion, "Weighted Vega", 2015; the simple model of Taleb's Dynamic Hedging): volatility
does not move by the same amount in every expiry, near ones jump and far ones barely follow. So each option's vega counts for its expiry's
weight (`model.weight`) before they are added up. A calendar that looks long vega is then often close to none.

The same model and the same steps as `model.greeks`, so a line meets the figure on the page at today's price. Pure maths on the legs a graph
was drawn from: nothing is read or kept."""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np

from trading_hub.core import clock
from trading_hub.tradeplan.odds import _cdf

from .model import DAY, MULT, YEAR_S, vol_at, weight

NAMES = ("delta", "gamma", "theta", "vega")
SECOND = ("wvega", "vanna", "wvanna", "charm", "vomma", "wvomma")      # w: per point of 30-day volatility, each expiry by its own weight


def _delta(s: np.ndarray, g: dict, at: datetime) -> np.ndarray:
    """Delta of one share's worth of the option."""
    t = max(0.0, (g["exp_at"].timestamp() - at.timestamp()) / YEAR_S)
    if t <= 1e-8:
        up = np.where(s > g["strike"], 1.0, 0.0)
    else:
        sd = np.maximum(0.01, g["vol"]) * np.sqrt(t)
        up = _cdf(np.log(s / g["strike"]) / sd + sd / 2)
    return up if g["right"] == "C" else up - 1.0


def second(s: np.ndarray, g: dict, at: datetime) -> dict:
    """One leg, US$: weighted vega (per point), vanna (what a volatility point does to delta), charm (what a day does to delta), vomma (what
    a volatility point does to vega). `wvanna` and `wvomma`: the same for a point of 30-day volatility."""
    n, w, t, vol = g["qty"] * MULT, weight(g["exp_at"], at), max(0.0, (g["exp_at"].timestamp() - at.timestamp()) / YEAR_S), np.maximum(0.01, g["vol"])
    zero = np.zeros_like(s)
    charm = n * (_delta(s, g, at + DAY) - _delta(s, g, at)) if t > 1e-8 else zero
    if t <= 1e-8:
        return {"wvega": zero, "vanna": zero, "wvanna": zero, "charm": charm, "vomma": zero, "wvomma": zero}
    sd = vol * np.sqrt(t)
    d1 = np.log(s / g["strike"]) / sd + sd / 2
    d2, pdf = d1 - sd, np.exp(-d1 * d1 / 2) / np.sqrt(2 * np.pi)
    vanna, vomma = -n * pdf * d2 / vol / 100, n * s * pdf * np.sqrt(t) * d1 * d2 / vol / 1e4
    return {"wvega": w * (_value(s, [g], at, 0.01) - _value(s, [g], at)), "vanna": vanna, "wvanna": w * vanna, "charm": charm, "vomma": vomma, "wvomma": w * w * vomma}


def _sum(s: np.ndarray, legs: list[dict], at: datetime) -> dict:
    rows = [second(s, g, at) for g in legs]
    return {k: sum((r[k] for r in rows), np.zeros_like(s)) for k in SECOND}


def by_expiry(legs: list[dict], spot: float, at: datetime) -> list[dict]:
    """[{expiry, days, weight, vega, wvega}], nearest first: where the vega sits and what is left of it once it is weighted."""
    s, out = np.array([float(spot)]), {}
    for g in legs:
        vega = float((_value(s, [g], at, 0.01) - _value(s, [g], at))[0])
        r = out.setdefault(g["exp_at"], {"expiry": clock.us_date(g["exp_at"]).isoformat(), "days": round(max((g["exp_at"].timestamp() - at.timestamp()) / 86400, 0.0), 1),
                                         "weight": round(weight(g["exp_at"], at), 3), "vega": 0.0, "wvega": 0.0})
        r["vega"] += vega
        r["wvega"] += vega * weight(g["exp_at"], at)
    return [out[k] for k in sorted(out)]


def at_spot(legs: list[dict], spot: float, at: datetime) -> dict:
    """The second degree Greeks and the weighted vega at one price, to stand beside `model.greeks`."""
    got = _sum(np.array([float(spot)]), legs, at)
    return {**{k: float(v[0]) for k, v in got.items()}, "by_expiry": by_expiry(legs, spot, at)}


def _value(s: np.ndarray, legs: list[dict], at: datetime, dv: float = 0.0) -> np.ndarray:
    """US$ value of the legs at each price: `model.value` for a whole line at once."""
    out = np.zeros_like(s)
    for g in legs:
        k, t, vol = g["strike"], max(0.0, (g["exp_at"].timestamp() - at.timestamp()) / YEAR_S), np.maximum(0.01, g["vol"] + dv)
        if t <= 1e-8:
            px = np.maximum(s - k, 0.0) if g["right"] == "C" else np.maximum(k - s, 0.0)
        else:
            sd = vol * np.sqrt(t)
            d1 = np.log(s / k) / sd + sd / 2
            px = s * _cdf(d1) - k * _cdf(d1 - sd)
            px = px if g["right"] == "C" else px - s + k
        out += g["qty"] * MULT * px
    return out


def _gamma(s: np.ndarray, legs: list[dict], at: datetime) -> np.ndarray:
    """Closed form: the same figure as the steps of `model.greeks`, without the ripple they leave on a small gamma."""
    out = np.zeros_like(s)
    for g in legs:
        t = (g["exp_at"].timestamp() - at.timestamp()) / YEAR_S
        if t > 1e-8:
            sd = np.maximum(0.01, g["vol"]) * np.sqrt(t)
            d1 = np.log(s / g["strike"]) / sd + sd / 2
            out = out + g["qty"] * MULT * np.exp(-d1 * d1 / 2) / np.sqrt(2 * np.pi) / (s * sd)
    return out


def lines(legs: list[dict], levels: list[float], spot: float, days: list[float], now: datetime) -> list[dict]:
    """[{days, delta, gamma, theta, vega, and SECOND}]: US$ per point, per point again, per day and per volatility point, at each price on each day."""
    s, h, first = np.maximum(np.asarray(levels, float), 1e-6), spot * 0.001, min(g["exp_at"] for g in legs)
    own, out = legs, []
    for d in days:
        at = min(now + timedelta(days=d), first)
        legs = [{**g, "vol": vol_at(g, s, at)} for g in own]      # what volatility is at each price; every Greek then holds it still, as TWS does
        v0, up, dn = (_value(x, legs, at) for x in (s, s + h, np.maximum(s - h, 1e-6)))
        row = {"delta": (up - dn) / (2 * h), "gamma": _gamma(s, legs, at), "theta": _value(s, legs, at + DAY) - v0, "vega": _value(s, legs, at, 0.01) - v0, **_sum(s, legs, at)}
        out.append({"days": d, **{k: [float(f"{y:.5g}") for y in v] for k, v in row.items()}})
    return out
