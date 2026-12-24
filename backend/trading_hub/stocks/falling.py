"""Falling markets (G32, 25 Dec 2026, docs/research/FALLING.md): the managed futures slice and the bear put spread.
Advice only: nothing here builds an order. The third tool, the MES short below the 200-day average, belongs to the
exposure and hedge page; this module only reads which side of the average the S&P is on.

- Slice: a fixed share of each account in funds that trade futures long and short across stocks, bonds, currencies and
  commodities, held always and topped up when it drifts. Real fund returns, not a model.
- Bear put spread: break-even in the test. For a day he is bearish anyway, and only below the 200-day average. Quoted on
  XSP (a tenth of the S&P 500, European style), because IBKR allows a cash account spreads on European-style options only.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import pandas as pd

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.core.pricing import VolTerm, atm_iv, bs_greeks, bs_price
from trading_hub.review.backtest import SKEW

from . import macro
from .bounce import _date, _f, _rsi

FUNDS = {"DBMF": "Copies the average big futures fund", "KMLM": "Follows trends, holds no stocks", "CTA": "Trends in bonds and commodities, holds no stocks"}
CFG = {"fund_pct": 10.0, "drift_pct": 25.0, "put_risk_pct": 1.0}     # settings: stocks.falling.*
DTE, HOLD = 45, 10
BUY_DELTA, SELL_DELTA = 0.50, 0.25
RATE, DIV = 0.04, 0.013
CASH_ACCOUNTS = ("SMSF",)
MAX_BEHIND = 1         # sessions: an older VIX prices nothing
# research/falling: SPX, one trade at a time while below the 200-day (no band), modelled prices, after costs
PUT_TEST = {"n": 246, "win_pct": 57, "avg_pct": 0.5, "avg_double_cost_pct": -2.8, "from": 1991,
            "by": [{"key": "fall", "label": "S&P fell over 3%", "pct": 88}, {"key": "flat", "label": "About flat", "pct": 11},
                   {"key": "rise", "label": "S&P rose over 2%", "pct": -79}]}
# average fund, return over cash in each fall of the S&P (S&P first)
FUND_TEST = {"avg_year_pct": 1.5, "worst_fall_pct": -24,
             "years": [{"label": "2008", "sp": -38, "fund": 7}, {"label": "2018", "sp": -6, "fund": -7}, {"label": "2022", "sp": -20, "fund": 20}]}
FUND_EVIDENCE = ("Average of six managed futures funds since 2007 (RYMFX, AQMIX, PQTIX, DBMF, KMLM, CTA), their real returns over cash: +1.5% a "
                 "year, worst fall 24%. 20% on top of a stand-in book cut the 2022 loss from 20% to 15% and did nothing in the fast falls of 2020 "
                 "and 2025. Funds that closed are missing, so this flatters them. docs/research/FALLING.md.")
PUT_EVIDENCE = ("246 trades on the S&P since 1991 while it was below its 200-day average, option prices modelled from the VIX: 57% won, +0.5% of the "
                "money risked per trade, -2.8% with double the costs, so about break-even. No edge: use it to act on a view, not to make "
                "income. docs/research/FALLING.md.")


def cfg_of(cfg: dict | None) -> dict:
    c = cfg if isinstance(cfg, dict) else {}
    return {k: float(c.get(k, v)) for k, v in CFG.items()}


# ------------------------------------------------------------------ which side of the average
def finished(closes: pd.Series | None, now: datetime) -> pd.Series | None:
    """Closes of sessions that have ended: the forming bar decides nothing."""
    if closes is None:
        return None
    s = closes.dropna().astype(float)
    last = nyse.last_completed_session(now)
    return s[[pd.Timestamp(t).date() <= last for t in s.index]] if len(s) else s


def side_of(light: dict | None) -> dict:
    """The exposure page's light (risk/exposure.lights) in this page's words. One answer in the whole hub: nothing is worked out twice."""
    x = light or {}
    if x.get("on") is None:
        return {"side": None, "why": x.get("why") or "no reading of the S&P's 200-day average"}
    hist = x.get("hist") or []
    rsi = _rsi(pd.Series([float(h[1]) for h in hist]), 2).iloc[-1] if len(hist) > 20 else None
    return {"side": "below" if x["on"] else "above", "since": x.get("since"), "as_of": x.get("asof"), "price": _f(x.get("px")), "average": _f(x.get("avg")),
            "gap_pct": _f(100 * (x["px"] / x["avg"] - 1)), "flips_at": _f(x["back"] if x["on"] else x["line"]), "rsi2": _f(rsi, 1)}


# ------------------------------------------------------------------ the slice
def accounts(risk: dict | None) -> list[dict]:
    fx, bal = macro.fx_rates(risk), ((risk or {}).get("_feed") or {}).get("balances") or {}
    out = []
    for a, v in ((risk or {}).get("per_account") or {}).items():
        rate, nav, b = fx.get((v.get("nav_currency") or "").upper()), v.get("nav"), bal.get(a) or {}
        cash = [b[k] for k in ("TotalCashValue", "AvailableFunds") if b.get(k) is not None]
        out.append({"name": a, "nav_usd": nav / rate if nav is not None and rate else None, "cash_only": a in CASH_ACCOUNTS,
                    "cash_usd": min(cash) / rate if cash and rate else None})
    return out


def held(positions: dict | None, account: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for leg in (positions or {}).get("legs") or []:
        t = str(leg.get("underlying") or leg.get("symbol") or "").upper()
        if t in FUNDS and (leg.get("secType") or "").upper() == "STK" and leg.get("account") == account:
            out[t] = out.get(t, 0.0) + float(leg.get("qty") or 0)
    return out


def slice_for(acc: dict, positions: dict | None, prices: dict[str, float | None], cfg: dict) -> dict:
    """What the account holds in the funds against its target, and the shares that close the gap."""
    base = {"name": acc["name"], "held_usd": None, "target_usd": None, "act": None, "orders": []}
    if (positions or {}).get("legs") is None:
        return {**base, "why": "no positions read yet: connect TWS"}
    if not acc["nav_usd"]:
        return {**base, "why": "the account's value in US$ isn't known: connect TWS"}
    own = held(positions, acc["name"])
    gone = [t for t in FUNDS if not prices.get(t)]
    if gone:
        return {**base, "why": f"no fresh price for {', '.join(gone)}: press Refresh data"}
    have = sum(own.get(t, 0) * prices[t] for t in FUNDS)
    target = acc["nav_usd"] * cfg["fund_pct"] / 100
    gap = target - have
    act = "hold" if abs(gap) <= target * cfg["drift_pct"] / 100 else "buy" if gap > 0 else "trim"
    each, orders = target / len(FUNDS), []
    if act != "hold":
        for t in FUNDS:
            n = math.trunc((each - own.get(t, 0) * prices[t]) / prices[t])
            if (n > 0) == (act == "buy") and n:           # one direction only: no fund is sold to buy another
                orders.append({"ticker": t, "n": n, "usd": round(n * prices[t])})
    why, need = None, sum(o["usd"] for o in orders if o["n"] > 0)
    if act == "buy" and acc["cash_only"]:
        cash = acc["cash_usd"]
        if cash is None:
            why = "free cash not known: check it before you order"
        elif need > cash:
            k = max(0.0, cash) / need
            orders = [{**o, "n": n, "usd": round(n * prices[o["ticker"]])} for o in orders if (n := math.floor(o["n"] * k)) > 0]
            why = f"free cash of ${max(0, cash):,.0f} is the limit"
    return {**base, "held_usd": round(have), "held_pct": _f(100 * have / acc["nav_usd"], 1), "target_usd": round(target), "act": act, "orders": orders,
            "shares": own, "why": why}


def funds_view(get, now: datetime) -> tuple[list[dict], dict[str, float | None], dict | None]:
    rows, prices, series = [], {}, {}
    for t, say in FUNDS.items():
        df = get(t)
        s = finished(None if df is None else df["Close"], now)
        ok = s is not None and len(s) > 0
        behind = clock.sessions_behind(pd.Timestamp(s.index[-1]).date(), now) if ok else None
        fresh = ok and behind is not None and behind <= 5
        prices[t] = float(s.iloc[-1]) if fresh else None
        r = {"ticker": t, "say": say, "price": _f(prices[t]), "as_of": _date(s.index[-1]) if ok else None, "year_pct": None,
             "why": None if fresh else "no daily bars: press Refresh data" if not ok else f"the last close is {behind} sessions old"}
        if fresh and len(s) > 252:
            r["year_pct"] = _f(100 * (s.iloc[-1] / s.iloc[-253] - 1), 1)
        if fresh:
            series[t] = s
        rows.append(r)
    spy = get("SPY")
    if spy is not None and len(spy):
        series["S&P 500"] = finished(spy["Close"], now)
    if len(series) < 2:
        return rows, prices, None
    j = pd.DataFrame(series).dropna().tail(504)
    if len(j) < 60:
        return rows, prices, None
    j = 100 * j / j.iloc[0]
    j = pd.concat([j.iloc[:-1:5], j.iloc[[-1]]])
    return rows, prices, {"t": [_date(x) for x in j.index], "lines": [{"name": c, "v": [_f(x, 1) for x in j[c]]} for c in j]}


# ------------------------------------------------------------------ the put spread
def _expiry(today: date) -> date:
    """The Friday nearest to 45 days out, the day before when the exchange is shut."""
    d = today + timedelta(days=DTE)
    d += timedelta(days=(4 - d.weekday() + 3) % 7 - 3)
    while not nyse.is_trading_day(d):
        d -= timedelta(days=1)
    return d


def _iv(spot: float, k: float, days: float, term: VolTerm) -> float:
    """The skew fitted on his ONE fills (review/backtest.py), the one the test used."""
    a, b, c = SKEW["SPX"]
    m = min(max(math.log(k / spot) / math.sqrt(max(days, 1) / 365), -1.5), -b / (2 * c))
    return atm_iv(days, term) * max(a + b * m + c * m * m, 0.3)


def put_spread(spx: float, term: VolTerm, today: date) -> dict | None:
    """Buy the 50-delta put, sell the 25-delta one, about 45 days out, on XSP. Model prices at mid."""
    s, exp = spx / 10, _expiry(today)
    days = (exp - today).days
    T = days / 365

    def at(target: float) -> int:
        ks = range(math.floor(s * 0.7), math.ceil(s * 1.05))
        return min(ks, key=lambda k: abs(-bs_greeks(s, k, T, RATE, DIV, _iv(s, k, days, term), "P")["delta"] - target))
    k1, k2 = at(BUY_DELTA), at(SELL_DELTA)
    if k2 >= k1:
        return None

    def worth(px: float, left: float) -> float:
        if left <= 0:
            return max(k1 - px, 0) - max(k2 - px, 0)
        p = [bs_price(px, k, left / 365, RATE, DIV, _iv(px, k, left, term), "P") for k in (k1, k2)]
        return min(max(p[0] - p[1], 0.0), k1 - k2)
    debit = worth(s, days)
    if not 0.05 < debit / (k1 - k2) < 0.8:
        return None
    exit_day = nyse.add_trading_days(today, HOLD)
    left = (exp - exit_day).days
    lo, hi = min(k2 * 0.97, s * 0.9), s * 1.06
    xs = sorted({round(lo + (hi - lo) * i / 50, 1) for i in range(51)} | {float(k1), float(k2), round(k1 - debit, 2)})
    money = lambda px, d: round(100 * (worth(px, d) - debit))  # noqa: E731
    return {"on": "XSP", "spot": _f(s), "expiry": exp.isoformat(), "dte": days, "buy": k1, "sell": k2, "debit": round(debit, 2), "max_loss": round(100 * debit),
            "max_gain": round(100 * (k1 - k2 - debit)), "breakeven": round(k1 - debit, 2), "exit_by": exit_day.isoformat(), "iv_pct": _f(100 * atm_iv(days, term), 1),
            "xs": xs, "expiry_pnl": [money(x, 0) for x in xs], "exit_pnl": [money(x, left) for x in xs]}


def spreads(acc: dict, risk_pct: float, max_loss: float) -> dict:
    if not acc["nav_usd"]:
        return {"name": acc["name"], "n": None, "usd": None, "why": "the account's value in US$ isn't known: connect TWS"}
    budget, why = acc["nav_usd"] * risk_pct / 100, None
    if acc["cash_only"]:
        if acc["cash_usd"] is None:
            why = "free cash not known: check it before you order"
        elif acc["cash_usd"] < budget:
            budget, why = max(0.0, acc["cash_usd"]), "free cash is the limit"
    n = math.floor(budget / max_loss)
    return {"name": acc["name"], "n": n, "usd": round(n * max_loss), "why": why or (None if n else "one spread is more than this size")}


# ------------------------------------------------------------------ the page
def term_of(vol: dict | None, now: datetime) -> tuple[VolTerm | None, str | None]:
    """The hub's one VIX reading (snapshot) as a term structure, or why it can't price today."""
    v = vol or {}
    if not v.get("vix") or not v.get("vix3m"):
        return None, "no VIX and VIX3M of the same day: press Refresh data"
    if v.get("src") != "live":
        behind = clock.sessions_behind(date.fromisoformat(str(v.get("asof"))[:10]), now)
        if behind is None or behind > MAX_BEHIND:
            return None, f"the newest VIX close is {behind} sessions old: press Refresh data"
    return VolTerm(vix=v["vix"], vix3m=v["vix3m"]), None


def build(get, light: dict | None, vol: dict | None, risk: dict | None, positions: dict | None, *, cfg: dict | None = None,
          now: datetime | None = None) -> dict:
    """get(sym) -> daily bars or None. light: exposure.lights(st)["trend"]. vol: the snapshot's VIX reading."""
    now, C = clock.now_et(now), cfg_of(cfg)
    tr, accts = side_of(light), accounts(risk)
    rows, prices, chart = funds_view(get, now)
    term, term_why = term_of(vol, now)
    plan, why = None, tr.get("why") or term_why
    if tr["side"] and term:
        plan = put_spread(tr["price"], term, now.date())
        why = None if plan else "the model gave no sensible price today"
    state = {"below": "only_if_bearish", "above": "not_now"}.get(tr["side"])
    return {"trend": tr, "cfg": C,
            "slice": {"funds": rows, "chart": chart, "accounts": [slice_for(a, positions, prices, C) for a in accts], "test": FUND_TEST, "evidence": FUND_EVIDENCE},
            "put": {"state": state, "plan": plan, "why": why, "accounts": [spreads(a, C["put_risk_pct"], plan["max_loss"]) for a in accts] if plan else [],
                    "test": PUT_TEST, "evidence": PUT_EVIDENCE}}
