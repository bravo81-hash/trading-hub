"""C19 how long or short the book is, and what would balance it (25 Dec 2026, Bhavik: "I'd like to know my exposure for short or long side
so if and when there triggers, I can use es or mes futures or spy stocks to hedge").

One set of numbers with the stress test: the same `stress.Book`, the same betas, the same measured volatility for a move (volmove.usual), so a loss here
is the loss there. Exposure is in US$ per 1% of the S&P. It is given at every move, not only now: a book of short puts gets longer as
the market falls, so a hedge that balances it today is too small 5% lower.

Read-only. The page works out a hedge and can hand it to Send to Stage (hedge_ticket.py); nothing here stages or sends one.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

from trading_hub.core import calendar as nyse
from trading_hub.core import clock, smsf

from . import stress, volmove
from .limits import navs_usd
from .model import RUT_BETA, YEAR_S, index_vol, normalise, ok

STEPS = tuple(range(-20, 11))                 # SPX, %
STEP = 0.005                                  # exposure is measured half a percent either side
MARGIN = {"MES": 3407.0, "asof": "Oct-Dec 2026"}   # IBKR overnight, one micro (brokerchooser.com, updated 15 Dec 2026). An ES is ten of them. TWS's preview has today's
SHARE_MARGIN = 0.30                           # Reg T: what a margin account must keep behind shares sold short
PUT_DAYS, PUT_UNDER = (25, 75, 45), 0.95      # a put about 45 days out, 5% under the index
IV_NEAR, IV_OLD = 15, 5                       # days between the put and the SPX expiry its volatility comes from; sessions that reading may be old
TREND_N, BAND = 200, 0.01
LATER = 30                                    # the second line of the risk graph: this many days on
LEVEL = 1.5                                   # judgement, not tested
LEVEL_KEY = "hedge_level"


def _lines(b: stress.Book) -> tuple[np.ndarray, np.ndarray]:
    """(P&L, US$ per 1% of the S&P) at every step, one column per holding."""
    m = np.array(STEPS) / 100
    dv = volmove.usual(b.index_moves(m))
    return b.change(m, dv=dv), (b.change(m + STEP, dv=dv) - b.change(m - STEP, dv=dv)) / (2 * STEP) / 100


def at_days(b: stress.Book, days: float) -> np.ndarray:
    """The book's risk graph: P&L at every step once `days` have passed, one column per holding. Volatility goes with the move as in `_lines`, so day 0 is that P&L."""
    m = np.array(STEPS) / 100
    return b.change(m, dv=volmove.usual(b.index_moves(m)), days=days)


def build(data: dict, now: datetime, links: dict[str, tuple[float, float]] | None = None, iv_day: str | None = None) -> dict:
    links = links or {}
    trades, held = stress.whole(data)
    b = stress.Book(trades, now, {u: x[0] for u, x in links.items()}, held=held)
    shut = {t["id"] for t in trades if t["legs"] and all(lg.get("gone") for lg in t["legs"])}      # IBKR holds none of it: nothing is missing
    left = [*({**s, "size": s["id"] not in shut} for s in b.skipped), *(data.get("held_out") or [])]      # size: a real part of the book is missing, so a hedge size would be wrong
    margins, navs = data.get("margins") or {}, navs_usd(data.get("margins"))
    accounts = sorted({t["account"] for t in b.trades} | set(navs))
    if not b.trades:
        return {"status": "missing", "why": f"none of the {len(left)} holdings has a price" if left else "nothing held", "skipped": left}
    (pnl, slope), late = _lines(b), at_days(b, LATER)
    corr = lambda u: 1.0 if u in ("SPX", "SPY", "XSP") else links[u][1] if u in links else None  # noqa: E731
    spx = data.get("spx") if ok(data.get("spx")) else None
    put, why = _put(data, spx, now, iv_day)
    usd = lambda a, k: margins[a][k] / margins[a]["rate"] if a in margins and ok(margins[a].get(k)) and margins[a].get("rate") else None  # noqa: E731
    return {"status": "ok", "model": True, "moves": list(STEPS), "later_days": LATER, "spx": spx, "rut_beta": RUT_BETA,
            "items": [{"id": a["id"], "name": a["name"], "account": a["account"], "underlying": a["underlying"], "beta": a["beta"], "soft": a["soft"], "corr": corr(a["underlying"]),
                       "pnl": np.round(pnl[:, i], 0).tolist(), "later": np.round(late[:, i], 0).tolist(), "slope": np.round(slope[:, i], 1).tolist()} for i, a in enumerate(b.about())],
            "accounts": [{"id": a, "smsf": smsf.is_smsf(a), "nav": navs.get(a), "excess": usd(a, "excess")} for a in accounts],
            "spy": next((h["px"] for h in held if h["underlying"] == "SPY"), None) or next((t["spot"] for t in trades if t["underlying"] == "SPY" and ok(t.get("spot"))), None),
            "put": put, "put_why": why, "margin": MARGIN, "share_margin": SHARE_MARGIN, "skipped": left, "beta_guessed": sorted(set(b.guessed))}


