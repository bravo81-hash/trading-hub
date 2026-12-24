"""C19 how long or short the book is, and what would balance it (25 Dec 2026, Bhavik: "I'd like to know my exposure for short or long side
so if and when there triggers, I can use es or mes futures or spy stocks to hedge").

One set of numbers with the stress test: the same `stress.Book`, the same betas, the same usual volatility for a move, so a loss here
is the loss there. Exposure is in US$ per 1% of the S&P. It is given at every move, not only now: a book of short puts gets longer as
the market falls, so a hedge that balances it today is too small 5% lower.

Read-only. The page works out a hedge and writes the order as text; nothing here can stage or send one.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

import numpy as np

from trading_hub.core import calendar as nyse
from trading_hub.core import clock, smsf

from . import stress
from .limits import navs_usd
from .model import RUT_BETA, normalise, ok

STEPS = tuple(range(-20, 11))                 # SPX, %
STEP = 0.005                                  # exposure is measured half a percent either side
MARGIN = {"MES": 3407.0, "asof": "Oct-Dec 2026"}   # IBKR overnight, one micro (brokerchooser.com, updated 15 Dec 2026). An ES is ten of them. TWS's preview has today's
SHARE_MARGIN = 0.30                           # Reg T: what a margin account must keep behind shares sold short
PUT_DAYS, PUT_UNDER = (25, 75, 45), 0.95      # a put about 45 days out, 5% under the index
TREND_N, BAND = 200, 0.01
LEVEL = 1.5                                   # judgement, not tested
LEVEL_KEY = "hedge_level"


def usual_dv(moves: np.ndarray) -> np.ndarray:
    """The volatility change (a fraction) that comes with each SPX move: the stress test's own steps, joined by straight lines."""
    return np.interp(moves, np.array(stress.MOVES) / 100, np.array([stress.IVS[i] for i in stress.usual_iv()]) / 100)


def _lines(b: stress.Book) -> tuple[np.ndarray, np.ndarray]:
    """(P&L, US$ per 1% of the S&P) at every step, one column per holding."""
    m = np.array(STEPS) / 100
    dv = usual_dv(m)
    return b.change(m, dv=dv), (b.change(m + STEP, dv=dv) - b.change(m - STEP, dv=dv)) / (2 * STEP) / 100


def build(data: dict, now: datetime, links: dict[str, tuple[float, float]] | None = None) -> dict:
    links = links or {}
    trades, held = stress.whole(data)
    b = stress.Book(trades, now, {u: x[0] for u, x in links.items()}, held=held)
    left = [*b.skipped, *(data.get("held_out") or [])]
    margins, navs = data.get("margins") or {}, navs_usd(data.get("margins"))
    accounts = sorted({t["account"] for t in b.trades} | set(navs))
    if not b.trades:
        return {"status": "missing", "why": f"none of the {len(left)} holdings has a price" if left else "nothing held", "skipped": left}
    pnl, slope = _lines(b)
    corr = lambda u: 1.0 if u in ("SPX", "SPY", "XSP") else links[u][1] if u in links else None  # noqa: E731
    spx = data.get("spx") if ok(data.get("spx")) else None
    put, why = _put(data, spx, now)
    usd = lambda a, k: margins[a][k] / margins[a]["rate"] if a in margins and ok(margins[a].get(k)) and margins[a].get("rate") else None  # noqa: E731
    return {"status": "ok", "model": True, "moves": list(STEPS), "spx": spx, "rut_beta": RUT_BETA,
            "items": [{"id": a["id"], "name": a["name"], "account": a["account"], "underlying": a["underlying"], "beta": a["beta"], "soft": a["soft"], "corr": corr(a["underlying"]),
                       "pnl": np.round(pnl[:, i], 0).tolist(), "slope": np.round(slope[:, i], 1).tolist()} for i, a in enumerate(b.about())],
            "accounts": [{"id": a, "smsf": smsf.is_smsf(a), "nav": navs.get(a), "excess": usd(a, "excess")} for a in accounts],
            "spy": next((h["px"] for h in held if h["underlying"] == "SPY"), None) or next((t["spot"] for t in trades if t["underlying"] == "SPY" and ok(t.get("spot"))), None),
            "put": put, "put_why": why, "margin": MARGIN, "share_margin": SHARE_MARGIN, "skipped": left, "beta_guessed": sorted(set(b.guessed))}


def _put(data: dict, spx: float | None, now: datetime) -> tuple[dict | None, str | None]:
    """One SPY put as a hedge, at the volatility the recorded SPX options have there. No recorded volatility, no price."""
    smile, today = (data.get("smiles") or {}).get("SPX") or {}, clock.us_date(now)
    lo, hi, mid = PUT_DAYS
    days = {e: (date(int(e[:4]), int(e[4:6]), int(e[6:8])) - today).days for e in smile}
    fit = sorted((abs(n - mid), e) for e, n in days.items() if lo <= n <= hi)
    if not spx or not fit:
        return None, "no recorded SPX option prices about 45 days out to price it from" if spx else "no SPX price"
    e = fit[0][1]
    ks, ivs = (np.array(x, float) for x in smile[e])
    strike = float(round(PUT_UNDER * spx / 10))
    if not ks.min() <= 10 * strike <= ks.max():
        return None, "the recorded SPX options don't reach 5% under the index"
    iv = float(np.interp(10 * strike, ks, ivs))
    t = normalise({"id": "put", "name": "put", "account": "x", "underlying": "SPY", "spot": spx / 10,
                   "legs": [{"qty": 1, "strike": strike, "right": "P", "expiry": e, "root": "SPY", "open_price": 0.0, "mark": {"mid": None, "iv": iv}}]})
    b = stress.Book([t], now)
    pnl, slope = _lines(b)
    return {"strike": strike, "expiry": f"{e[:4]}-{e[4:6]}-{e[6:8]}", "iv": iv, "cost": float(b.base.sum()), "pnl": np.round(pnl[:, 0], 1).tolist(), "slope": np.round(slope[:, 0], 2).tolist()}, None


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
                 "hist": [[d, round(float(x), 1), round(float(y), 1)] for d, x, y in zip(days[-130:], c[-130:], avg[-130:], strict=False)] if len(c) >= 130 else []}
    return {"trend": trend, "curve": {"on": term["term"] > 1, **term} if term else {"why": "no VIX and VIX3M reading of the same day"}}


def level_of(st: Any, value: float | None = None, save: bool = False) -> dict:
    """His "too long" line, or the hub's when he set none."""
    from trading_hub.market.store import Store
    store = Store(st.con, st.lock)
    if save:
        store.set_meta(LEVEL_KEY, "" if value is None else value)
    got = store.get_meta(LEVEL_KEY)
    return {"value": float(got) if got else LEVEL, "own": bool(got)}
