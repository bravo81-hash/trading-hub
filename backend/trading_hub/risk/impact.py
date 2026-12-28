"""C25 the whole book before and after a new trade (28 Dec 2026, Bhavik's card "All five"), for Send to Stage.

Two things a ticket on its own doesn't show: how much more S&P he is long or short with it, and how much of his spare margin it takes.
- S&P exposure is the Exposure page's own sum (`exposure._lines`): the same book, betas and volatility, so the "before" is the figure there.
- Margin is an estimate for one lot: the most a capped trade can lose, the strike in cash for a short put in the SMSF, and the
  exchange's minimum for a bare short put elsewhere. TWS works out the real one on its preview, and a portfolio margin account asks for less.
The answer is per lot; the page multiplies by the lots he types. What isn't known is said, never counted as nothing.
"""
from __future__ import annotations

import math
from datetime import datetime

import numpy as np

from trading_hub.core import smsf

from . import exposure, stress
from .limits import navs_usd
from .model import AM_ROOTS, MULT, ok

EST = "estimate: TWS's preview has the real one"


def margin_of(legs: list[dict], worst: float | None, acct: str, underlying: str, spot: float | None, covered: bool, order: str) -> dict:
    """{usd, how, why} for one lot of an opening ticket. `worst`: the most it can lose by its own legs, inf when nothing caps it."""
    if order != "open":
        return {"usd": None, "how": None, "why": f"a {order} changes legs you hold: TWS's preview shows what it frees"}
    if worst is None:
        return {"usd": None, "how": None, "why": "a leg has no price"}
    one = legs[0] if len(legs) == 1 else None
    if one and one["right"] == "P" and one["qty"] < 0:
        n, k, got = -one["qty"], float(one["strike"]), one["open_price"]
        if smsf.is_smsf(acct):
            return {"usd": round(n * MULT * (k - got)), "how": "the strike in cash, less the credit", "why": None}
        if not ok(spot):
            return {"usd": None, "how": None, "why": "no price for the ticker"}
        rate = 0.15 if underlying in AM_ROOTS | {"XSP"} else 0.20
        return {"usd": round(n * MULT * max(rate * spot - max(spot - k, 0.0), 0.10 * k)), "how": "the exchange's minimum for a bare short put", "why": None}
    if worst == math.inf:
        return {"usd": 0, "how": "your shares cover it", "why": None} if covered else {"usd": None, "how": None, "why": "nothing caps what it can lose, so only TWS's preview can say"}
    return {"usd": round(worst), "how": "the most it can lose", "why": None}


def build(data: dict, now: datetime, links: dict, ticket: dict | None, acct: str, margin: dict, waiting: list[int]) -> dict:
    """`ticket`: one lot (badday.of_ticket) or None without a price on every leg. Slopes in US$ per 1% of the S&P at `moves`."""
    betas = {u: x[0] for u, x in links.items()}
    trades, held = stress.whole(data)
    shut = {t["id"] for t in trades if t["legs"] and all(lg.get("gone") for lg in t["legs"])}
    b = stress.Book(trades, now, betas, held=held)
    left = [*(s for s in b.skipped if s["id"] not in shut), *(x for x in data.get("held_out") or [] if x.get("size"))]
    navs, margins = navs_usd(data.get("margins")), data.get("margins") or {}
    n = len(exposure.STEPS)
    pnl, slope = exposure._lines(b) if b.trades else (np.zeros((n, 0)), np.zeros((n, 0)))
    mine = np.array([t["account"] == acct for t in b.trades], bool)

    def view(name: str, cols: np.ndarray, accts: list[str]) -> dict:
        spare = [margins[a]["excess"] / margins[a]["rate"] if a in margins and ok(margins[a].get("excess")) and margins[a].get("rate") else None for a in accts]
        nav = [navs.get(a) for a in accts]
        return {"id": name, "nav": sum(nav) if accts and None not in nav else None, "excess": sum(spare) if accts and None not in spare else None,
                "slope": np.round(slope[:, cols].sum(axis=1), 1).tolist(), "pnl": np.round(pnl[:, cols].sum(axis=1), 0).tolist(),
                "left": [f"{x['name']} ({x['account']}): {x['why']}" for x in left if name == "All" or x["account"] == acct]}
    accounts = sorted(set(navs) | {t["account"] for t in b.trades})
    views = [view(acct, mine, [acct])] + ([view("All", np.ones(len(b.trades), bool), accounts)] if accounts != [acct] else [])
    lot, why = None, "no price on every leg of this trade"
    if ticket:
        tb = stress.Book([ticket], now, betas)
        if tb.trades:
            tp, ts = exposure._lines(tb)
            lot, why = {"slope": np.round(ts.sum(axis=1), 2).tolist(), "pnl": np.round(tp.sum(axis=1), 1).tolist(), "beta": tb.beta[0], "beta_guessed": bool(tb.guessed)}, None
    return {"moves": list(exposure.STEPS), "views": views, "lot": lot, "why": why, "margin": margin, "margin_note": EST, "waiting": waiting}
