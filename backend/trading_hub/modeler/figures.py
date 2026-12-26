"""What a modeled trade does: its curve today, on the way and at expiry, and the figures to decide on.

A trade is one or two parts. `added`: the legs he models, bought and sold at the mid. `held`: an open trade, exactly as Book > Manage
prices it. The combined view is their sum. A new trade's volatilities are solved from its own mids, so today's line starts at zero;
expiry is exact for both. Next to a held trade TWS's volatilities are used, as Manage does, so a leg he closes really cancels out.
Everything after today is the hub's model (Black-Scholes, volatility unchanged unless he moves it). Read-only.
"""
from __future__ import annotations

import copy
import math
from datetime import datetime, timedelta

from trading_hub.core import clock
from trading_hub.core.pricing import implied_vol
from trading_hub.risk import graph as G, model as M  # noqa: N812

from . import chain as C

NOTHING = 1e-6        # a price of zero, as near as a logarithm allows
_Z = [-4 + 8 * i / 400 for i in range(401)]
_W = [math.exp(-z * z / 2) for z in _Z]


class Part:
    """Legs and what they have made at a price and a time. What the model misses on a leg today (`gap`, risk/model._gaps) runs out with
    that leg, so at expiry only the strikes and what was paid count. `base`: the P&L now."""

    def __init__(self, legs: list[dict], base: float, spot: float, now: datetime):
        self.legs, self.base, self.spot, self.now = legs, base, spot, now
        self.first = min(x["exp_at"] for x in legs)
        self.model0 = M.value({"legs": legs}, spot, now)
        self.cost = sum(x["qty"] * M.MULT * (x.get("open_price") or 0.0) for x in legs)

    def at_vol(self, dv: float) -> Part:
        """The same part with volatility moved by `dv` points of 30-day volatility; longer options move less. Today's price stays the one paid."""
        p = copy.copy(self)
        p.legs = M.shifted(self.legs, dv, self.now)
        return p

    def follow(self, underlying: str) -> Part:
        """The same part with an index's volatility moving with the price, as on Book's risk graphs."""
        p = copy.copy(self)
        p.legs = M.follow(self.legs, underlying, self.spot)
        return p

    def let_go(self, at: datetime) -> float:
        return M.let_go(self.legs, self.now.timestamp(), at)

    def pnl(self, s: float, at: datetime) -> float:
        return self.base + M.value({"legs": self.legs}, s, at) - self.model0 - self.let_go(at)

    def closed(self, s: float) -> float:
        """At its own first expiry."""
        return self.pnl(s, self.first)


def held_part(t: dict, now: datetime) -> tuple[Part | None, dict]:
    """(the open trade as a part, the prepped trade); None when it can't be priced."""
    p = M.prep(t, now)
    if not p["priced"]:
        return None, p
    return Part(p["legs"], p["pnl_now"], p["spot"], now), p


def unquoted(chain: dict, legs: list[dict]) -> list[dict]:
    """The legs without a bid and ask: a strike dragged onto one of them goes back (BUG-114)."""
    ks = [C.key(x["expiry"], x["strike"], x["right"]) for x in legs]
    return [{"expiry": k[0], "strike": k[1], "right": k[2]} for k in ks if (chain["quotes"].get(k) or {}).get("mid") is None]


def added_part(chain: dict, legs: list[dict], now: datetime, held: list[dict] | None = None) -> Part | str:
    """The modeled legs as a part, or why they can't be priced. `held`: the legs of the open trade they are added to."""
    spot, out = chain["spot"], []
    vols = {C.key(x["expiry"], x["strike"], x["right"]): x["vol"] for x in held or []}
    for lg in legs:
        k = C.key(lg["expiry"], lg["strike"], lg["right"])
        q = chain["quotes"].get(k)
        if not q or q["mid"] is None:
            return f"no bid and ask for {lg['strike']:g}{lg['right']} {k[0]}" if q else f"{lg['strike']:g}{lg['right']} {k[0]} has not been read"
        out.append({"qty": float(lg["qty"]), "strike": k[1], "right": k[2], "expiry": k[0], "root": q["cls"] or chain["ticker"], "open_price": q["mid"],
                    "mark": {"mid": q["mid"], "iv": q["iv"], "src": M.MID_SRC, "bid": q["bid"], "ask": q["ask"], "delta": q["delta"]}})
    t = M.normalise({"id": None, "underlying": chain["ticker"], "spot": spot, "legs": out})
    for lg in t["legs"]:
        years = (lg["exp_at"].timestamp() - now.timestamp()) / M.YEAR_S
        if years <= 0:
            return f"{lg['strike']:g}{lg['right']} {lg['expiry']} has expired"
        k = C.key(lg["expiry"], lg["strike"], lg["right"])
        iv = lg["mark"]["iv"] if held is not None else implied_vol(lg["mark"]["mid"], spot, lg["strike"], years, 0.0, 0.0, lg["right"])
        lg["vol"] = vols.get(k) or iv or lg["mark"]["iv"]
        if not lg["vol"]:
            return f"no volatility for {lg['strike']:g}{lg['right']} {lg['expiry']}"
        lg["gap"] = lg["qty"] * M.MULT * lg["open_price"] - M.value({"legs": [lg]}, spot, now)
    return Part(t["legs"], 0.0, spot, now)


