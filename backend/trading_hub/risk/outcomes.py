"""C22 likely results (27 Dec 2026, an idea from Optiverse, Bhavik: "Yes"): the spread of results of the whole book over a day, a week or a
month, how bad the bad end is, and which trades cause it. `hedgefind.py` (C23) tries hedges on the very same cases.

The cases are every past day, five-session week or 21-session month since the VIX began, each scaled by today's VIX over the VIX of that day.
Tested on the S&P alone, walking forward from 1995 to 2026 (docs/research/LIKELY_RESULTS.md): a "1 in 20" from the past as it was is passed
on 1% of calm days and 13% of wild ones. Sized, it is 5% and 8% (weeks 6% and 6%, months 6% and 7%). So the sizing is tested; what the book
does in each case is a model.
- Real losses past the line were up to 9% bigger than the average this gives, in weeks and months. Read it as "about".
- The volatility an option feels in a case is `volmove.past`: measured from one day to the next, and stretched here to
  weeks and months. The bad end with the whole VIX change stands beside it: harsher for sold options, kinder for calendars.
- Nothing is traded on the way: a month out, options that ended are worth what they'd settle at with the price at the end of that month.
Trades with no price are left out and named, never counted as zero.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

from . import stress, volmove
from .limits import navs_usd
from .model import ok

SPANS = {"day": (1, 1), "week": (5, 7), "month": (21, 30)}      # sessions looked back over, calendar days that pass
BAD = 0.05                                                      # the bad end: the worst twentieth of the cases
FLOOR = -0.6                                                    # a scaled move can't take the index further down than this
BINS, STEPS = 44, 22
MIN_DAYS = 1000


@dataclass
class Cases:
    span: str
    days: int                 # calendar days that pass
    dates: list[str]
    move: np.ndarray          # SPX, a fraction
    dvix: np.ndarray          # the VIX, a fraction (0.05 = 5 points)
    rut: np.ndarray           # RUT's own move, NaN where unknown
    vix: float                # today's, a fraction

    def run(self, b: stress.Book, pick: np.ndarray | slice = slice(None), full: bool = False) -> np.ndarray:
        """US$ per case (rows) and holding (columns)."""
        m, dv = self.move[pick], self.dvix[pick]
        return b.change(m, np.full(len(m), self.vix), dv if full else volmove.past(m, dv), self.days, {"RUT": self.rut[pick]})


def cases(spx: dict[str, float], vix: dict[str, float], rut: dict[str, float] | None, vix_now: float | None, span: str) -> tuple[Cases | None, str | None]:
    """(the cases, None) or (None, why there are none)."""
    back, days = SPANS[span]
    if not ok(vix_now) or vix_now <= 0:
        return None, "no recent VIX close: refresh the market data"
    ds = sorted(d for d in set(spx) & set(vix) if ok(spx[d]) and ok(vix[d]) and spx[d] > 0 and vix[d] > 0)
    if len(ds) < MIN_DAYS + back:
        return None, f"fewer than {MIN_DAYS} days of SPX and VIX closes stored: refresh the market data"
    s, v = (np.array([x[d] for d in ds], float) for x in (spx, vix))
    r = np.array([(rut or {}).get(d) or np.nan for d in ds], float)
    k = vix_now / v[:-back]
    return Cases(span, days, ds[back:], np.maximum((s[back:] / s[:-back] - 1) * k, FLOOR), (v[back:] - v[:-back]) / 100 * k,
                 np.maximum((r[back:] / r[:-back] - 1) * k, FLOOR), vix_now / 100), None


def bad_end(tot: np.ndarray) -> np.ndarray:
    """The rows of the worst twentieth, at least one."""
    n = max(1, round(BAD * len(tot)))
    return np.argpartition(tot, n - 1)[:n]


def average_bad(tot: np.ndarray) -> float:
    n = max(1, round(BAD * len(tot)))
    return float(np.partition(tot, n - 1)[:n].mean())


def groups(move: np.ndarray) -> list[np.ndarray]:
    """The cases in equal lots from the biggest fall to the biggest rise: a line drawn through them has the same number of cases at every point."""
    return np.array_split(np.argsort(move, kind="stable"), STEPS)


def book_of(data: dict, now: datetime, betas: dict[str, float] | None = None) -> tuple[stress.Book, list[dict]]:
    """(the book, what is left out of it)."""
    trades, held = stress.whole(data)
    b = stress.Book(trades, now, betas, held=held)
    return b, [*b.skipped, *(data.get("held_out") or [])]


def ends_inside(t: dict, now: datetime, days: int) -> bool:
    """An option of this trade expires before the end of the span: it is valued at the price at the end, not at the one on its own last day."""
    until = now.timestamp() + 86400 * days
    return any(lg.get("exp_at") is not None and lg["exp_at"].timestamp() < until for lg in t.get("legs") or [])


def _view(b: stress.Book, c: Cases, res: np.ndarray, full: np.ndarray, cols: np.ndarray) -> dict:
    tot = res[:, cols].sum(axis=1)
    bad = bad_end(tot)
    price = b.change(c.move[bad], own={"RUT": c.rut[bad]})[:, cols].sum(axis=1).mean()
    time = b.change(np.zeros(1), days=c.days)[0, cols].sum()
    lo, hi = np.quantile(tot, 0.005), np.quantile(tot, 0.998)
    edges = np.linspace(lo, hi, BINS + 1) if hi - lo > 1 else np.linspace(lo - 1, hi + 1, BINS + 1)
    count, _ = np.histogram(np.clip(tot, edges[0], edges[-1]), edges)
    q = {n: float(np.quantile(tot, p)) for n, p in (("in20", BAD), ("low", .25), ("mid", .5), ("high", .75), ("top", 1 - BAD))}
    average = float(tot[bad].mean())
    return {**q, "bad": average, "full": average_bad(full[:, cols].sum(axis=1)), "won": float((tot > 0).mean()), "hist": {"edges": [round(float(x), 1) for x in edges], "count": count.tolist()},
            "by": {b.trades[j]["id"]: [round(float(res[bad, j].mean())), round(float(res[:, j].mean()))] for j in cols},
            "parts": {"price": float(price), "time": float(time), "vol": average - float(price) - float(time)},
            "market": {"move": float(100 * c.move[bad].mean()), "vix": float(100 * (c.vix + c.dvix[bad].mean())), "down": float((c.move[bad] < 0).mean())}}


def build(data: dict, now: datetime, spx: dict[str, float], vix: dict[str, float], rut: dict[str, float] | None = None, betas: dict[str, float] | None = None,
          span: str = "week") -> dict:
    """The page's answer: one view per account and one for all together, every holding with its share."""
    b, left = book_of(data, now, betas)
    if not b.trades:
        return {"status": "missing", "why": f"none of the {len(left)} holdings has a price" if left else "nothing held", "skipped": left}
    c, why = cases(spx, vix, rut, data.get("vix"), span)
    if c is None:
        return {"status": "missing", "why": why, "skipped": left}
    res, full = c.run(b), c.run(b, full=True)
    where = np.array([t["account"] for t in b.trades])
    views = {"All": _view(b, c, res, full, np.arange(len(where))), **{a: _view(b, c, res, full, np.flatnonzero(where == a)) for a in sorted(set(where.tolist()))}}
    return {"status": "ok", "model": True, "span": span, "n": len(c.move), "from": c.dates[0], "to": c.dates[-1], "vix": 100 * c.vix, "views": views,
            "items": [{**{k: a[k] for k in ("id", "name", "account", "underlying", "strategy", "soft")}, "ends": ends_inside(t, now, c.days)} for a, t in zip(b.about(), b.trades, strict=True)], "navs": navs_usd(data.get("margins")),
            "skipped": left, "beta_guessed": sorted(set(b.guessed))}
