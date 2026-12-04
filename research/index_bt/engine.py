"""Generic model backtest for any multi-leg SPX / RUT option structure, on the same pricing model as the A14 backtest
(review/backtest.py: Black-76 at the CBOE VIX-curve ATM vol, skew fitted on the ONE fills, sticky moneyness, RUT scaled
by RVX/VIX). Calls are priced from the put by parity with F = S (no rates or dividends) on the same smile; above the
money the smile is held flat at its low point (extrapolated: the skew was fitted on puts only).

Model prices, not quotes: every number here is "model", never "validated against fills".
"""
from __future__ import annotations

import datetime as dt
import math

import numpy as np

from trading_hub.review import backtest as bt

GRID = np.exp(np.linspace(math.log(0.55), math.log(1.45), 241))  # spot / entry spot, for max loss


def price(D, u, I, S, legs, days):
    """Value (index points, 1 lot) of `legs` [(qty, right, K)] at rows I (n,), spots S (n,), days to each leg's expiry
    (n, L). Vol surface of row I (sticky moneyness around S)."""
    q = np.array([l[0] for l in legs], float)
    K = np.array([l[2] for l in legs], float)[None, :]
    call = np.array([l[1] == "C" for l in legs])[None, :]
    S2 = np.asarray(S, float)[:, None]
    iv = bt.leg_iv(D, u, np.asarray(I)[:, None], days, K, S=S2)
    p = bt.put_price(S2, K, np.maximum(days, 0) / 365, iv)
    p = np.where(call, p + S2 - K, p)
    return (p * q).sum(axis=1)


def delta(D, u, i, days, K, right, S=None):
    S = D[u][i] if S is None else S
    iv = float(bt.leg_iv(D, u, i, days, np.asarray(K, float), S=S)) if np.ndim(K) == 0 else bt.leg_iv(D, u, i, days, np.asarray(K, float), S=S)
    T = max(days, 1) / 365
    d1 = (np.log(S / np.asarray(K, float)) + 0.5 * iv * iv * T) / (iv * math.sqrt(T))
    c = bt._ncdf(d1)
    return c if right == "C" else c - 1.0


def strike_for_delta(D, u, i, days, target, right):
    """Strike (continuous, model) whose Black delta on the model smile is nearest `target`."""
    S = D[u][i]
    ks = S * np.exp(np.linspace(-0.45, 0.30, 1501))
    d = delta(D, u, i, days, ks, right)
    return float(ks[int(np.argmin(np.abs(d - target)))])


def cost(u, n_contracts, S0, D):
    return bt._cost(u, n_contracts, S0, D)


class Trade:
    """legs: [(qty, right, K, expiry_date)], entry row i0."""

    def __init__(self, D, u, i0, legs, name=""):
        self.D, self.u, self.i0, self.legs, self.name = D, u, i0, legs, name
        self.exps = np.array([l[3] for l in legs], dtype=object)
        self.first = min(self.exps)
        self.S0 = D[u][i0]
        self.v0 = float(self.value(np.array([i0]))[0])
        self.n_contracts = int(sum(abs(l[0]) for l in legs))

    def days(self, I):
        return np.array([[(e - self.D["date"][i]).days for e in self.exps] for i in I], float)

    def value(self, I, S=None, shift_days=0.0):
        I = np.asarray(I)
        S = self.D[self.u][I] if S is None else S
        dd = self.days(I) - shift_days
        return price(self.D, self.u, I, S, [(l[0], l[1], l[2]) for l in self.legs], dd)

    def max_loss(self):
        """Worst P&L (points, before costs) at the first expiry over spot 0.55x..1.45x; later legs at the entry
        surface (sticky moneyness)."""
        S = self.S0 * GRID
        h = (self.first - self.D["date"][self.i0]).days
        I = np.full(len(S), self.i0)
        v = price(self.D, self.u, I, S, [(l[0], l[1], l[2]) for l in self.legs],
                  np.broadcast_to(self.days([self.i0])[0] - h, (len(S), len(self.legs))))
        return float(max(self.v0 - v.min(), 0.05))

    def path(self, last_dte=0, max_rows=None):
        """Rows from entry to the first close at or under `last_dte` days to the first expiry (or the last close
        on or before it). None when the data end first."""
        dates = self.D["date"]
        j = self.i0
        while j + 1 < len(dates) and dates[j + 1] <= self.first and (self.first - dates[j]).days > last_dte:
            j += 1
        if (self.first - dates[j]).days > max(last_dte, 3) and j + 1 >= len(dates):
            return None
        if j == self.i0:
            return None
        return np.arange(self.i0, j + 1)


def run(tr: Trade, tp=None, sl=None, time_dte=0, risk=None, stop_fn=None):
    """Exit at the first close where: P&L >= tp % of risk, <= -sl %, first-expiry DTE <= time_dte, or stop_fn(row)
    is true; else at the last row. Returns dict(ret % of risk after costs, held days, why, risk $)."""
    I = tr.path(time_dte)
    if I is None:
        return None
    v = tr.value(I)
    risk = (risk if risk is not None else tr.max_loss()) * 100
    c = cost(tr.u, tr.n_contracts, tr.S0, tr.D)
    pnl = (v - v[0]) * 100 - 2 * c
    pnl[0] += c
    r = 100 * pnl / risk
    held = np.array([(tr.D["date"][i] - tr.D["date"][tr.i0]).days for i in I])
    for k in range(1, len(I)):
        why = None
        if sl is not None and r[k] <= -sl:
            why = "stop"
        elif tp is not None and r[k] >= tp:
            why = "target"
        elif stop_fn is not None and stop_fn(I[k]):
            why = "rule"
        if why:
            return {"ret": float(r[k]), "held": max(int(held[k]), 1), "why": why, "risk": risk}
    return {"ret": float(r[-1]), "held": max(int(held[-1]), 1), "why": "time", "risk": risk}


def fridays(D, start=21):
    return [i for i, d in enumerate(D["date"]) if d.weekday() == 4 and i >= start]


def exp_from(D, i, dte):
    return D["date"][i] + dt.timedelta(days=int(dte))


# ------------------------------------------------------------------ term-structure correction (sensitivity)
# Recorded TWS quotes (9 Oct - 3 Dec 2026, ATM |ln(K/F)/sqrt(T)| < 0.1) against the model: the model's ATM vol is right
# out to ~30 days but too high further out (VIX3M/VIX6M carry more wing premium than ATM options of the same tenor).
# Median model/quote by DTE bucket midpoint. 36 recorded days only, in a stressed month: a sensitivity, not a fix.
TERM_FIX = {"SPX": ([11, 19, 27, 38, 53, 75, 115], [0.984, 1.009, 1.007, 1.040, 1.052, 1.065, 1.091]),
            "RUT": ([11, 19, 27, 38, 53, 75, 115], [0.999, 0.997, 1.004, 1.024, 1.050, 1.063, 1.076])}
_orig_base_vol = bt.base_vol


def _fixed_base_vol(D, u, i, days):
    x, y = TERM_FIX[u]
    return _orig_base_vol(D, u, i, days) / np.interp(np.clip(np.asarray(days, float), 1, 365), x, y)


def term_fix(on=True):
    bt.base_vol = _fixed_base_vol if on else _orig_base_vol