def root_of(x: dict) -> str:
    return str(x.get("root") or "").upper().replace("-", ".").replace(" ", ".")


def net(legs: list[dict]) -> list[dict]:
    """The legs of both parts as one position; a leg bought in one and sold in the other is gone. The SPX monthly and the weekly of one
    day are two contracts."""
    out: dict = {}
    for x in legs:
        k = (*C.key(x["expiry"], x["strike"], x["right"]), root_of(x))
        out[k] = {**x, "qty": out[k]["qty"] + x["qty"]} if k in out else {**x}
    return [x for x in out.values() if abs(x["qty"]) > 1e-9]


def outcome(parts: list[Part], end: datetime, spot: float) -> dict:
    """Best, worst and breakevens at `end`. None = no limit on that side."""
    legs = net([x for p in parts for x in p.legs])
    if not legs:       # everything is closed: what is made is made
        y = sum(p.pnl(spot, end) for p in parts)
        return {"max_gain": y, "max_loss": min(y, 0.0), "breakevens": [], "legs": []}
    f = lambda s: sum(p.pnl(s, end) for p in parts)  # noqa: E731
    ks = sorted({x["strike"] for x in legs})
    hi = max(3.0 * spot, 1.5 * ks[-1])
    xs = sorted({NOTHING * spot, *ks, *(spot * (0.02 + 0.01 * i) for i in range(200)), hi})
    ys = [f(x) for x in xs]
    up = sum(x["qty"] for x in legs if x["right"] == "C")
    bes, over = [], lambda y: y > -0.5       # noqa: E731  half a dollar is rounding, not a loss
    for a, b, ya, yb in zip(xs, xs[1:], ys, ys[1:]):
        if over(ya) == over(yb):
            continue
        for _ in range(40):
            m = (a + b) / 2
            a, b = (m, b) if over(f(m)) == over(ya) else (a, m)
        bes.append(round((a + b) / 2, 2))
    return {"max_gain": None if up > 1e-9 else max(ys), "max_loss": None if up < -1e-9 else min(min(ys), 0.0), "breakevens": bes, "legs": legs}


def odds(parts: list[Part], end: datetime, spot: float, iv: float, now: datetime, floor: float | None) -> dict:
    """How often it ends above zero, and at (almost) its worst, if the price spreads the way its options say it will."""
    sig = iv * math.sqrt(max((end.timestamp() - now.timestamp()) / M.YEAR_S, 0.0))
    ys = [sum(p.pnl(spot * math.exp(sig * z - sig * sig / 2), end) for p in parts) for z in _Z]
    tw = sum(_W)
    return {"pop": sum(w for y, w in zip(ys, _W) if y > 0) / tw,
            "p_worst": None if not floor else sum(w for y, w in zip(ys, _W) if y <= 0.95 * floor) / tw}


def graph(tid: str, parts: list[Part], end: datetime, spot: float, now: datetime, rng: float, days: float, dv: float, label: dict,
          strikes=()) -> dict:
    """One view in the shape every risk graph of the hub is drawn from (risk/graph.trade_graph): five lines to `end`.
    It opens on -rng..+rng and runs on past it, for zooming out. `strikes`: of every view drawn beside this one, so all share their prices."""
    xs = G.axis(rng, rng, {k / spot - 1 for k in (*strikes, *(x["strike"] for p in parts for x in p.legs))})
    levels = [spot * (1 + x) for x in xs]
    moved = [p.at_vol(dv) for p in parts]
    line = lambda at: [sum(p.pnl(s, at) for p in moved) for s in levels]  # noqa: E731
    worst = lambda ys: {"pnl": min(ys), "move": xs[ys.index(min(ys))]}  # noqa: E731
    left = max((end - now).total_seconds() / 86400, 0.0)
    steps = []
    for d in [*sorted({round(left * i / 4) for i in range(4)}), None]:
        ys = line(end if d is None else min(now + timedelta(days=d), end))
        steps.append({"label": "Expiry" if d is None else f"T+{d}", "days": round(left, 1) if d is None else d, "ys": ys, "worst": worst(ys)})
    at = min(now + timedelta(days=days), end)
    curves = {"today": line(now), "dated": line(at), "expiry": steps[-1]["ys"]}
    legs = net([x for p in parts for x in p.legs])
    return {"id": tid, "status": "ok", "model": True, "xs": xs, "levels": levels, "view": [spot * (1 - rng), spot * (1 + rng)], "spot": spot, "steps": steps, "follow": any(x.get("from") is not None for x in legs), **curves, "worst": {k: worst(v) for k, v in curves.items()},
            "at": at.isoformat(), **({"vol_shift": M.shift_by_expiry(legs, dv, now)} if dv else {}), "greeks": greeks(moved, spot, now), "sd": M.spread(legs, spot, end, now),
            "trade": {"id": tid, **label, "spot": spot, "margin": None, "pnl_now": sum(p.pnl(spot, now) for p in parts), "first_exp": end.isoformat(), "legs": [
                {"qty": x["qty"], "strike": x["strike"], "right": x["right"], "expiry": x["expiry"], "vol": x["vol"], "exp_at": x["exp_at"].isoformat()} for x in legs]}}


