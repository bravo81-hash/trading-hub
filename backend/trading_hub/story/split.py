"""Why a trade made or lost money (24 Dec 2026): each piece of it, from its fill to its close (or to now), split into time passing, the price
moving and volatility changing, plus what it cost to trade.

A model. The volatility is worked out from each fill with the stock's or index's price at that moment. The hub has daily closes, not every
minute, so a fill before the close uses the point on the way between the two closes around it. The result is split one session at a time, on
the closes the price really passed through, not in one jump from entry to exit, which would price a put with its last days' volatility months
earlier. Within a session each effect gets its average share over every
order they could have come in (Shapley): the parts always add up to the real result. What no volatility can
explain (a fill away from the model's price, mostly deep in the money options) is shown as its own part, never hidden in another.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date, datetime, timedelta

import numpy as np

from trading_hub.core import calendar, clock, pricing
from trading_hub.risk.metrics import DIVIDEND_YIELD, RISK_FREE_RATE
from trading_hub.risk.model import YEAR_S
from trading_hub.tradeplan.odds import _cdf

from .events import MULT, Contract, Fill, pieces

PARTS = ("time", "price", "vol", "costs", "other")
VOL_OK = (0.03, 3.0)
OVERNIGHT = 0.25          # share of a day's move that comes before the open
MISFIT, MISFIT_USD = 0.02, 200.0     # an option this far under what it is in the money by (share of the price) belongs to another price: a split, or a wrong day
DOUBT, VAGUE = 0.003, 0.10     # how far off the price of the minute can be (share of it: only closes are known), and the volatility error that is too much
AM_ROOM = 0.02            # an opening price this far past a strike would be a wilder open than the closes on both sides show
STALE_DAYS = 5            # a close older than this says nothing about the day


def years(c: Contract, at: datetime) -> float:
    return max((c.ends.timestamp() - at.timestamp()) / YEAR_S, 0.0)


def worth(c: Contract, spot: float, t: float, vol: float) -> float:
    return pricing.bs_price(spot, c.strike, t, RISK_FREE_RATE, DIVIDEND_YIELD, vol, c.right)


def _worths(c: Contract, s: np.ndarray, t: np.ndarray, vol: np.ndarray) -> np.ndarray:
    """`worth` for many moments at once."""
    left, k = np.maximum(t, 1e-9), c.strike * np.exp(-RISK_FREE_RATE * t)
    sd = vol * np.sqrt(left)
    d1 = np.log(s * np.exp(-DIVIDEND_YIELD * t) / k) / sd + sd / 2
    call = s * np.exp(-DIVIDEND_YIELD * t) * _cdf(d1) - k * _cdf(d1 - sd)
    v = call if c.right == "C" else call - s * np.exp(-DIVIDEND_YIELD * t) + k
    return np.where(t <= 1e-8, np.maximum(s - c.strike, 0.0) if c.right == "C" else np.maximum(c.strike - s, 0.0), v)


def close_on(closes: dict[str, float], d: date) -> float | None:
    """The close of `d`, or of the last session before it when `d` has none."""
    for back in range(STALE_DAYS):
        v = closes.get((d - timedelta(days=back)).isoformat())
        if v:
            return float(v)
    return None


def spot_at(closes: dict[str, float], at: datetime, now: datetime | None = None, live: float | None = None) -> float | None:
    """The price at a moment: the live one now, a close at the close, and in between the point on the way from the close before."""
    if live and now and abs((now - at).total_seconds()) < 60:
        return live
    d = clock.us_date(at)
    end, open_ = calendar.session_close(d), calendar.session_open(d)
    today = closes.get(d.isoformat()) or (live if now and clock.us_date(now) == d else None)
    before = close_on(closes, d - timedelta(days=1))
    if end is None or not today:
        return float(today) if today else before
    if at >= end or not before:
        return float(today)
    if at <= open_:
        done = OVERNIGHT
    else:
        done = OVERNIGHT + (1 - OVERNIGHT) * (at - open_).total_seconds() / (end - open_).total_seconds()
    return before + (float(today) - before) * done


def settled_at(c: Contract, closes: dict[str, float], now: datetime | None = None, live: float | None = None) -> float | None:
    """The price a contract settled at. An index monthly settles on its opening prices, which the hub doesn't keep: the closes on both
    sides answer when it is clearly worth nothing, else None."""
    end = clock.us_date(c.ends)
    if not c.am:
        return spot_at(closes, c.ends, now, live)
    a, b = close_on(closes, end - timedelta(days=1)), closes.get(end.isoformat()) or (live if now and clock.us_date(now) == end else None)
    if not a or not b:
        return None
    worthless = all(x < c.strike * (1 - AM_ROOM) if c.right == "C" else x > c.strike * (1 + AM_ROOM) for x in (a, b))
    return float(a) if worthless else None


def adjusted(fills: list[Fill]) -> str | None:
    """An option changed by a split or a merger (its root ends in a number) no longer stands for 100 plain shares."""
    return next((f.c.root for f in fills if f.c.root and f.c.root[-1].isdigit()), None)


def solve(c: Contract, px: float, spot: float | None, at: datetime) -> float | None:
    """The volatility a price implies, or None when the price says nothing about it: next to no time value, below intrinsic, or so near expiry
    that the small doubt about the stock's price at that minute moves the volatility by more than VAGUE (BUG-81: 195% an hour before expiry)."""
    t = years(c, at)
    if not spot or t <= 0:
        return None
    v = pricing.implied_vol(px, spot, c.strike, t, RISK_FREE_RATE, DIVIDEND_YIELD, c.right)
    if v is None or not VOL_OK[0] < v < VOL_OK[1]:
        return None
    g = pricing.bs_greeks(spot, c.strike, t, RISK_FREE_RATE, DIVIDEND_YIELD, v, c.right)
    return v if g["vega"] > 2e-5 * spot and abs(g["delta"]) * DOUBT * spot / (100 * g["vega"]) < VAGUE else None


