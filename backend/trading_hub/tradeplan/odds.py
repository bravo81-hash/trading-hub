"""How a plan tends to end: the target first, the stop first, or the date first (24 Dec 2026).

A simulation, not a test on past data. The price takes random daily steps as large as its options say, with no trend up or down; every
option is priced each day by Black-Scholes at its own volatility of today. So it shows how the plan's exits share the outcomes
between them, not an edge: rules that need VIX or news are left out. "Ends in profit at expiry" says little about a trade that is
closed at a target weeks before (an A14 rarely ends inside its tent); this is the figure for those.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np

from trading_hub.core import calendar, clock
from trading_hub.modeler import figures as F  # noqa: N812
from trading_hub.risk import model as M  # noqa: N812

PATHS, MAX_STEPS, SEED = 2000, 260, 7      # every session for a year; until 24 Dec 2026 a trade over 45 sessions was looked at every few days
FAR = 0.07                                  # the volatility comes from the strike nearest the price: further away than this it is said
LEFT_OUT = {"roll": "rolling the short option", "decide": "adjusting", "adjust": "adjusting", "market": "the VIX exit", "pace": "the too-slow rule", "event": "earnings and dividends"}


def _cdf(x: np.ndarray) -> np.ndarray:
    """Normal CDF (Abramowitz-Stegun 26.2.17, error under 1e-7)."""
    k = 1 / (1 + 0.2316419 * np.abs(x))
    p = np.exp(-x * x / 2) / np.sqrt(2 * np.pi) * k * (0.319381530 + k * (-0.356563782 + k * (1.781477937 + k * (-1.821255978 + k * 1.330274429))))
    return np.where(x >= 0, 1 - p, p)


def _price(s: np.ndarray, k: float, years: float, vol: float, right: str) -> np.ndarray:
    if years <= 1e-8:
        return np.maximum(s - k, 0) if right == "C" else np.maximum(k - s, 0)
    sd = max(vol, 0.01) * np.sqrt(years)
    d1 = np.log(s / k) / sd + sd / 2
    call = s * _cdf(d1) - k * _cdf(d1 - sd)
    return call if right == "C" else call - s + k


def _pnl(p: F.Part, s: np.ndarray, at: datetime) -> np.ndarray:
    v = sum(x["qty"] * M.MULT * _price(s, x["strike"], (x["exp_at"].timestamp() - at.timestamp()) / M.YEAR_S, x["vol"], x["right"]) for x in p.legs)
    return p.base + v - p.model0 - p.let_go(at)


def simulate(parts: list[F.Part] | None, plan: dict, spot: float | None, iv: float | None, now: datetime) -> dict | None:
    """{target, stop, time_win, time_loss: shares of 1 (None when the plan has no such exit), left_out: the plan's rules it doesn't act on, days: how long it takes on average, avg: US$, end: the last day looked at} for the plan's own exits, or None when
    the trade can't be priced. A daily close decides, as the rules do."""
    if not parts or not spot or not iv:
        return None
    rules = {r["id"]: r for r in plan["exits"]}
    ends = [r["date"] for r in plan["exits"] if r["kind"] == "time" and r["date"]]
    first = min(p.first for p in parts)
    last = min([clock.us_date(first).isoformat(), *ends])
    days = [d for d in calendar.trading_days(clock.us_date(now), datetime.fromisoformat(last).date()) if calendar.session_close(d) > now]      # today's close too, while it is still ahead
    if not days:
        return None
    if len(days) > MAX_STEPS:       # a very long trade is looked at every few sessions: the shares barely move, the time does
        step = -(-len(days) // MAX_STEPS)
        days = days[::-1][::step][::-1]
    tgt, stp = (rules.get("target") or {}).get("usd"), (rules.get("stop") or {}).get("usd")
    floor = max([r["price"] for r in plan["exits"] if r["kind"] in ("close", "chart") and r["price"] and r["price"] < spot], default=None)
    rng = np.random.default_rng(SEED)
    half = rng.standard_normal((PATHS // 2, len(days)))
    z = np.vstack([half, -half])
    at = [min(calendar.session_close(d), first) for d in days]
    s, t0 = np.full(PATHS, float(spot)), now.timestamp()
    open_ = np.ones(PATHS, bool)
    kind, got, took = np.zeros(PATHS, int), np.zeros(PATHS), np.zeros(PATHS)
    for i, t in enumerate(at):
        dt = max((t.timestamp() - t0) / M.YEAR_S, 0.0)
        t0 = t.timestamp()
        s = s * np.exp(iv * np.sqrt(dt) * z[:, i] - iv * iv * dt / 2)
        y = sum(_pnl(p, s, t) for p in parts)
        end = i == len(at) - 1
        hit = np.where(y >= tgt, 1, 0) if tgt is not None else np.zeros(PATHS, int)
        if stp is not None:
            hit = np.where((hit == 0) & (y <= stp), 2, hit)
        if floor is not None:
            hit = np.where((hit == 0) & (s < floor), 2, hit)
        if end:
            hit = np.where(hit == 0, np.where(y > 0, 3, 4), hit)
        new = open_ & (hit > 0)
        kind[new], got[new], took[new] = hit[new], y[new], (t.timestamp() - now.timestamp()) / 86400
        open_ &= ~new
    share = lambda k: float((kind == k).mean())  # noqa: E731
    left_out = list(dict.fromkeys(LEFT_OUT[r["kind"]] for r in [*plan["manage"], *plan["exits"]] if r["kind"] in LEFT_OUT))
    return {"target": None if tgt is None else share(1), "stop": None if stp is None and floor is None else share(2), "left_out": left_out, "iv": iv, "time_win": share(3), "time_loss": share(4), "win": float((got > 0).mean()), "days": float(took.mean()), "avg": float(got.mean()), "end": last,
            "avg_win": float(got[got > 0].mean()) if (got > 0).any() else None, "avg_loss": float(got[got <= 0].mean()) if (got <= 0).any() else None, "paths": PATHS}
