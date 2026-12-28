"""Six-fund monthly trend (G33, 28 Dec 2026, docs/research/OUTSIDE_IDEAS.md): Gemini's rule, the one new strategy that held up when re-run.

At each month end hold a fund only where its return over the last 210 sessions beats T-bills. Its share is (20% / 6) divided by its own
swings over 60 sessions, never over 100% in all; what is left stays in T-bills. Bought at the next open, held all month.
A diversifier, not a money-maker: it made less than half of SPY, with a sixth of its worst fall. Advice only: nothing here builds an order.

- Decided once a month on the last close of the month, once it has settled (15 minutes). A bar saved before that is not a close. In between the mix doesn't change, whatever prices do.
- Every fund and the T-bill rate are needed: with one missing there is no mix, never a mix without it.
- What an account "should hold" is counted only on a price and an account reading of today.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.core.bars import SETTLE

from .bounce import _date, _f
from .dips import finished
from .falling import MAX_BEHIND, accounts, book_of

FUNDS = {"SPY": "US shares", "EFA": "Shares outside the US", "IEF": "7-10 year Treasuries", "TLT": "20-year Treasuries", "GLD": "Gold", "DBC": "Commodities"}
BILL = "^IRX"                      # 13-week T-bill yield, %
LOOK, SWING, TARGET, FEE = 210, 60, 0.20, 0.0015      # sessions, sessions, yearly swings of the sum of six, what a T-bill fund keeps
MONTHS = 13
BILL_OLD = 5                       # sessions a T-bill rate is carried forward (bond holidays), never longer
CFG = {"fund_pct": 10.0}           # settings: stocks.trend_funds.fund_pct
LIMITS = {"fund_pct": (0, 30)}
# research/outside_bt: the rule on dividend-adjusted closes, 0.05% a trade, January 2007 to 24 December 2026, against holding SPY
TEST = {"from": 2007, "a_year": 6.4, "spy_a_year": 10.6, "worst_fall": -9.5, "spy_worst_fall": -55,
        "years": [[2007, 12.5, 5.1], [2008, 7.2, -36.8], [2009, 1.3, 26.4], [2010, 11.0, 15.1], [2011, 6.5, 1.9], [2012, 5.5, 16.0], [2013, 7.4, 32.3], [2014, 6.0, 13.5],
                  [2015, -2.6, 1.2], [2016, 3.7, 12.0], [2017, 13.3, 21.7], [2018, -5.5, -4.6], [2019, 15.9, 31.2], [2020, 5.4, 18.3], [2021, 12.9, 28.7], [2022, -1.7, -18.2],
                  [2023, 5.2, 26.2], [2024, 10.7, 24.9], [2025, 14.8, 17.7], [2026, 1.4, 9.8]]}
EVIDENCE = ("Real fund returns since 2007, after costs: 6.4% a year with a worst fall of 9.5%, SPY 10.6% and 55%. About 3.5% a year more than its share of the "
            "market's moves explains (t = 2.8), but since 2017 only 2.2% (t = 1.2, not proven). 2008 +7%, 2022 -2%. It held up a day late, at double costs and with other lengths. "
            "Gemini chose the six funds knowing how they had done, which flatters it. For an Australian account the currency is most of the risk: in A$ the worst fall was 30%. "
            "docs/research/OUTSIDE_IDEAS.md.")


def cfg_of(cfg: dict | None) -> dict:
    v, (lo, hi) = (cfg if isinstance(cfg, dict) else {}).get("fund_pct", CFG["fund_pct"]), LIMITS["fund_pct"]
    good = isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v)
    return {"fund_pct": min(max(float(v if good else CFG["fund_pct"]), lo), hi)}


def month_ends(last: date, n: int) -> list[date]:
    """The last `n` month ends whose session is over, oldest first. `last`: the last completed session."""
    out, y, m = [], last.year, last.month
    while len(out) < n:
        end = nyse.previous_trading_day(date(y + (m == 12), m % 12 + 1, 1))
        if end <= last:
            out.append(end)
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out[::-1]


def closes(get, now: datetime, read_at=None) -> tuple[pd.DataFrame | None, pd.Series | None, dict[str, str]]:
    """(the six funds' closes on days all have one, the T-bill rate on those days, {ticker: why it can't be used})."""
    got, why = {}, {}
    for t in (*FUNDS, BILL):
        df = get(t)
        s = None if df is None or "Close" not in df or not len(df) else finished(df, now, read_at(t) if read_at else None)["Close"].astype(float)
        if s is None or not len(s):
            why[t] = "no daily bars"
            continue
        s.index = pd.DatetimeIndex([pd.Timestamp(x).tz_localize(None).normalize() if pd.Timestamp(x).tzinfo else pd.Timestamp(x).normalize() for x in s.index])
        got[t] = s[~s.index.duplicated(keep="last")]
    if why:
        return None, None, why
    px = pd.DataFrame({t: got[t] for t in FUNDS}).dropna()
    px = px[[nyse.is_trading_day(d.date()) for d in px.index]]
    bill = got[BILL].reindex(px.index.union(got[BILL].index)).ffill(limit=BILL_OLD).reindex(px.index)
    if len(px) and pd.isna(bill.iloc[-1]):
        return None, None, {BILL: "no reading from the last week"}
    return px, (bill / 100 - FEE).clip(lower=0), why


def mix(px: pd.DataFrame, bill: pd.Series, day: date) -> dict | None:
    """The rule on the closes up to `day`: {ticker: {ret, hurdle, vol, on, weight}} as fractions. None without a full look-back that ends that day."""
    p = px[: pd.Timestamp(day)]
    if not len(p) or p.index[-1].date() != day or len(p) <= LOOK:
        return None
    days = [x.date() for x in p.index[-LOOK - 1:]]
    if set(nyse.trading_days(days[0], days[-1])) - set(days):       # a missing session would shift the look-back
        return None
    b = bill.reindex(p.index).iloc[-LOOK:]
    if b.isna().any():
        return None
    hurdle = float((1 + b / 252).prod() - 1)
    ret, vol = p.iloc[-1] / p.iloc[-LOOK - 1] - 1, p.pct_change().iloc[-SWING:].std() * 252 ** 0.5
    if not (vol > 0).all():
        return None
    w = (TARGET / len(FUNDS)) / vol * (ret > hurdle)
    w = w / max(w.sum(), 1.0)
    return {t: {"ret": float(ret[t]), "hurdle": hurdle, "vol": float(vol[t]), "on": bool(ret[t] > hurdle), "weight": float(w[t])} for t in FUNDS}


def held(positions: dict | None, account: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for leg in (positions or {}).get("legs") or []:
        t = str(leg.get("underlying") or leg.get("symbol") or "").upper()
        if t in FUNDS and (leg.get("secType") or "").upper() == "STK" and leg.get("account") == account:
            out[t] = out.get(t, 0.0) + float(leg.get("qty") or 0)
    return out


def account(acc: dict, positions: dict | None, now_mix: dict, prices: dict[str, float | None], pct: float, old: str | None) -> dict:
    """What the slice should hold in this account, beside what it holds. Never an order: shares of these funds may be there for another reason."""
    out = {"name": acc["name"], "target_usd": None, "rows": [], "need_usd": None, "why": None}
    if not acc["nav_usd"]:
        return {**out, "why": "the account's value in US$ isn't known: connect TWS"}
    target = acc["nav_usd"] * pct / 100
    out["target_usd"] = round(target)
    if (positions or {}).get("legs") is None:
        return {**out, "why": "no positions read yet: connect TWS"}
    if old:
        return {**out, "why": f"no share counts: the reading of your accounts {old}"}
    own = held(positions, acc["name"])
    need_px = [t for t in FUNDS if (now_mix[t]["weight"] or own.get(t)) and not prices.get(t)]
    if need_px:
        return {**out, "why": f"no fresh price for {', '.join(need_px)}: press Refresh data"}
    rows = [{"ticker": t, "want": round(target * now_mix[t]["weight"] / prices[t]) if now_mix[t]["weight"] else 0, "have": own.get(t, 0.0)} for t in FUNDS if now_mix[t]["weight"] or own.get(t)]
    need = sum(max(r["want"] - r["have"], 0) * prices[r["ticker"]] for r in rows if prices.get(r["ticker"]))
    out |= {"rows": rows, "need_usd": round(need)}
    if need and acc["cash_usd"] is None:
        out["why"] = "free cash not known: check it before you order"
    elif need and need > acc["cash_usd"]:
        out["why"] = f"more than the free cash of ${max(0, acc['cash_usd']):,.0f}" + (": buy less" if acc["cash_only"] else ": the rest is borrowed")
    return out


def build(get, risk: dict | None, positions: dict | None, *, cfg: dict | None = None, now: datetime | None = None, max_age: timedelta = timedelta(minutes=10), read_at=None) -> dict:
    """get(sym) -> daily bars (dividends in) or None. read_at(sym) -> when they were downloaded."""
    now, C = clock.now_et(now), cfg_of(cfg)
    ends = month_ends(nyse.last_completed_session(now - timedelta(seconds=SETTLE)), MONTHS)
    decided, first = ends[-1], nyse.next_trading_day(ends[-1])
    upcoming = nyse.previous_trading_day(date(first.year + (first.month == 12), first.month % 12 + 1, 1))
    book = book_of(risk, positions, max_age, now)
    base = {"decided": decided.isoformat(), "trade_on": first.isoformat(), "next": upcoming.isoformat(), "cfg": C, "book": book, "test": TEST, "evidence": EVIDENCE,
            "rows": [], "cash_pct": None, "months": [], "accounts": []}
    px, bill, why = closes(get, now, read_at)
    if why:
        return {**base, "status": "missing", "why": f"{'; '.join(sorted({w for w in why.values()}))} for {', '.join('the T-bill rate' if t == BILL else t for t in why)}: press Refresh data"}
    m = mix(px, bill, decided)
    if m is None:
        last = px.index[-1].date() if len(px) else None
        gap = f"the closes stop at {last}, before the month end of {decided}" if last and last < decided else f"a session is missing in the {LOOK} before {decided}, or there are too few"
        return {**base, "status": "missing", "why": f"{gap}: press Refresh data"}
    behind = clock.sessions_behind(px.index[-1].date(), now)
    fresh = behind is not None and behind <= MAX_BEHIND
    prices = {t: float(px[t].iloc[-1]) if fresh else None for t in FUNDS}
    past = [(d, mix(px, bill, d)) for d in ends]
    r1 = lambda x: _f(100 * x, 1)  # noqa: E731
    return {**base, "status": "ok", "why": None if fresh else f"the last close is {behind} sessions old: no share counts",
            "rows": [{"ticker": t, "say": FUNDS[t], "on": v["on"], "ret_pct": r1(v["ret"]), "hurdle_pct": r1(v["hurdle"]), "vol_pct": r1(v["vol"]), "weight_pct": r1(v["weight"]), "price": _f(prices[t]), "as_of": _date(px.index[-1])} for t, v in m.items()],
            "cash_pct": r1(1 - sum(v["weight"] for v in m.values())),
            "months": [{"decided": d.isoformat(), "weights": [r1(x[t]["weight"]) for t in FUNDS]} for d, x in past if x],
            "accounts": [account(a, positions, m, prices, C["fund_pct"], book["old"]) for a in accounts(risk)]}
