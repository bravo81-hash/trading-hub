"""C13 stress test (24 Dec 2026, an idea from Optiverse): the whole book on a grid of market moves against volatility, and
every past market day (or week) since the VIX began replayed on today's trades.

A model, not a forecast: each leg is repriced by Black-Scholes at its own volatility of now, as on every other risk graph.
- Stocks move by their own beta to SPX over the last year when the hub has the prices, else one for one, and the answer says which.
- A volatility shift is in points of 30-day volatility. Longer options move less, by the square root of time: a two-year call
  doesn't gain 25 points because the VIX did. (Limits and Overnight gap move every option by the full amount, so their figures differ.)
- The first two rows go with the move (`volmove`): "usual" is what fixed strikes were measured to do, "crash" the whole jump on every strike, for a stock only where it costs him.
- A past day brings its own SPX move and its own VIX change, turned into a fixed strike's change by `volmove.past`; the harsher reading
  adds the VIX's whole change. A rise is added in points, a fall is taken as a share, so a drop from 80 to 60 can't take today's
  volatility below nothing.
Trades with no price are left out and named, never counted as zero.
- Shares and index futures count too, and options IBKR holds that the ONE report lacks (`whole`): a hedge bought today has to show.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np

from trading_hub.tradeplan.odds import _cdf

from . import volmove
from .limits import navs_usd
from .model import MULT, REF_DAYS, RUT_BETA, YEAR_S, ok, prep, reach

MOVES = (-20, -15, -10, -7, -5, -3, 0, 3, 5, 10)      # SPX, %
IVS = (-5, 0, 5, 10, 20, 30)                         # points of 30-day volatility
USUAL, CRASH, WITH = 0, 1, 2                          # the rows that go with the move, and where IVS starts
BETA_MIN_DAYS, BETA_RANGE = 120, (-3.5, 3.5)      # below zero: an inverse fund is a hedge, not a flat line
SPANS = {"day": (1, 1), "week": (5, 7)}              # sessions looked back over, calendar days that pass
NAMED = {"1997-10-27": "Asian crisis", "1998-08-31": "Russia defaults", "2001-09-17": "Markets reopen after 9/11", "2008-09-29": "Congress rejects the bank rescue",
         "2008-10-13": "Banks are rescued", "2008-10-15": "Financial crisis", "2010-05-06": "Flash crash", "2011-08-08": "US loses its AAA rating", "2015-08-24": "China sell-off",
         "2018-02-05": "Volatility funds collapse", "2020-03-16": "Covid", "2020-03-24": "Covid rescue rally", "2024-08-05": "Yen carry unwind", "2025-04-04": "Tariffs", "2025-04-09": "Tariff pause"}
WORST_N, CLOUD_N = 12, 1500


def soft(t: dict) -> str | None:
    """Why a priced trade's stress figure is weaker than it looks: a stand-in volatility can make a put's loss several times too small."""
    n = sum(1 for lg in t["legs"] if lg["iv_src"] != "TWS")
    out = [f"{n} of {len(t['legs'])} options have no volatility of their own: " + ("a flat 20% stands in" if any(lg["iv_src"].startswith("default") for lg in t["legs"]) else "the average of their expiry stands in")] if n else []
    if t["basis"] != "live":
        out.append({"snapshot": "its prices are not live", "full": "its P&L is the last fully priced one"}.get(t["basis"], "a leg has no price"))
    return "; ".join(out) or None


def whole(data: dict) -> tuple[list[dict], list[dict]]:
    """Everything IBKR holds that can be priced: (ONE's trades and the options ONE lacks, shares and futures)."""
    return [*data["trades"], *(data.get("extra") or [])], data.get("held") or []


def as_held(raw: dict) -> dict:
    """The trade as IBKR holds it now. What a leg cost and what earlier legs made don't matter here: only the change from now does."""
    return {**raw, "realized_missing": False, "legs": [lg if lg.get("open_price") is not None else {**lg, "open_price": 0.0} for lg in raw["legs"] if not lg.get("gone")]}


def beta_for(u: str, betas: dict[str, float] | None) -> float | None:
    """How far a name moves for each 1% of the S&P 500; None when the hub has no year of prices for it."""
    if u in ("SPX", "SPY", "XSP"):
        return 1.0
    if u == "RUT":
        return RUT_BETA
    if u == "SH":                 # made to move against the S&P, as SPY is made to move with it. Without a year of prices it counted as one for one WITH it (BUG-164)
        return -1.0
    b = (betas or {}).get(u)
    return float(b) if ok(b) else None


class Book:
    """The priced trades as arrays, so thousands of days cost one pass."""

    def __init__(self, trades: list[dict], now: datetime, betas: dict[str, float] | None = None, account: str | None = None, held: list[dict] | None = None):
        self.now, self.trades, self.skipped = now, [], []
        for raw in trades:
            if account and raw.get("account") != account:
                continue
            t = prep(as_held(raw), now)
            if t["priced"]:
                self.trades.append(t)
            else:
                self.skipped.append({"id": t.get("id"), "name": t.get("name"), "account": t.get("account"), "why": t["unpriced_why"]})
        # shares and futures: no options in them, so a move is worth the same at every price
        self.trades += [{**h, "strategy": None, "legs": [], "basis": "live"} for h in held or [] if not account or h["account"] == account]
        self.flat = np.array([t.get("usd", 0.0) for t in self.trades], float)        # US$ held in shares and futures, below zero when short
        legs = [(i, t, lg) for i, t in enumerate(self.trades) for lg in t["legs"]]
        arr = lambda f: np.array([f(t, lg) for _i, t, lg in legs], float)  # noqa: E731
        self.owner = np.array([i for i, *_ in legs], int)
        self.qty, self.k = arr(lambda t, lg: lg["qty"] * MULT), arr(lambda t, lg: lg["strike"])
        self.s0, self.vol = arr(lambda t, lg: t["spot"]), arr(lambda t, lg: lg["vol"])
        self.secs = arr(lambda t, lg: lg["exp_at"].timestamp() - now.timestamp())
        self.call = np.array([lg["right"] == "C" for *_x, lg in legs], bool)
        self.reach = np.array([reach(s) for s in self.secs], float)
        self.beta, self.guessed = [], []
        for t in self.trades:
            b = beta_for(t["underlying"], betas)
            self.beta.append(1.0 if b is None else b)
            if b is None:
                self.guessed.append(t["underlying"])
        self.legbeta = np.array([self.beta[i] for i in self.owner], float)
        self.base = self._value(self.s0[None, :], self.vol[None, :], 0.0)[0]

    def _value(self, s: np.ndarray, vol: np.ndarray, days: float) -> np.ndarray:
        """US$ per leg, one row per scenario."""
        t = np.maximum(self.secs - days * 86400, 0.0) / YEAR_S
        s, vol = np.maximum(s, 0.01), np.maximum(vol, 0.01)
        live = t > 1e-8
        sd = vol * np.sqrt(np.where(live, t, 1.0))
        d1 = np.log(s / self.k) / sd + sd / 2
        call = np.where(live, s * _cdf(d1) - self.k * _cdf(d1 - sd), np.maximum(s - self.k, 0.0))
        return self.qty * np.where(self.call, call, call - s + self.k)

    def _moves(self, move: np.ndarray, own: dict | None = None) -> np.ndarray:
        """Each leg's underlying's own move, one row per scenario."""
        m = move[:, None] * self.legbeta[None, :]
        for u, x in (own or {}).items():
            cols = [j for j, i in enumerate(self.owner) if self.trades[i]["underlying"] == u]
            if cols:
                m[:, cols] = np.where(np.isfinite(x)[:, None], x[:, None], m[:, cols])
        return m

    def index_moves(self, move: np.ndarray, own: dict | None = None) -> np.ndarray:
        """The index move each leg's volatility answers to: RUT options to RUT's, everything else to SPX's."""
        rut = np.array([self.trades[i]["underlying"] in ("RUT", "IWM") for i in self.owner], bool)
        return np.where(rut[None, :], self._moves(move, own), move[:, None])

    def usual(self, move: np.ndarray, days: float = 0.0) -> np.ndarray:
        """`change` with volatility doing what it was measured to do."""
        return self.change(move, dv=volmove.usual(self.index_moves(move)), days=days)

    def crash(self, move: np.ndarray, days: float = 0.0) -> np.ndarray:
        """The whole jump on every index strike. A stock's own jump was never measured, so its trades take it only where that costs them:
        counted as a gain, it made this row milder than `usual` for a book of long stock options (BUG-168)."""
        out = self.change(move, dv=volmove.crash(move), days=days)
        return self.harsher(out, self.usual(move, days))

    def harsher(self, crash: np.ndarray, usual: np.ndarray) -> np.ndarray:
        """`crash`, but never milder than `usual` for a stock's options."""
        stock = np.array([t["underlying"] not in volmove.MEASURED for t in self.trades], bool)
        return np.where(stock[None, :], np.minimum(crash, usual), crash)

    def change(self, move: np.ndarray, vix0: np.ndarray | None = None, dv: np.ndarray | None = None, days: float = 0.0, own: dict | None = None) -> np.ndarray:
        """P&L per scenario (rows) and trade (columns). `move`: the SPX move as a fraction; `dv`: the change in 30-day volatility as a fraction
        (0.05 = 5 points), one per scenario or one per scenario and leg; with `vix0` a fall is taken as a share of it. `own`: {underlying: its
        own move}, NaN where unknown."""
        m = self._moves(move, own)
        shift = np.zeros((len(move), 1)) if dv is None else dv if dv.ndim == 2 else dv[:, None]
        up = self.vol[None, :] + shift * self.reach[None, :]
        if vix0 is not None:
            share = 1 + shift / vix0[:, None] * self.reach[None, :]
            up = np.where(shift < 0, self.vol[None, :] * share, up)
        legs = self._value(self.s0[None, :] * (1 + m), up, days) - self.base[None, :]
        out = np.zeros((len(move), len(self.trades)))
        np.add.at(out.T, self.owner, legs.T)
        for i in np.flatnonzero(self.flat):
            x = (own or {}).get(self.trades[i]["underlying"])
            by_beta = move * self.beta[i]
            out[:, i] += self.flat[i] * (by_beta if x is None else np.where(np.isfinite(x), x, by_beta))
        return out

    def about(self) -> list[dict]:
        return [{"id": t["id"], "name": t.get("name"), "account": t["account"], "underlying": t["underlying"], "strategy": t.get("strategy"), "beta": b, "soft": soft(t)}
                for t, b in zip(self.trades, self.beta)]


def beta_of(stock, spx) -> float | None:
    """Slope of a stock's daily moves on SPX's over the last year, from two {date: close}. None when too few days match."""
    return (link_of(stock, spx) or (None,))[0]


def link_of(stock, spx) -> tuple[float, float] | None:
    """(beta, correlation) of a stock's daily moves with SPX's over the last year. The correlation says how far an S&P hedge can be trusted on it."""
    days = sorted(set(stock) & set(spx))[-253:]
    if len(days) < BETA_MIN_DAYS:
        return None
    a, b = (np.diff(np.log(np.array([x[d] for d in days], float))) for x in (stock, spx))
    keep = np.isfinite(a) & np.isfinite(b)
    a, b = a[keep], b[keep]
    if len(a) < BETA_MIN_DAYS - 1 or b.var() <= 0 or a.var() <= 0:
        return None
    return float(min(max(np.cov(a, b)[0, 1] / b.var(ddof=1), BETA_RANGE[0]), BETA_RANGE[1])), float(np.corrcoef(a, b)[0, 1])


def grid(trades: list[dict], now: datetime, betas: dict | None = None, margins: dict | None = None, held: list[dict] | None = None, out: list[dict] | None = None,
         days: int = 0) -> dict:
    """`days`: how many calendar days pass before the move, so time is in it. `out`: what IBKR holds that has no price here (feed.holdings), named with the trades left out. Every trade's result in every cell, so the page can add up any account and say which trades make a cell."""
    b = Book(trades, now, betas, held=held)
    b.skipped += out or []
    if not b.trades:
        return {"status": "missing", "why": f"none of the {len(trades)} open trades has a price" if trades else "no open trades", "skipped": b.skipped}
    mv, iv = np.meshgrid(np.array(MOVES) / 100, np.array(IVS) / 100)      # rows: volatility, columns: the move
    res = b.change(mv.ravel(), dv=iv.ravel(), days=days).reshape(len(IVS), len(MOVES), len(b.trades))
    m = np.array(MOVES) / 100
    res = np.concatenate([b.usual(m, days)[None], b.crash(m, days)[None], res])
    pts = lambda f: np.round(100 * f(m), 1).tolist()  # noqa: E731
    rows = [{"key": "usual", "pts": pts(volmove.usual)}, {"key": "crash", "pts": pts(volmove.crash)}, *({"key": "iv", "iv": v} for v in IVS)]
    return {"status": "ok", "model": True, "days": days, "moves": list(MOVES), "rows": rows, "measured_to": volmove.MEASURED_TO, "navs": navs_usd(margins),
            "trades": [{**a, "cells": np.round(res[:, :, i], 0).tolist()} for i, a in enumerate(b.about())], "skipped": b.skipped, "beta_guessed": sorted(set(b.guessed))}


def past(trades: list[dict], now: datetime, spx: dict[str, float], vix: dict[str, float], rut: dict[str, float] | None = None, betas: dict | None = None,
         account: str | None = None, span: str = "day", margins: dict | None = None, held: list[dict] | None = None, out: list[dict] | None = None) -> dict:
    """Every past day (or five-session week) replayed on today's book: the spread of results, the worst ones and what made them."""
    b = Book(trades, now, betas, account, held)
    b.skipped += [x for x in out or [] if not account or x["account"] == account]
    if not b.trades:
        return {"status": "missing", "why": "no open trade has a price" if trades else "no open trades", "skipped": b.skipped}
    back, days = SPANS[span]
    ds = sorted(d for d in set(spx) & set(vix) if spx[d] and vix[d] and spx[d] > 0 and vix[d] > 0)
    if len(ds) < 250 + back:
        return {"status": "missing", "why": "fewer than 250 days of SPX and VIX closes stored: refresh the market data", "skipped": b.skipped}
    s, v = np.array([spx[d] for d in ds], float), np.array([vix[d] for d in ds], float)
    r = np.array([(rut or {}).get(d) or np.nan for d in ds], float)
    move, v0, dv = s[back:] / s[:-back] - 1, v[:-back] / 100, (v[back:] - v[:-back]) / 100
    own = {"RUT": r[back:] / r[:-back] - 1}
    res = b.change(move, v0, volmove.past(b.index_moves(move, own), dv[:, None]), days, own)
    hard = b.harsher(b.change(move, v0, dv, days, own), res).sum(axis=1)     # every index strike takes the VIX's whole change
    tot, ds = res.sum(axis=1), ds[back:]
    order = np.argsort(tot)

    def row(i: int) -> dict:
        by = sorted(((float(x), j) for j, x in enumerate(res[i])), key=lambda p: p[0] if tot[i] < 0 else -p[0])
        return {"date": ds[i], "label": NAMED.get(ds[i]), "move": float(100 * move[i]), "vix": [float(v[i]), float(v[i + back])], "pnl": float(tot[i]),
                "by": [{"id": b.trades[j]["id"], "name": b.trades[j].get("name"), "pnl": x} for x, j in by[:5] if abs(x) >= 1]}

    picks: list[int] = []
    for i in order:                       # weeks overlap: one bad week is listed once, by its worst end
        if span == "day" or all(abs(int(i) - j) >= back for j in picks):
            picks.append(int(i))
        if len(picks) >= WORST_N:
            break
    at = {d: i for i, d in enumerate(ds)}
    # the cloud: every wild day, and an even sample of the quiet ones
    wild = np.abs(move) >= (0.025 if span == "day" else 0.05)
    quiet = np.flatnonzero(~wild)
    keep = np.sort(np.concatenate([np.flatnonzero(wild), quiet[:: max(1, len(quiet) // CLOUD_N)]]))
    lo, hi = float(np.quantile(tot, 0.001)), float(np.quantile(tot, 0.999))
    edges = np.linspace(lo, hi, 61) if hi > lo else np.linspace(lo - 1, hi + 1, 61)
    count, _ = np.histogram(np.clip(tot, edges[0], edges[-1]), edges)
    q = lambda p: float(np.quantile(tot, p))  # noqa: E731
    tail = tot[tot <= q(0.01)]
    hq = float(np.quantile(hard, 0.01))
    navs = navs_usd(margins)
    mine = {t["account"] for t in b.trades}
    return {"status": "ok", "model": True, "span": span, "n": len(tot), "from": ds[0], "to": ds[-1], "account": account, "n_trades": len(b.trades), "soft": [{k: a[k] for k in ("id", "name", "account", "soft")} for a in b.about() if a["soft"]],
            "worst": [row(i) for i in picks], "named": sorted((row(at[d]) for d in NAMED if d in at), key=lambda x: x["date"]),
            "best": row(int(order[-1])), "in20": q(0.05), "in100": q(0.01), "tail": float(tail.mean()), "lost": float((tot < 0).mean()), "median": q(0.5),
            "crash": {"in20": float(np.quantile(hard, 0.05)), "in100": hq, "tail": float(hard[hard <= hq].mean()), "worst": float(hard.min()), "worst_day": ds[int(hard.argmin())]},
            "hist": {"edges": [round(float(x), 2) for x in edges], "count": [int(x) for x in count]},
            "cloud": [[round(float(100 * move[i]), 2), round(float(tot[i])), ds[i]] for i in keep],
            "nav": sum(navs[a] for a in mine) if mine and mine <= set(navs) else None, "skipped": b.skipped, "beta_guessed": sorted(set(b.guessed))}

