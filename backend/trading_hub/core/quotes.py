"""One rule for reading an option quote, and one price for crossing it (22 Dec 2026, Meta Muse review).

`mid` is None for a missing or crossed quote, never a guess. `at_fill` restates an idea at the bid/ask: buy at the ask,
sell at the bid, before commissions. It is shown beside the mid figures; gates, ranking and lots still read the mid
(Bhavik's choice, 22 Dec 2026).
"""
from __future__ import annotations

import math

MULT = 100.0
MODEL_SOURCES = ("model",)
LIVE = 1
NOT_LIVE = {2: "frozen", 3: "delayed", 4: "delayed and frozen"}   # TWS's market data types other than 1, live


def two_sided(bid, ask) -> bool:
    """A quote you could trade both ways: a zero bid is real for a far wing, a bid above the ask never is."""
    return all(isinstance(v, (int, float)) and math.isfinite(v) for v in (bid, ask)) and ask > 0 and 0 <= bid <= ask


def mid(bid, ask) -> float | None:
    return (bid + ask) / 2 if two_sided(bid, ask) else None


def data_type(q: dict) -> int | None:
    """TWS's own market data type of a quote: rows carry it as `mdt`, FLY chains saved before 24 Dec 2026 inside `source`. None: not said."""
    if "mdt" in q:
        return q["mdt"]
    m = None
    if (src := str(q.get("source") or "")).startswith("ib_mdt"):
        m = int(src[6:]) if src[6:].isdigit() else None
    return m


def not_live(q: dict) -> str | None:
    """How an option quote read from TWS is late ("delayed", "frozen"), or None for a live one and one that doesn't say (`data_type`)."""
    return NOT_LIVE.get(data_type(q)) or ("not live" if q.get("live") is False else None)


def _no_quote(lg: dict) -> str | None:
    """Why this leg can't be priced at the bid/ask, or None."""
    name = f"{abs(lg['strike']):g}{lg['right']} {lg.get('expiry') or ''}".strip()
    if lg.get("source") in MODEL_SOURCES or lg.get("src") in MODEL_SOURCES:
        return f"the {name} leg is a model price, not a quote"
    if lg.get("stale") or not two_sided(lg.get("bid"), lg.get("ask")):
        return f"the {name} leg has no usable bid and ask"
    return None


def natural(legs: list[dict]) -> float | None:
    """Net per share, longs at the ask and shorts at the bid (+ debit, - credit). None unless every leg is quoted."""
    if not legs or any(_no_quote(lg) for lg in legs):
        return None
    return sum(lg["qty"] * (lg["ask"] if lg["qty"] > 0 else lg["bid"]) for lg in legs)


def breakevens(levels: list[float], ys: list[float]) -> list[float]:
    out = []
    scale = max((abs(y) for y in ys), default=0.0) or 1.0
    eps = scale * 1e-4
    for i in range(1, len(ys)):
        a, b = ys[i - 1], ys[i]
        if abs(a) <= eps and abs(b) <= eps:
            continue
        if abs(a) <= eps:
            out.append(levels[i - 1])
        elif (a < 0) != (b < 0):
            out.append(levels[i - 1] + (levels[i] - levels[i - 1]) * (-a) / (b - a))
    res = []
    for x in out:
        if not res or abs(x - res[-1]) > 1e-6:
            res.append(round(x, 2))
    return res


def terminal(legs: list[dict], entry_usd: float, shares: int = 0, share_cost: float = 0.0) -> dict | None:
    """Exact expiry extremes of legs that share one expiry: P&L is a straight line between strikes, so it is read at 0,
    at every strike and from the slope beyond the last one. None when the legs span expiries (that needs a model).
    22 Dec 2026 (Meta Muse review): min/max over the drawn price range missed any strike outside it, so a short 80 /
    long 70 put spread at spot 100 showed "max loss +$200"."""
    if not legs or len({str(lg["expiry"]).replace("-", "")[:8] for lg in legs}) != 1:
        return None

    def pnl(s: float) -> float:
        v = sum(lg["qty"] * (max(s - lg["strike"], 0.0) if lg["right"] == "C" else max(lg["strike"] - s, 0.0)) for lg in legs)
        return v * MULT - entry_usd + shares * (s - share_cost)
    ks = sorted({float(lg["strike"]) for lg in legs})
    slope = sum(lg["qty"] for lg in legs if lg["right"] == "C") * MULT + shares
    pts = [0.0, *ks]
    ys = [pnl(s) for s in pts]
    hi, lo = max(ys), min(ys)
    if slope and ys[-1] * slope < 0:     # the last breakeven sits beyond the top strike
        pts.append(ks[-1] - 2 * ys[-1] / slope)
        ys.append(pnl(pts[-1]))
    return {"max_profit": None if slope > 0 else round(hi, 2), "max_loss": None if slope < 0 else round(lo, 2),
            "unbounded_up": slope > 0, "unbounded_loss": slope < 0,
            "breakevens": [b for b in breakevens(pts, ys) if b > 0]}


def at_fill(legs: list[dict], mid_usd: float, max_loss: float | None, max_profit: float | None = None,
            exp_pnl: float | None = None, shares: int = 0, share_cost: float = 0.0) -> dict:
    """The idea's dollars at the bid/ask instead of the mid. The payoff's shape doesn't depend on the entry price, so the
    extra cost (`slip`) moves every outcome by the same amount. {"why"} when a leg has no real quote."""
    net = natural(legs)
    if net is None:
        return {"why": next((w for w in map(_no_quote, legs) if w), "no legs")}
    cost = net * MULT
    slip = cost - mid_usd
    one = terminal(legs, cost, shares, share_cost)

    def less(v):
        return None if v is None else round(v - slip, 2)
    return {"cost": round(cost, 2), "slip": round(slip, 2), "max_loss": None if max_loss is None else round(max_loss + slip, 2),
            "max_profit": less(max_profit), "exp_pnl": less(exp_pnl), "breakevens": one["breakevens"] if one else None}