def iv_stale(iv_day: str | None, today: date) -> str | None:
    """Why the recorded SPX volatility can't price anything now: too old, or of an unknown day. None when it can."""
    if not iv_day:
        return "no recorded SPX option prices"
    if date.fromisoformat(iv_day) > today:
        return f"the recorded SPX option prices are dated {iv_day}, which is still to come: check this PC's clock"
    return f"the recorded SPX option prices are from {iv_day}: refresh them first" if nyse.trading_days_between(date.fromisoformat(iv_day), today) > IV_OLD else None


def _put(data: dict, spx: float | None, now: datetime, iv_day: str | None = None) -> tuple[dict | None, str | None]:
    """One SPY put as a hedge: a model price at the volatility the recorded SPX options have there, never a quote. No recorded volatility,
    no price. Its expiry is the standard monthly, which SPY always lists; an SPX weekday expiry need not exist for SPY."""
    smile, today = (data.get("smiles") or {}).get("SPX") or {}, clock.us_date(now)
    lo, hi, mid = PUT_DAYS
    if not spx:
        return None, "no SPX price"
    if why := iv_stale(iv_day, today):
        return None, why
    months = {nyse.monthly_settlement(d.year, d.month) for d in (today + timedelta(days=n) for n in range(lo, hi + 1))}
    exp = min((d for d in months if lo <= (d - today).days <= hi), key=lambda d: abs((d - today).days - mid))
    fit = sorted((abs((date(int(e[:4]), int(e[4:6]), int(e[6:8])) - exp).days), e) for e in smile)
    if not fit or fit[0][0] > IV_NEAR:
        return None, "no recorded SPX option prices about 45 days out to price it from"
    e = fit[0][1]
    ks, ivs = (np.array(x, float) for x in smile[e])
    strike = 5.0 * round(PUT_UNDER * spx / 50)                 # SPY lists every $5
    if not ks.min() <= 10 * strike <= ks.max():
        return None, "the recorded SPX options don't reach 5% under the index"
    iv = float(np.interp(10 * strike, ks, ivs))
    t = normalise({"id": "put", "name": "put", "account": "x", "underlying": "SPY", "spot": spx / 10,
                   "legs": [{"qty": 1, "strike": strike, "right": "P", "expiry": exp.isoformat(), "root": "SPY", "open_price": 0.0}]})
    lg = t["legs"][0]
    lg["mark"] = {"mid": None, "iv": index_vol(iv, spx / 10, strike, "P", (lg["exp_at"] - now).total_seconds() / YEAR_S, (data.get("carry") or {}).get(e))}
    b = stress.Book([t], now)
    pnl, slope = _lines(b)
    return {"strike": strike, "expiry": exp.isoformat(), "iv": iv, "iv_day": iv_day, "iv_expiry": f"{e[:4]}-{e[4:6]}-{e[6:8]}", "cost": float(b.base.sum()), "pnl": np.round(pnl[:, 0], 1).tolist(), "later": np.round(at_days(b, LATER)[:, 0], 1).tolist(), "slope": np.round(slope[:, 0], 2).tolist()}, None


