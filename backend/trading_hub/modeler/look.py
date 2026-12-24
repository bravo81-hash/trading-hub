"""The ticker's own chart for the Modeler (24 Dec 2026): a year of daily bars with their averages, where the price stands, and which
of the hub's strategies fit that. The state and the fits are the stock structurer's own (options_screen.classify and
options_structures.plan) or, for SPX and RUT, the index map's, so the Modeler can't recommend what Find ideas would not.

A fit is about the chart and the volatility only: earnings, liquidity and his limits are checked later, on Find ideas and Stage.
Read-only.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta

import pandas as pd

from trading_hub.core import calendar, clock
from trading_hub.stocks import options_data as OD  # noqa: N812
from trading_hub.stocks import options_screen as OS  # noqa: N812
from trading_hub.stocks import options_structures as OB  # noqa: N812

from . import shapes as S  # noqa: N812

SHOW = 150                       # sessions drawn: seven months
MAS = (21, 50, 200)
MAX_BACK = 380
INDEX_BARS = {"SPX": ("SPX", "^GSPC"), "RUT": ("RUT", "^RUT")}
STATE = {"Fresh Breakout": ("Breaking out", "g"), "Jumped / Extended Today": ("Stretched", "a"), "Pullback to Support": ("Pullback in an uptrend", "g"),
         "Range / Chop": ("Going sideways", "n"), "Downtrend / Avoid": ("Falling: stand aside", "r"), "No clear setup": ("No clear setup", "n")}


def demo_bars(ticker: str, spot: float, iv: float, now: datetime) -> pd.DataFrame:
    """A made-up year that ends at the demo price. The same ticker always gets the same one."""
    rnd, n, out = random.Random(ticker), MAX_BACK, [spot]
    for i in range(n - 1):
        out.append(out[-1] / math.exp(rnd.gauss(0.0004, iv / 16) + 0.004 * math.sin(i / 17)))
    out.reverse()
    d, days = clock.us_date(now), []
    while len(days) < n:
        if calendar.is_trading_day(d):
            days.append(d)
        d -= timedelta(days=1)
    rows = [(o := c * (1 + rnd.gauss(0, iv / 40)), max(o, c) * (1 + abs(rnd.gauss(0, iv / 45))), min(o, c) * (1 - abs(rnd.gauss(0, iv / 45))), c, 1e6 * (1 + rnd.random())) for c in out]
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close", "Volume"], index=pd.DatetimeIndex(reversed(days)))


def bars_view(df: pd.DataFrame) -> dict:
    """{bars: [[day, open, high, low, close]], ma: {21, 50, 200: [value or null]}} of the last sessions, averages worked out on all of them."""
    d = df[["Open", "High", "Low", "Close"]].astype(float).dropna().iloc[-(SHOW + 200):]
    r = lambda v: None if pd.isna(v) else round(float(v), 2)  # noqa: E731
    ma = {str(n): [r(v) for v in d["Close"].rolling(n).mean().iloc[-SHOW:]] for n in MAS}
    return {"bars": [[str(i)[:10], *(r(v) for v in x)] for i, x in zip(d.index[-SHOW:], d.iloc[-SHOW:].itertuples(index=False))], "ma": ma}


def without(out: dict, aside: dict[str, str]) -> dict:
    """The fits less what the hub's own verdict says to leave alone today, so this page can't mark a trade Stage then warns about.
    `aside`: {shape: why}."""
    keep = [k for k in sorted(out["fits"], key=out["fits"].get) if k not in aside]
    marks = {**(out.get("marks") or {}), **{k: {"state": "aside", "short": "Today says stand aside", "why": v} for k, v in aside.items()}}
    basis = out["basis"] or (None if keep else "The chart fits a strategy, but Today says stand aside")
    return {**out, "fits": {k: i + 1 for i, k in enumerate(keep)}, "marks": marks, "basis": basis}


SELLS = ("csp", "bull_put", "diagonal")      # structures that sell an option for its time value: Find ideas refuses them over a report


def earnings(out: dict, ev: dict, first: dict[str, str | None], today) -> dict:
    """The fits less the ones that would sell an option over an earnings report; an unknown date is said (`unsure`). `first`: each
    structure's first expiry here."""
    day = str(ev.get("earnings") or "")[:10]
    over = [k for k in out["fits"] if k in SELLS and day and today.isoformat() <= day <= (first.get(k) or "9999")]
    keep = [k for k in sorted(out["fits"], key=out["fits"].get) if k not in over]
    marks = {**(out.get("marks") or {}), **{k: {"state": "aside", "short": "Earnings first", "why": f"Earnings on {day}, before the option it sells expires"} for k in over}}
    return {**out, "fits": {k: i + 1 for i, k in enumerate(keep)}, "marks": marks, "basis": out["basis"] or (None if keep or not over else "The chart fits a strategy, but earnings come first"),
            "unsure": "Its earnings date isn't known: look it up before you sell an option on it" if not day and any(k in SELLS for k in keep) else None}


