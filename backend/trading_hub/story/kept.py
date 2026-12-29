"""I10 how well he closes (27 Dec 2026, an idea from Optiverse, Bhavik: "Yes"): of the most each closed trade could have made, how much he
kept; and for trades with one expiry, what holding on to the end would have made instead.

- The most a trade could have made: at each step, the money in so far plus the best its legs could still pay at their first expiry. The best
  of the steps counts. With one expiry that is arithmetic. With two (calendars, diagonals) the later legs are worth what the model says at the
  volatility they were bought at, so it is marked approx. A trade that could win without limit has no such figure.
- Holding on: what the legs he closed at the end settled at, from the closes the hub keeps. Only when they all had one expiry and it has passed.
  An index monthly settles on its opening prices, which the hub works out from the closes on both sides: approx.
Results are ONE's own, after commissions. Look-only.
"""
from __future__ import annotations

import logging
from datetime import datetime

import numpy as np

from trading_hub.core import clock

from .events import MULT, Contract, steps
from .split import _worths, adjusted, spot_at

log = logging.getLogger(__name__)
WIDE = 0.45          # how far either side of the strikes the best price of a time spread is looked for
SMALL = 5.0          # a best result under this (US$) says nothing as a share


def _paid(q: dict[Contract, float], s: np.ndarray, until: datetime, vol_of) -> np.ndarray | None:
    """US$ the legs are worth at `until` for each price: settled when they end then, by the model when they live on."""
    out = np.zeros(len(s))
    for c, n in q.items():
        left, vol = max((c.ends - until).total_seconds(), 0.0) / (365 * 86400), 0.2
        if left > 0 and (vol := vol_of(c)) is None:
            return None
        out += n * MULT * _worths(c, s, np.full(len(s), left), np.full(len(s), vol))
    return out


def best(q: dict[Contract, float], vol_of) -> tuple[float | None, bool, str | None]:
    """(the most the legs can be worth at their first expiry, whether that is approximate, why there is none)."""
    first, ks = min(c.ends for c in q), sorted({c.strike for c in q})
    later = any(c.ends > first for c in q)
    if sum(n for c, n in q.items() if c.right == "C") > 1e-9:
        return None, later, "it can win without limit"
    s = np.unique(np.concatenate([np.array([1e-6, *ks, ks[-1] * 3]), np.linspace(ks[0] * (1 - WIDE), ks[-1] * (1 + WIDE), 1201) if later else np.array(ks)]))
    v = _paid(q, s, first, vol_of)
    return (None, later, "no volatility for its later legs") if v is None else (float(v.max()), later, None)


def measure(t, now: datetime) -> dict:
    """One closed trade (service.Trade): {max, approx, kept, life, held, used, end, stay, stay_approx, why, stay_why}."""
    out = {"max": None, "approx": False, "kept": None, "life": None, "days": None, "used": None, "stay": None, "stay_approx": False, "expired": False, "why": None, "stay_why": None}
    done = [s for s in steps(t.fills, now)]
    if not done:
        return {**out, "why": "ONE's report has no fills for it", "stay_why": "ONE's report has no fills for it"}
    if (odd := adjusted(t.fills)):
        return {**out, "why": f"{odd} is an adjusted option", "stay_why": f"{odd} is an adjusted option"}
    pnl, start = t.one_pnl if t.one_pnl is not None else t.why().get("pnl"), done[0]["at"]
    cash, tops, last, before = 0.0, [], None, 0.0       # last: the legs on before the step that ended the trade, `before`: the money in by then
    for i, s in enumerate(done):
        if s["kind"] == "expire" and s["after"]:        # what the ended legs settled at isn't in the money any more: later steps can't be added up
            last, before = None, 0.0
            out["stay_why"] = "part of it expired on the way"
            break
        if not s["after"]:
            out["expired"] = s["kind"] == "expire"
            break
        cash += s["cash"] - s["comm"]
        top, approx, why = best(s["after"], lambda c, at=s["at"]: t.vols.at(c, at))
        if top is None:
            out["why"] = why
        tops.append((None if top is None else cash + top, approx))
        last, before = s["after"], cash
    end, ends = done[-1]["at"], min((c.ends for c in (last or done[0]["after"] or done[0]["off"])), default=None)
    out["days"] = max((clock.us_date(end) - clock.us_date(start)).days, 0)
    if ends:
        out["life"] = max((clock.us_date(ends) - clock.us_date(start)).days, 0)
        out["used"] = 1.0 if out["expired"] else min(max((end - start).total_seconds(), 0.0) / max((ends - start).total_seconds(), 1.0), 1.0)
    if out["stay_why"] == "part of it expired on the way":      # what came after that isn't in `tops`: a share of them would be a made-up number
        return {**out, "used": None, "why": out["stay_why"]}
    if tops and all(x is not None for x, _a in tops):
        top, approx = max(tops, key=lambda x: x[0])
        if top > SMALL:
            out.update(max=top, approx=approx, kept=None if pnl is None else pnl / top, why=None)
        else:
            out["why"] = "there was no profit to be made any more"
    if last and not out["expired"]:
        _stay(out, t, last, before, now)
    return out


def _stay(out: dict, t, last: dict[Contract, float], before: float, now: datetime) -> None:
    """What the trade would have made with the last legs held to their end."""
    ends = {c.ends for c in last}
    if len(ends) > 1:
        out["stay_why"] = "it had two expiries: no fair price for the later one"
        return
    end, c = ends.pop(), next(iter(last))
    if end > now:
        out["stay_why"] = "its expiry hasn't come yet"
        return
    d = clock.us_date(end).isoformat()
    s = spot_at(t.closes, end, now) if t.closes.get(d) else None
    if not s:
        out["stay_why"] = "no price kept for its expiry day"
        return
    out.update(stay=before + float(_paid(last, np.array([s]), end, lambda _c: None)[0]), stay_approx=c.am)


def rows(trades: list, now: datetime) -> list[dict]:
    """Every closed trade, the newest first. One odd trade never hides the others."""
    out = []
    for t in trades:
        if t.is_open or not t.fills:
            continue
        try:
            m = measure(t, now)
            out.append({**t.head(), "pnl": t.one_pnl if t.one_pnl is not None else t.why().get("pnl"), **m})
        except Exception:  # noqa: BLE001
            log.warning("story: how %s was closed left out", t.key, exc_info=True)
            out.append({**t.head(), "pnl": t.one_pnl, "max": None, "kept": None, "stay": None, "used": None, "days": None, "why": "it can't be worked out", "stay_why": "it can't be worked out"})
    return sorted(out, key=lambda r: r["to"] or "", reverse=True)
