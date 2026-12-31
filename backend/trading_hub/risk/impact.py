"""C25 the whole book before and after a new trade (28 Dec 2026, Bhavik's card "All five"), for Send to Stage.

Two things a ticket on its own doesn't show: how much more S&P he is long or short with it, and how much of his spare margin it takes.
- S&P exposure is the Exposure page's own sum (`exposure._lines`): the same book, betas and volatility, so the "before" is the figure there.
- Margin is an estimate for one lot, order by order: the most a capped trade can lose, the strike in cash for a short put in the SMSF, and the
  exchange's minimum for a bare short put elsewhere. Shares he holds stand behind short calls, for as many lots as there are shares. TWS works out the real one on its preview, and a portfolio margin account asks for less.
The answer is per lot; the page multiplies by the lots he types. What isn't known is said, never counted as nothing.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

import numpy as np

from trading_hub.core import smsf

from . import budget, exposure, stress
from .limits import navs_usd, uncapped, worst
from .model import AM_ROOTS, MULT, ok, prep

EST = "estimate: TWS's preview has the real one"


def _order(legs: list[dict], credit: float, acct: str, underlying: str, spot: float | None, free: float) -> tuple[float | None, str, float]:
    """(US$ of margin, how or why not, shares it uses) of one order that fills on its own. `credit`: US$ it takes in, below zero when it costs."""
    pos: dict = defaultdict(float)
    for x in legs:
        pos[(str(x["expiry"]), float(x["strike"]), x["right"])] += float(x["qty"])
    shares = MULT * budget.short_calls(legs) if uncapped(pos) else 0.0
    if shares > free + 1e-6:
        return None, "nothing caps what it can lose, so only TWS's preview can say", 0.0
    rest = [x for x in legs if x["right"] == "P"] if shares else legs       # his shares stand behind the calls, never behind a put
    if rest and all(x["right"] == "P" and x["qty"] < 0 for x in rest):
        if smsf.is_smsf(acct):
            return sum(-x["qty"] * MULT * float(x["strike"]) for x in rest) - credit, "the strike in cash, less the credit", shares
        if not ok(spot):
            return None, "no price for the ticker", 0.0
        # The premium isn't added: IBKR asks for it on top, and the cash it brought in pays for it (its equity with loan value leaves US options out).
        rate = 0.15 if underlying in AM_ROOTS | {"XSP"} else 0.20
        return sum(-x["qty"] * MULT * max(rate * spot - max(spot - x["strike"], 0.0), 0.10 * x["strike"]) for x in rest), "the exchange's minimum for a bare short put", shares
    if shares:
        usd = budget.covered_loss(legs, credit)
        return usd, "the most it can lose, with your shares behind the calls" if usd else "your shares cover it", shares
    return -min(worst(pos, credit), 0.0), "the most it can lose", 0.0


def margin_of(ticket: dict | None, acct: str, underlying: str, spot: float | None, free: float, order: str) -> dict:
    """{usd, how, why, lots} for one lot of an opening ticket (badday.of_ticket), its orders added up. `free`: shares not yet covering a call.
    `lots`: how many lots those shares cover, None when no call leans on them; beyond it the margin isn't known."""
    no = lambda why: {"usd": None, "how": None, "why": why, "lots": None}  # noqa: E731
    if order != "open":
        return no(f"a {order} changes legs you hold: TWS's preview shows what it frees")
    if ticket is None:
        return no("a leg has no price")
    total, hows, used = 0.0, [], 0.0
    for o in ticket.get("orders") or [ticket]:
        usd, how, shares = _order(o["legs"], -sum(float(x["qty"]) * MULT * x["open_price"] for x in o["legs"]), acct, underlying, spot, free - used)
        if usd is None:
            return no(how)
        total, used = total + usd, used + shares
        hows += [how] if how not in hows else []
    return {"usd": round(total), "how": "; ".join(hows), "why": None, "lots": int((free + 1e-6) // used) if used else None}


def of_waiting(orders: list[tuple[list[dict], float]], acct: str, underlying: str, spot: float | None, free: float) -> tuple[float | None, float]:
    """(US$ of margin, shares it uses) of a ticket on Stage or in TWS, by the same estimate; None when it can't be told. `orders`: [(legs with `left`, cost)]."""
    total, used, known = 0.0, 0.0, True
    for legs, cost in orders:
        usd, _how, shares = _order([{**x, "strike": float(x["strike"]), "qty": x["left"] if x["qty"] > 0 else -x["left"]} for x in legs], -cost, acct, underlying, spot, free - used)
        total, used, known = total + (usd or 0.0), used + shares, known and usd is not None
    return total if known else None, used


def _tied(legs: list[dict], acct: str, underlying: str, spot: float, shares: float) -> tuple[float | None, str]:
    """(US$, how) held back for these legs at their prices now, the same contract netted. `mid`: US$ a share."""
    net: dict = {}
    for x in legs:
        k = (x["exp_at"], x["strike"], x["right"])
        net[k] = {**x, "qty": net[k]["qty"] + x["qty"]} if k in net else dict(x)
    left = [x for x in net.values() if abs(x["qty"]) > 1e-9]
    if not left:
        return 0.0, "nothing is left"
    usd, how, _used = _order(left, -sum(x["qty"] * MULT * x["mid"] for x in left), acct, underlying, spot, shares)
    return usd, how


def trade_of(trades: list[dict], ticket: str) -> dict | None:
    """The held trade a closing or rolling ticket is about, by the names the pages give it: "Close SPX A14 6900", "Close part of …" from the Modeler,
    "Roll …" and "Target …". None when no trade has that name, or two do: which one is meant isn't known (BUG-229)."""
    name = next((ticket[len(w):] for w in ("Close part of ", "Close ", "Roll ", "Target ") if ticket.startswith(w)), ticket)
    got = [x for x in trades if str(x.get("name")) == name]
    return got[0] if len(got) == 1 else None


def change_of(raw: dict | None, ticket: dict | None, lots: float, shares: float, now: datetime) -> tuple[float | None, str | None]:
    """(US$ of margin a close or a roll adds, below zero when it frees some; why not known). The held trade `raw` with and without the ticket's legs
    (badday.of_ticket, `lots` times), by the estimate of `margin_of`, so a new trade and its close cancel out. `shares`: what he holds of the ticker."""
    if raw is None:
        return None, "its trade isn't in the hub's book, or two trades have its name"
    if ticket is None:
        return None, "a leg has no price"
    t = prep(stress.as_held(raw), now)
    if not ok(t.get("spot")) or any(not ok(x["mid"]) for x in t["legs"]):
        return None, "a leg you hold has no price"
    more = [{**x, "qty": x["qty"] * lots, "mid": x["open_price"]} for o in ticket.get("orders") or [ticket] for x in o["legs"]]
    (was, how), (then, how2) = (_tied(x, t["account"], t["underlying"], t["spot"], shares) for x in (t["legs"], [*t["legs"], *more]))
    return (None, how if was is None else how2) if was is None or then is None else (then - was, None)


def build(data: dict, now: datetime, links: dict, ticket: dict | None, acct: str, margin: dict, waiting: list[tuple[int, float | None]], unit: dict | None = None) -> dict:
    """`ticket`: one lot (badday.of_ticket) or None without a price on every leg. `unit`: one future or share of a hedge instead (hedge_ticket.held_row). Slopes in US$ per 1% of the S&P at `moves`.
    `waiting`: (number, margin it will take) of the tickets of this account that are on the way and not in "before"."""
    betas = {u: x[0] for u, x in links.items()}
    trades, held = stress.whole(data)
    shut = {t["id"] for t in trades if t["legs"] and all(lg.get("gone") for lg in t["legs"])}
    b = stress.Book(trades, now, betas, held=held)
    left = [*(s for s in b.skipped if s["id"] not in shut), *(data.get("held_out") or [])]
    navs, margins = navs_usd(data.get("margins")), data.get("margins") or {}
    n = len(exposure.STEPS)
    pnl, slope = exposure._lines(b) if b.trades else (np.zeros((n, 0)), np.zeros((n, 0)))
    mine = np.array([t["account"] == acct for t in b.trades], bool)

    def view(name: str, cols: np.ndarray, accts: list[str]) -> dict:
        spare = [margins[a]["excess"] / margins[a]["rate"] if a in margins and ok(margins[a].get("excess")) and margins[a].get("rate") else None for a in accts]
        nav = [navs.get(a) for a in accts]
        mine_ = [a for a, on in zip(about, cols) if on]
        return {"id": name, "smsf": name != "All" and smsf.is_smsf(name), "nav": sum(nav) if accts and None not in nav else None, "excess": sum(spare) if accts and None not in spare else None,
                "slope": np.round(slope[:, cols].sum(axis=1), 1).tolist(), "pnl": np.round(pnl[:, cols].sum(axis=1), 0).tolist(),
                "left": [f"{x['name']} ({x['account']}): {x['why']}" for x in left if name == "All" or x["account"] == acct],
                "soft": [f"{a['name']}: {a['soft']}" for a in mine_ if a["soft"]], "guessed": sorted({a["underlying"] for a in mine_ if a["underlying"] in b.guessed})}
    about = b.about() if b.trades else []
    accounts = sorted(set(navs) | {t["account"] for t in b.trades})
    views = [view(acct, mine, [acct])] + ([view("All", np.ones(len(b.trades), bool), accounts)] if accounts != [acct] else [])
    lot, why = None, "no price on every leg of this trade"
    if ticket or unit:
        tb = stress.Book([ticket] if ticket else [], now, betas, held=[unit] if unit else None)
        if tb.trades:
            tp, ts = exposure._lines(tb)
            lot, why = {"slope": np.round(ts.sum(axis=1), 2).tolist(), "pnl": np.round(tp.sum(axis=1), 1).tolist(), "beta": tb.beta[0], "beta_guessed": bool(tb.guessed)}, None
    return {"moves": list(exposure.STEPS), "views": views, "lot": lot, "why": why, "margin": margin, "margin_note": EST, "waiting": [i for i, _ in waiting],
            "waiting_usd": sum(x or 0.0 for _, x in waiting), "orders": len((ticket or {}).get("orders") or [ticket])}
