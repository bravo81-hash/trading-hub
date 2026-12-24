"""A trade day by day: the price, the P&L and the risk graph it had that evening. The hub's own marks where it kept them, else the model,
with each option's volatility read between the fills that tell it. The page says which days are which."""
from __future__ import annotations

from datetime import date, datetime

import numpy as np

from trading_hub.core import calendar, clock
from trading_hub.risk.metrics import RISK_FREE_RATE
from trading_hub.tradeplan.odds import _cdf

from .events import MULT, Contract, Fill, held, legs_json
from .split import Vols, adjusted, close_on, settled_at, worth, years

MAX_FRAMES, N_X, REACH = 60, 61, 0.25


def _prices(s: np.ndarray, c: Contract, t: float, vol: float) -> np.ndarray:
    if t <= 1e-8:
        return np.maximum(s - c.strike, 0.0) if c.right == "C" else np.maximum(c.strike - s, 0.0)
    sd, k = vol * np.sqrt(t), c.strike * np.exp(-RISK_FREE_RATE * t)
    d1 = np.log(s / k) / sd + sd / 2
    call = s * _cdf(d1) - k * _cdf(d1 - sd)
    return call if c.right == "C" else call - s + k


def _axis(spots: list[float], contracts: set[Contract]) -> tuple[np.ndarray, list[float]]:
    """(prices, the two the graph opens on): the prices it has seen and the strikes near them, then on to half and one and a half times, for zooming out."""
    lo, hi = min(spots), max(spots)
    ks = [c.strike for c in contracts if lo * (1 - REACH) <= c.strike <= hi * (1 + REACH)]
    a, b = min([lo, *ks]), max([hi, *ks])
    pad = max(0.12 * (b - a), 0.03 * hi)
    a, b = max(a - pad, 0.01), b + pad
    ks = [c.strike for c in contracts if 0.5 * a < c.strike < 1.5 * b]
    return np.unique(np.concatenate([np.linspace(0.5 * a, a, 9), np.linspace(a, b, N_X), np.linspace(b, 1.5 * b, 9), ks])), [round(a, 2), round(b, 2)]


def _settled(fills: list[Fill], closes: dict, at: datetime, now: datetime, live: float | None) -> float | None:
    """US$ from legs that had run out by `at`, at what they were in the money by. None when that day's price is missing."""
    q: dict[Contract, float] = {}
    for f in fills:
        if f.at <= at:
            q[f.c] = q.get(f.c, 0.0) + f.qty
    out = 0.0
    for c, n in q.items():
        if abs(n) > 1e-9 and c.ends <= at:
            s = settled_at(c, closes, now, live)
            if s is None:
                return None
            out += n * MULT * (max(s - c.strike, 0.0) if c.right == "C" else max(c.strike - s, 0.0))
    return out


def frames(fills: list[Fill], closes: dict[str, float], vols: Vols, now: datetime, end: datetime, *, live: float | None = None, final: float | None = None,
           kept: dict[str, float] | None = None, step_days: set[str] | None = None) -> dict | None:
    """{xs, days: [{d, s, pnl, src, held, now, end}]} from the first fill to `end` (his last fill, the last expiry, or now), or None without prices.
    `kept`: {day: the hub's own mark}; `final`: the P&L now, or the trade's result."""
    if adjusted(fills):
        return None
    d0, d1 = clock.us_date(fills[0].at), clock.us_date(end)
    days: list[date] = calendar.trading_days(d0, d1)
    if len(days) > MAX_FRAMES:                      # a long trade: every few sessions, and always the days something was done
        pick = {round(i) for i in np.linspace(0, len(days) - 1, MAX_FRAMES)}
        days = [d for i, d in enumerate(days) if i in pick or d.isoformat() in (step_days or ())]
    rows, spots = [], []
    for d in days:
        last = d == days[-1]
        at = min(calendar.session_close(d), now) if d == clock.us_date(now) else calendar.session_close(d)
        s = live if last and live and d == clock.us_date(now) else close_on(closes, d)
        if s is None:
            continue
        spots.append(s)
        rows.append((d.isoformat(), at, float(s), last))
    if len(rows) < 1:
        return None
    (xs, view), out = _axis(spots, {f.c for f in fills}), []
    for d, at, s, last in rows:
        q, cash = held(fills, at), -sum(f.qty * f.px * MULT + f.comm for f in fills if f.at <= at)
        settled = _settled(fills, closes, at, now, live)
        vs = {c: vols.at(c, at) for c in q}
        row = {"d": d, "s": round(s, 2), "held": legs_json(q), "pnl": None, "src": "model", "now": None, "end": None}
        if settled is not None and all(v is not None for v in vs.values()):
            cash += settled
            row["pnl"] = cash + sum(n * MULT * worth(c, s, years(c, at), vs[c]) for c, n in q.items())
            if q:
                first = min(c.ends for c in q)
                line = lambda when: np.round(cash + sum(n * MULT * _prices(xs, c, years(c, when), vs[c]) for c, n in q.items())).tolist()  # noqa: B023, E731
                row["now"], row["end"] = line(at), line(first)
        if last and final is not None:
            row["pnl"], row["src"] = final, "real"
        elif (kept or {}).get(d) is not None:
            row["pnl"], row["src"] = kept[d], "kept"
        if row["pnl"] is not None:
            row["pnl"] = round(row["pnl"], 2)
        out.append(row)
    return {"xs": np.round(xs, 2).tolist(), "view": view, "days": out}