class Vols:
    """Each contract's volatility at the moments it is known (fills, the hub's marks, now), read in between by a straight line."""

    def __init__(self):
        self.known: dict[Contract, list[tuple[float, float]]] = {}

    def add(self, c: Contract, at: datetime, vol: float | None) -> None:
        if vol is not None:
            self.known.setdefault(c, []).append((at.timestamp(), vol))

    def _line(self, c: Contract, t: float) -> float | None:
        xs = sorted(self.known.get(c) or [])
        if not xs:
            return None
        if t <= xs[0][0]:
            return xs[0][1]
        for (a, u), (b, w) in zip(xs, xs[1:]):
            if t <= b:
                return u + (w - u) * (t - a) / (b - a) if b > a else w
        return xs[-1][1]

    def at(self, c: Contract, when: datetime) -> float | None:
        """Its own line, else the average of the trade's other options with the same expiry, else of all of them."""
        t = when.timestamp()
        if (own := self._line(c, t)) is not None:
            return own
        for same in (True, False):
            got = [v for k in self.known if (k.expiry == c.expiry or not same) and (v := self._line(k, t)) is not None]
            if got:
                return sum(got) / len(got)
        return None


def share(f: Callable[[float, float, float], float], a: tuple, b: tuple) -> tuple[float, float, float]:
    """How much of f(b) - f(a) each of the three inputs brought, averaged over the six orders they could change in."""
    v = {(i, j, k): f(b[0] if i else a[0], b[1] if j else a[1], b[2] if k else a[2]) for i in (0, 1) for j in (0, 1) for k in (0, 1)}
    out = []
    for n in range(3):
        o = [m for m in range(3) if m != n]
        got = 0.0
        for x in (0, 1):
            for y in (0, 1):
                lo = [0, 0, 0]
                lo[o[0]], lo[o[1]] = x, y
                hi = list(lo)
                hi[n] = 1
                got += (1 / 3 if x == y else 1 / 6) * (v[tuple(hi)] - v[tuple(lo)])
        out.append(got)
    return out[0], out[1], out[2]


def walk(c: Contract, a: tuple, b: tuple, closes: dict[str, float], vols: Vols) -> tuple[float, float, float]:
    """What time, price and volatility brought from a to b, each (moment, price, volatility), added up session by session."""
    way = [a]
    for d in calendar.trading_days(clock.us_date(a[0]), clock.us_date(b[0])):
        when = calendar.session_close(d)
        if a[0] < when < b[0] and (s := closes.get(d.isoformat())) and (v := vols.at(c, when)) is not None:
            way.append((when, float(s), v))
    way.append(b)
    t, s, v = np.array([years(c, x[0]) for x in way]), np.array([x[1] for x in way], float), np.array([x[2] for x in way], float)
    got = share(lambda t_, s_, v_: _worths(c, s_, t_, v_), (t[:-1], s[:-1], v[:-1]), (t[1:], s[1:], v[1:]))
    return float(got[0].sum()), float(got[1].sum()), float(got[2].sum())