def _fact(id_: str, label: str, value: str, tone: str, tip: str) -> dict:
    return {"id": id_, "label": label, "value": value, "tone": tone, "tip": tip}


def stock(ticker: str, df: pd.DataFrame, iv: float | None, source: str, settings: dict, now: datetime) -> dict:
    """Where a stock stands and what fits: {state, facts, fits: {shape: rank from 1}, basis}. `iv` as a fraction."""
    cs = OS.classify(ticker, df, settings, None, None, now=now)
    if cs is None:
        return {"state": None, "facts": [], "fits": {}, "basis": "too few daily bars to judge the chart"}
    day, pc = clock.us_date(now).isoformat(), None if iv is None else 100 * iv
    if source == "demo":
        reg = OD.iv_regime(pc, cs.hv20, [], settings, hv60=cs.hv60)
    else:
        rank_iv, hist, note = OD.rank_inputs(settings, ticker, day, pc, source)
        reg = OD.iv_regime(pc, cs.hv20, hist, settings, hv60=cs.hv60, rank_iv=rank_iv, rank_note=note)
    word, tone = STATE.get(cs.state, (cs.state, "n"))
    known = reg["regime"] in ("Cheap", "Normal", "Rich")
    fits = {k: i + 1 for i, k in enumerate(k for k in OB.plan(cs.state, reg["regime"], cs.tier) if k in S.STOCK)} if known else {}
    facts = [_fact("state", "Chart", word, tone, "; ".join(cs.reasons[:3]) or cs.state)]
    if cs.rsi14 is not None:
        facts.append(_fact("rsi", "RSI", f"{cs.rsi14:.0f}", "a" if cs.rsi14 >= 70 or cs.rsi14 <= 30 else "n", "Relative strength over 14 days: above 70 is stretched up, below 30 stretched down"))
    for n, v in ((50, cs.ma50), (200, cs.ma200)):
        if v:
            gap = 100 * (cs.close / v - 1)
            facts.append(_fact(f"ma{n}", f"vs {n}-day", f"{'+' if gap >= 0 else '−'}{abs(gap):.1f}%", "g" if gap >= 0 else "r", f"The last close against its {n}-day average of {v:,.2f}"))
    facts.append(_fact("iv", "Options are", {"Cheap": "cheap", "Normal": "normally priced", "Rich": "dear"}.get(reg["regime"], "not rated"), {"Cheap": "b", "Rich": "a"}.get(reg["regime"], "n"), str(reg.get("basis") or "")))
    return {"state": cs.state, "facts": facts, "fits": fits, "basis": None if fits else "The hub has no strategy for a chart like this now" if known else "The options' price level isn't known, so no strategy is marked"}


def index(sym: str, df: pd.DataFrame | None, fams: list[dict]) -> dict:
    """SPX or RUT: the index map's own verdict on each strategy. `fams`: its rows ({family, state, short, why})."""
    facts = []
    if df is not None and len(df) >= 200:
        c = df["Close"].astype(float)
        for n in (50, 200):
            gap = 100 * (c.iloc[-1] / c.rolling(n).mean().iloc[-1] - 1)
            facts.append(_fact(f"ma{n}", f"vs {n}-day", f"{'+' if gap >= 0 else '−'}{abs(gap):.1f}%", "g" if gap >= 0 else "r", f"The last close against its {n}-day average"))
    mark = {f["family"]: {"state": f["state"], "short": f["short"], "why": f["why"]} for f in fams if f["family"] in S.BOARD}
    fits = {k: i + 1 for i, k in enumerate(k for k, v in mark.items() if v["state"] == "fit")}
    return {"state": None, "facts": facts, "fits": fits, "marks": mark, "basis": None if fits else "No index strategy passes its own gates now"}