def greeks(parts: list[Part], spot: float, now: datetime) -> dict:
    from trading_hub.risk.greeklines import at_spot      # built on this module, through tradeplan.odds
    h, f = spot * 0.001, lambda s, at=now, dv=0.0: sum(M.value({"legs": M.held(p.legs)}, s, at, dv) for p in parts)
    v0, up, dn = f(spot), f(spot + h), f(spot - h)
    return {"delta": (up - dn) / (2 * h), "gamma": (up - 2 * v0 + dn) / (h * h), "theta": f(spot, now + M.DAY) - v0, "vega": f(spot, now, 0.01) - v0,
            "dollar_delta_1pct": (up - dn) / (2 * h) * spot * 0.01, **at_spot([x for p in parts for x in p.legs], spot, now)}


def table(parts: list[Part], end: datetime, spot: float, now: datetime, step: float, dv: float) -> dict:
    """P&L by price (down) and date (across): eleven prices, `step` of the price apart, and up to six dates."""
    left = max((end - now).total_seconds() / 86400, 0.0)
    days = sorted({round(left * i / 5) for i in range(5)})
    at, moved = [min(now + timedelta(days=d), end) for d in days] + [end], [p.at_vol(dv) for p in parts]
    moves = [round(step * i, 6) for i in range(5, -6, -1)]
    return {"moves": moves, "prices": [round(spot * (1 + m), 2) for m in moves],
            "dates": [clock.us_date(x).isoformat() for x in at], "days": [*days, None],
            "cells": [[round(sum(p.pnl(spot * (1 + m), x) for p in moved)) for x in at] for m in moves]}


def reach(chain: dict, scenarios: list[list[dict]], end: datetime, now: datetime) -> float:
    """How far left and right the graph goes: two expected moves and every strike, between 5% and 60%."""
    spot, iv = chain["spot"], chain["iv"] or 0.3
    em = 2.2 * iv * math.sqrt(max((end.timestamp() - now.timestamp()) / M.YEAR_S, 1 / 365))
    far = max((abs(x["strike"] / spot - 1) for legs in scenarios for x in legs), default=0.0) * 1.15
    return round(min(max(em, far, 0.05), 0.6), 3)


def fill(legs: list[dict]) -> dict:
    """What it costs per share at the mid, and buying at the ask and selling at the bid. + is paid, − is received."""
    mid = sum(x["qty"] * x["open_price"] for x in legs)
    two = all(x["mark"]["bid"] is not None and x["mark"]["ask"] is not None for x in legs)
    nat = sum(x["qty"] * (x["mark"]["ask"] if x["qty"] > 0 else x["mark"]["bid"]) for x in legs) if two else None
    return {"mid": round(mid, 2), "natural": None if nat is None else round(nat, 2), "slip": None if nat is None else round(M.MULT * (nat - mid))}


def capital(legs: list[dict], max_loss: float | None, cost: float = 0.0) -> tuple[float | None, str]:
    """(US$ the trade ties up, how that was worked out). IBKR's own margin is only known once the order is in TWS. A diagonal can lose
    all it cost, though at the first expiry the later option is still worth something: then the cost (`cost`, US$ paid) counts."""
    if len(legs) == 1 and legs[0]["right"] == "P" and legs[0]["qty"] < 0:
        return -legs[0]["qty"] * M.MULT * legs[0]["strike"], "cash to buy the shares (a margin account ties up less)"
    if max_loss is None:
        return None, "nothing caps its loss: TWS shows the margin"
    if len({x["expiry"] for x in legs}) > 1 and cost > -max_loss:
        return cost, "what it costs: all of that can go if you hold the later option too"
    return (-max_loss if max_loss < -1 else None), "the most it can lose"