def split(fills: list[Fill], closes: dict[str, float], now: datetime, *, live: float | None = None, marks: dict[Contract, float] | None = None,
          vols: Vols | None = None, since: dict | None = None) -> dict:
    """{ok, why, pnl, time, price, vol, costs, other, legs: [...]}. `marks`: what each contract still on is worth now. `since`: a reading
    {at, spot, mids: {contract: mid}} to start from instead of the fills (the last close). Without a price for one piece there is no split."""
    if (odd := adjusted(fills)):
        return {"ok": False, "why": f"{odd} is an adjusted option: it doesn't stand for 100 shares of the stock"}
    vols = vols or learn(fills, closes, now, live=live, marks=marks)
    out, legs = dict.fromkeys(PARTS, 0.0), {}
    start = since["at"] if since else None
    out["costs"] = -sum(f.comm for f in fills if start is None or f.at > start)
    for p in pieces(fills):
        c, at0, px0, s0 = p["c"], p["at0"], p["px0"], None
        if start is not None and p["at1"] is not None and p["at1"] <= start or start is not None and c.ends <= start:
            continue
        if start is not None and at0 <= start:
            if (px0 := since["mids"].get(c)) is None:
                return {"ok": False, "why": f"no price kept for the {c.label} at the last close"}
            at0, s0 = start, since["spot"]
        s0 = s0 or spot_at(closes, at0, now, live)
        at1, px1 = p["at1"], p["px1"]
        if at1 is None:
            if c.ends <= now:                         # ran out: worth what it is in the money by
                at1 = c.ends
                s1 = settled_at(c, closes, now, live)
                if s1 is None and c.am:
                    return {"ok": False, "why": f"the {c.label} settled on the opening prices of {c.expiry}, which the hub doesn't keep"}
                if s1 is None:
                    return {"ok": False, "why": f"no daily price for the day the {c.label} expired, {c.expiry}"}
                px1 = max(s1 - c.strike, 0.0) if c.right == "C" else max(c.strike - s1, 0.0)
            else:
                at1, px1 = now, (marks or {}).get(c)
                if px1 is None:
                    return {"ok": False, "why": f"no price now for the {c.label} {c.expiry}"}
        s1 = spot_at(closes, at1, now, live)
        if s0 is None or s1 is None:
            return {"ok": False, "why": f"no daily price of the {'stock' if c.root not in ('SPX', 'SPXW', 'RUT', 'RUTW') else 'index'} for {(d := clock.us_date(at0 if s0 is None else at1)).day} {d:%b %Y}"}
        for s, at in ((s0, at0), (s1, at1)):          # a stock split since: the daily prices are restated, the strike isn't
            if not c.strike / 5 < s < c.strike * 5:
                return {"ok": False, "why": f"the daily price {s:,.2f} on {(d := clock.us_date(at)).day} {d:%b} is nowhere near the {c.label}: a stock split?"}
        for px, s, at in ((px0, s0, at0), (px1, s1, at1)):
            if (max(s - c.strike, 0.0) if c.right == "C" else max(c.strike - s, 0.0)) - px > MISFIT * s:
                return {"ok": False, "why": f"the {c.label} at {px:g} on {(d := clock.us_date(at)).day} {d:%b} doesn't fit the price of the day, {s:,.2f}"}
        v0 = solve(c, px0, s0, at0) or vols.at(c, at0)
        t1 = years(c, at1)
        v1 = (solve(c, px1, s1, at1) or vols.at(c, at1) if t1 > 0 else None) or v0
        if v0 is None or v1 is None:
            return {"ok": False, "why": f"the price of the {c.label} says nothing about its volatility"}
        dt, ds, dv = walk(c, (at0, s0, v0), (at1, s1, v1), closes, vols)
        k = p["qty"] * MULT
        row = {"time": k * dt, "price": k * ds, "vol": k * dv, "other": k * (px1 - px0 - dt - ds - dv)}
        for name, x in row.items():
            out[name] += x
        g = legs.setdefault((c, p["qty"] > 0), {"qty": 0.0, "strike": c.strike, "right": c.right, "expiry": c.expiry, "pnl": 0.0, "time": 0.0, "price": 0.0, "vol": 0.0, "other": 0.0, "on": False})
        g["qty"] += p["qty"]
        g["on"] = g["on"] or (p["at1"] is None and c.ends > now)
        g["pnl"] += k * (px1 - px0)
        for name, x in row.items():
            g[name] += x
    if any(not math.isfinite(x) for x in out.values()):
        return {"ok": False, "why": "the prices don't add up to a volatility"}
    if abs(out["other"]) > max(MISFIT_USD, abs(out["time"]) + abs(out["price"]) + abs(out["vol"])):
        return {"ok": False, "why": "most of the result doesn't fit the daily prices, so its parts would mislead"}
    return {"ok": True, "why": None, "pnl": sum(out.values()), **out, "legs": sorted(legs.values(), key=lambda g: (g["expiry"], g["strike"]))}


def learn(fills: list[Fill], closes: dict[str, float], now: datetime, *, live: float | None = None, marks: dict[Contract, float] | None = None, kept: list[dict] | None = None) -> Vols:
    """What every fill, every kept reading and the prices of now say about each contract's volatility."""
    v = Vols()
    for f in fills:
        v.add(f.c, f.at, solve(f.c, f.px, spot_at(closes, f.at, now, live), f.at))
    for m in kept or []:
        for c, mid in m["mids"].items():
            if mid is not None:
                v.add(c, m["at"], solve(c, mid, m["spot"], m["at"]))
    for c, mid in (marks or {}).items():
        if mid is not None and live:
            v.add(c, now, solve(c, mid, live, now))
    return v