# ------------------------------------------------------------------ when
def latch(closes: np.ndarray, line: np.ndarray) -> tuple[bool, int]:
    """On once a close is 1% under the line, off again once one is 1% over it: (on now, the close it last changed at)."""
    on, at = False, 0
    for i, (c, x) in enumerate(zip(closes, line, strict=True)):
        new = True if c < (1 - BAND) * x else False if c > (1 + BAND) * x else on
        if new != on:
            on, at = new, i
    return on, at


def lights(st: Any, now: datetime | None = None) -> dict:
    """The market lights for any page: {"trend": {on, since, px, line, back, ...} or {why}, "curve": ...}. The one answer to "is the S&P under its 200-day"."""
    from trading_hub import snapshot
    from trading_hub.review import service as RS  # noqa: N812
    from trading_hub.review import store as review_store

    from . import inputs
    now = now or clock.now_et()
    spx = {str(d)[:10]: float(v) for d, v in RS.series_from(review_store.from_state(st))("SPX").items() if v == v}
    try:
        v = snapshot.get(st).vol or {}
    except Exception:  # noqa: BLE001  the light says it can't be read
        v = {}
    term = {"term": v["term"], "asof": v.get("asof"), "src": v.get("src")} if ok(v.get("term")) else None
    return triggers(spx, (inputs.current(st) or {}).get("spx"), term, now)


def triggers(spx: dict[str, float], live: float | None, term: dict | None, now: datetime) -> dict:
    """The two market lights. Which ones and why: docs/research/HEDGE_TRIGGERS.md (tested on SPX since 1990)."""
    days = sorted(spx)
    trend: dict = {"why": "fewer than 200 daily SPX closes stored: refresh the market data"}
    oldest = nyse.previous_trading_day(nyse.last_completed_session(now)).isoformat()
    if len(days) > TREND_N and days[-1] < oldest:
        trend = {"why": f"the last stored SPX close is from {days[-1]}: refresh the market data"}
    elif len(days) > TREND_N:
        c = np.array([spx[d] for d in days], float)
        avg = np.convolve(c, np.ones(TREND_N) / TREND_N, "valid")
        c = c[TREND_N - 1:]
        px = live if ok(live) else float(c[-1])
        (on, at), line = latch(c, avg), float(avg[-1])
        trend = {"on": on, "since": days[TREND_N - 1 + at], "avg": line, "line": line * (1 - BAND), "back": line * (1 + BAND), "px": px, "asof": days[-1],
                 "hist": [[d, round(float(x), 1), round(float(y), 1)] for d, x, y in zip(days[TREND_N - 1:][-130:], c[-130:], avg[-130:], strict=True)]}
    if term and term.get("asof") and str(term["asof"])[:10] < oldest:
        return {"trend": trend, "curve": {"why": f"the last VIX and VIX3M reading is from {str(term['asof'])[:10]}: refresh the market data"}}
    return {"trend": trend, "curve": {"on": term["term"] > 1, **term} if term else {"why": "no VIX and VIX3M reading of the same day"}}


def level_of(st: Any, value: float | None = None, save: bool = False) -> dict:
    """His "too long" line, or the hub's when he set none."""
    from trading_hub.market.store import Store
    store = Store(st.con, st.lock)
    if save:
        store.set_meta(LEVEL_KEY, "" if value is None else value)
    got = store.get_meta(LEVEL_KEY)
    return {"value": float(got) if got else LEVEL, "own": bool(got)}
