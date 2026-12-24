"""Account, Greeks, IV and assignment metrics from IBKR.  (C1-C4)

# from: TWS Matcher market_metrics.py (2 Dec). Changes: async ib_async calls
# (asyncio.sleep instead of ib.sleep), maths from core.pricing (same Black-
# Scholes, r=4%, q=0), the IV cache lives in SQLite instead of iv_cache.json,
# and every "today" is the US trading date (clock.us_date) -- BUG-8 fixed.
# Daily P&L per account (TM daily_pnl.py, FX) is C2 part 2.

Pacing notes, learned by TM probing a live TWS:
  - reqPnLSingle and reqMktData each use a per-connection line, and a book of
    ~160 options overruns the default 100 market-data lines, so both are issued
    in chunks and cancelled before the next chunk.
  - Historical IV is one pacing-limited request per underlying and moves once a
    day, so a day's answer is cached.
  - IBKR reports "no value" as DBL_MAX rather than null; _num() scrubs it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any

from trading_hub.core import clock, pricing
from trading_hub.core.tws import answer
from trading_hub.positions.settlement import (
    CASH_SETTLED_ROOTS,
    INDEX_EXCHANGE,
    _bar_day,
    _num,
)

log = logging.getLogger(__name__)

MKT_DATA_CHUNK = 45   # well under the default 100-line allowance
PNL_CHUNK = 45
GREEKS_WAIT_S = 8
PNL_WAIT_S = 4
UNDER_WAIT_S = 12  # longest wait for the underlyings' prior closes; it stops as soon as every one is in
IV_LOOKBACK = "1 Y"
RISK_FREE_RATE = 0.04
DIVIDEND_YIELD = 0.0

# Account fields worth showing, in display order.
ACCOUNT_TAGS = [
    "NetLiquidation", "TotalCashValue", "GrossPositionValue",
    "FullInitMarginReq", "FullMaintMarginReq", "ExcessLiquidity",
    "AvailableFunds", "BuyingPower", "UnrealizedPnL", "RealizedPnL",
]

# An in-the-money short American option is at risk of early exercise once its
# remaining extrinsic value is small enough that the holder gives up little by
# exercising. Below this many dollars per share, treat it as live risk.
# Heuristic (TM), not a model of exercise behaviour.
ASSIGNMENT_EXTRINSIC = 0.50


def _chunks(seq, n):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _expiry_date(expiry) -> date | None:
    e = str(expiry or "")
    try:
        return date(int(e[:4]), int(e[4:6]), int(e[6:8]))
    except (TypeError, ValueError, IndexError):
        return None


def days_to_expiry(expiry, as_of: date | None = None) -> int | None:
    e = _expiry_date(expiry)
    return (e - (as_of or clock.us_date())).days if e else None


def years_to_expiry(expiry, as_of: date | None = None) -> float | None:
    days = days_to_expiry(expiry, as_of)
    return days / 365.0 if days is not None and days > 0 else None


def expiry_label(e) -> str:
    e = str(e or "")
    return f"{e[:4]}-{e[4:6]}-{e[6:]}" if len(e) == 8 else (e or "-")


def theta_estimate(spot, strike, years, sigma, right) -> float | None:
    """Local Black-Scholes theta per day per share: a check on IB's, never used in totals."""
    vals = [_num(x) for x in (spot, strike, years, sigma)]
    if any(v is None or v <= 0 for v in vals) or right not in ("C", "P"):
        return None
    return pricing.bs_theta_per_day(*vals, right, RISK_FREE_RATE, DIVIDEND_YIELD)


def model_greeks(spot, strike, years, sigma, right) -> dict | None:
    """Per-share delta, gamma, vega (per vol point), theta (per day), or None if an input is missing."""
    vals = [_num(x) for x in (spot, strike, years, sigma)]
    if any(v is None or v <= 0 for v in vals) or right not in ("C", "P"):
        return None
    s, k, t, v = vals
    g = pricing.bs_greeks(s, k, t, RISK_FREE_RATE, DIVIDEND_YIELD, v, right)
    return {"delta": g["delta"], "gamma": g["gamma"], "vega": g["vega"], "theta": g["theta"]}


def model_iv(price, spot, strike, years, right) -> float | None:
    vals = [_num(x) for x in (price, spot, strike, years)]
    if any(v is None or v <= 0 for v in vals) or right not in ("C", "P"):
        return None
    p, s, k, t = vals
    return pricing.implied_vol(p, s, k, t, RISK_FREE_RATE, DIVIDEND_YIELD, right)


def _underlying(sym: str):
    from ib_async import Index, Stock
    return Index(sym, INDEX_EXCHANGE[sym], "USD") if sym in INDEX_EXCHANGE else Stock(sym, "SMART", "USD")


# --------------------------------------------------------------- accounts (C4)
def account_values(values, accounts=None) -> dict:
    """Per-account balances and margin from ``ib.accountValues()``. No market data needed.

    ``headroom_pct`` is excess liquidity over NAV now. It is not a loss limit:
    margin requirements move with prices and volatility.
    """
    raw: dict[str, dict] = defaultdict(dict)
    values = list(values)
    base = {v.account: v.currency.upper() for v in values
            if v.tag == "NetLiquidation" and v.currency
            and v.currency.upper() != "BASE" and not getattr(v, "modelCode", "")}
    for v in values:
        if v.tag not in ACCOUNT_TAGS or (accounts and v.account not in accounts):
            continue
        if getattr(v, "modelCode", ""):
            continue  # a model subtotal must not replace the account total
        val = _num(v.value)
        if val is None:
            continue
        cur = (v.currency or "").upper()
        # A currency-specific balance never overwrites the base-currency total,
        # whatever order the rows arrive in.
        account_base = base.get(v.account)
        if cur not in ("", "BASE", account_base):
            continue
        if v.tag in raw[v.account] and cur != "BASE":
            continue
        raw[v.account][v.tag] = val
        raw[v.account]["currency"] = account_base

    for d in raw.values():
        nav, excess, init = d.get("NetLiquidation"), d.get("ExcessLiquidity"), d.get("FullInitMarginReq")
        d["headroom_pct"] = excess / nav * 100 if nav and nav > 0 and excess is not None else None
        d["init_margin_util_pct"] = init / nav * 100 if nav and nav > 0 and init is not None else None
    return dict(raw)


# ------------------------------------------------------------- position P&L
async def position_pnl(ib: Any, positions) -> dict:
    """{(account, conId): daily / unrealised / realised / value / position} via reqPnLSingle."""
    wanted = sorted({(p.account, p.contract.conId) for p in positions if p.contract.conId})
    out: dict[tuple, dict] = {}
    for chunk in _chunks(wanted, PNL_CHUNK):
        subs = []
        try:
            for a, c in chunk:
                subs.append((a, c, ib.reqPnLSingle(a, "", c)))
            await asyncio.sleep(PNL_WAIT_S)
            for a, c, s in subs:
                out[(a, c)] = {"daily_pnl": _num(s.dailyPnL), "unrealized_pnl": _num(s.unrealizedPnL),
                               "realized_pnl": _num(s.realizedPnL), "market_value": _num(s.value),
                               "position": _num(s.position)}
        finally:
            for a, c, _ in subs:
                ib.cancelPnLSingle(a, "", c)
    return out


# ----------------------------------------------------------------- Greeks (C1)
async def greeks(ib: Any, positions, as_of: date | None = None) -> dict:
    """{conId: greeks} from IB's option model (tick 106), one line per contract (not per account)."""
    uniq = {}
    for p in positions:
        c = p.contract
        if c.secType == "OPT" and p.position and c.conId not in uniq:
            uniq[c.conId] = c

    out: dict[int, dict] = {}
    unquoted: list[tuple] = []
    # Seen live: with no type set, TWS sent stock options nothing at all outside US hours (index options still
    # quoted). 2 = live in session, frozen otherwise; frozen marks keep their type and are labelled as such.
    if callable(getattr(ib, "reqMarketDataType", None)):
        ib.reqMarketDataType(2)
    for chunk in _chunks(uniq.values(), MKT_DATA_CHUNK):
        live = []
        try:
            for c in chunk:
                if not c.exchange:
                    c.exchange = "SMART"
                t = ib.reqMktData(c, "", False, False)
                # ib_async reuses Ticker objects after a cancel: an old model quote
                # must not pass for a fresh one.
                t.modelGreeks = None
                t.close = float("nan")
                t.bid = t.ask = float("nan")  # a stale quote from an earlier request must not price the leg
                t.marketDataType = None  # ib_async starts it at 1: "live" only once TWS says so
                live.append((c, t))
            await asyncio.sleep(GREEKS_WAIT_S)
            for c, t in live:
                g = t.modelGreeks
                if not g:
                    close = _num(getattr(t, "close", None))
                    if close is not None and close > 0:
                        unquoted.append((c, close))
                    continue
                iv, spot = _num(g.impliedVol), _num(g.undPrice)
                years = years_to_expiry(c.lastTradeDateOrContractMonth, as_of)
                out[c.conId] = {
                    "iv": iv, "delta": _num(g.delta), "gamma": _num(g.gamma), "vega": _num(g.vega),
                    "theta": _num(g.theta), "theta_ib": _num(g.theta),
                    "theta_estimate": theta_estimate(spot, _num(c.strike), years, iv, c.right),
                    "theta_source": "ib", "greeks_source": "ib",
                    "market_data_type": _data_type(c, getattr(t, "marketDataType", None)),
                    "opt_price": _num(g.optPrice), "und_price": spot,
                    # the market's bid/ask: the risk feed marks a leg at their mid, as ONE does; optPrice is IB's model
                    "bid": _num(getattr(t, "bid", None)), "ask": _num(getattr(t, "ask", None)),
                }
        finally:
            for c, _ in live:
                ib.cancelMktData(c)
    out.update(await prior_close_greeks(ib, unquoted, as_of))
    closes = {c.conId for c, _ in unquoted}
    if none := [f"{c.symbol} {c.lastTradeDateOrContractMonth} {c.strike:g}{c.right} ({'no estimate from its close' if i in closes else 'no close either'})"
                for i, c in uniq.items() if i not in out]:
        log.info("no greeks from TWS for %d of %d options: %s", len(none), len(uniq), ", ".join(none))
    return out


def _data_type(c, mdt):
    """TWS's market-data type for a quote, never "live" (1) for a stock option outside 09:30-16:00 ET: seen live,
    frozen stock-option marks came through as 1. Index options (SPX, RUT...) do trade overnight."""
    if mdt == 1 and c.symbol not in INDEX_EXCHANGE and clock.session_phase() not in ("open", "last_hour"):
        return 2
    return mdt


async def prior_close_greeks(ib: Any, unquoted, as_of: date | None = None) -> dict:
    """Greeks for options IB couldn't model from a live quote.

    Single-stock options only quote 09:30-16:00 New York, and a Melbourne trader
    looks at the book mostly outside those hours. Rather than blank those legs
    (which blanks every total they belong to and hides the assignable legs from
    the radar), solve an IV from the option's prior close against the
    underlying's prior close and price Greeks from that pair. Black-Scholes
    with fixed carry: an estimate, labelled as one, never mixed with IB's model.
    """
    unquoted = list(unquoted)
    if not unquoted:
        return {}
    unders, subs, out = {}, [], {}
    try:
        for sym in sorted({c.symbol for c, _ in unquoted if c.symbol}):
            try:
                contract = _underlying(sym)
                if not await answer(ib.qualifyContractsAsync(contract), sym):  # needs a conId first
                    continue
                t = ib.reqMktData(contract, "", False, False)
                t.close = float("nan")
                subs.append(contract)
                unders[sym] = t
            except Exception as exc:  # noqa: BLE001  no underlying, no estimate: stays missing
                log.warning("underlying close for %s failed: %s", sym, exc)
                continue
        # wait until every underlying's close tick is in (seen live: 3 s was sometimes not enough pre-market)
        waited = 0.0
        if unders:
            await asyncio.sleep(0)  # let ticks already sent arrive
        while unders and waited < UNDER_WAIT_S and any(_num(t.close) is None for t in unders.values()):
            await asyncio.sleep(0.25)
            waited += 0.25
        for c, opt_close in unquoted:
            t = unders.get(c.symbol)
            spot = _num(getattr(t, "close", None)) if t else None
            strike = _num(c.strike)
            years = years_to_expiry(c.lastTradeDateOrContractMonth, as_of)
            iv = model_iv(opt_close, spot, strike, years, c.right)
            g = model_greeks(spot, strike, years, iv, c.right) if iv else None
            if not g:
                continue
            out[c.conId] = {"iv": iv, **g, "theta_ib": None, "theta_estimate": g["theta"],
                            "theta_source": "prior_close_estimate", "greeks_source": "prior_close_estimate",
                            "market_data_type": None, "opt_price": opt_close, "und_price": spot}
    finally:
        for contract in subs:
            ib.cancelMktData(contract)
    return out


# ------------------------------------------------------------- IV rank (C3)
class IvCache:
    """One row per symbol: the stats fetched for one US trading date."""

    def __init__(self, con: sqlite3.Connection, lock: threading.RLock):
        self.con, self.lock = con, lock

    def get(self, sym: str, day: str) -> dict | None:
        with self.lock:
            row = self.con.execute("SELECT data FROM iv_daily WHERE symbol=? AND day=?", (sym, day)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, sym: str, day: str, rec: dict) -> None:
        with self.lock:
            self.con.execute("INSERT OR REPLACE INTO iv_daily(symbol, day, data) VALUES (?,?,?)",
                             (sym, day, json.dumps(rec)))
            self.con.commit()


def iv_record(bars, now: datetime | None = None) -> dict:
    """IV, IV rank and IV percentile from a year of daily implied-vol bars.

    IV rank places today's IV in the year's high-low range; IV percentile is the
    share of days that closed below it. A single spike distorts rank but barely
    moves percentile, so both are kept.
    """
    valid = [b for b in bars or [] if (_num(b.close) or 0) > 0]
    vals = [_num(b.close) for b in valid]
    if len(vals) < 2:
        return {"error": "no IV history"}
    cur, lo, hi, prev = vals[-1], min(vals), max(vals), vals[-2]
    return {
        "iv": cur,
        "iv_rank": (cur - lo) / (hi - lo) * 100 if hi > lo else None,
        "iv_percentile": sum(1 for v in vals if v < cur) / len(vals) * 100,
        "chg": cur - prev, "chg_pct": (cur - prev) / prev * 100 if prev else None,
        "low_1y": lo, "high_1y": hi, "samples": len(vals),
        "iv_as_of": _bar_day(valid[-1]),
        "iv_retrieved_at": (now or datetime.now(UTC)).isoformat(),
    }


async def iv_stats(ib: Any, underlyings, cache: IvCache | None = None, now: datetime | None = None) -> dict:
    """{symbol: iv, iv_rank, iv_percentile, chg, chg_pct, ...}; {"error": ...} for a symbol that failed."""
    day = clock.us_date(now).isoformat()  # BUG-8: TM used the local date
    out: dict[str, dict] = {}
    for sym in sorted({s for s in underlyings if s}):
        hit = cache.get(sym, day) if cache else None
        if hit and hit.get("iv_as_of"):
            out[sym] = hit
            continue
        try:
            details = await answer(ib.reqContractDetailsAsync(_underlying(sym)), sym)
            if not details:
                out[sym] = {"error": "no contract details"}
                continue
            bars = await ib.reqHistoricalDataAsync(details[0].contract, "", IV_LOOKBACK, "1 day",
                                                   "OPTION_IMPLIED_VOLATILITY", True, 1)
        except Exception as exc:  # noqa: BLE001  one bad symbol must not stop the run
            out[sym] = {"error": f"{type(exc).__name__}: {exc}"}
            continue
        rec = iv_record(bars, now)
        out[sym] = rec
        if cache and "error" not in rec:
            cache.put(sym, day, rec)
    return out


# ------------------------------------------------- expiry & assignment radar (C2)
def assess_expiry_risk(positions, greeks_by_con: dict, within_days: int = 7, as_of: date | None = None,
                       alias=lambda a: a) -> dict:
    """Legs near expiry, and short options exposed to early assignment.

    Two different clocks. The expiry radar is work that has to happen (roll,
    close or settle) before a contract disappears. The assignment radar is
    something that can happen tonight without warning: assignment turns a short
    option into stock, which is how an SMSF ends up short shares it may not hold.
    """
    today = as_of or clock.us_date()
    expiring, assignment, unknown = [], [], []
    for p in positions:
        c = p.contract
        if c.secType != "OPT" or not p.position:
            continue
        dte = days_to_expiry(c.lastTradeDateOrContractMonth, today)
        g = greeks_by_con.get(c.conId) or {}
        spot, strike = g.get("und_price"), _num(c.strike)
        intrinsic = None
        if spot and strike:
            intrinsic = max(0.0, spot - strike) if c.right == "C" else max(0.0, strike - spot)
        px = g.get("opt_price")
        extrinsic = px - intrinsic if px is not None and intrinsic is not None else None
        row = {
            "account": alias(p.account), "underlying": c.symbol, "tradingClass": c.tradingClass,
            "expiry": c.lastTradeDateOrContractMonth, "expiry_label": expiry_label(c.lastTradeDateOrContractMonth),
            "strike": strike, "right": c.right, "qty": float(p.position), "dte": dte, "spot": spot,
            "delta": g.get("delta"), "intrinsic": intrinsic, "extrinsic": extrinsic,
            "itm": intrinsic > 0 if intrinsic is not None else None,
            "cash_settled": (c.tradingClass or c.symbol) in CASH_SETTLED_ROOTS or c.symbol in CASH_SETTLED_ROOTS,
            "greeks_source": g.get("greeks_source"),
        }
        if dte is not None and 0 <= dte <= within_days:
            expiring.append(row)
        if dte is None or (p.position < 0 and not row["cash_settled"] and (intrinsic is None or extrinsic is None)):
            unknown.append(row)
        if p.position < 0 and not row["cash_settled"] and row["itm"] and extrinsic is not None \
                and extrinsic <= ASSIGNMENT_EXTRINSIC:
            assignment.append(row)

    expiring.sort(key=lambda r: (r["dte"], r["underlying"], r["strike"] or 0))
    assignment.sort(key=lambda r: (r["extrinsic"] if r["extrinsic"] is not None else 99,
                                   r["dte"] if r["dte"] is not None else 9999))
    return {"expiring": expiring, "assignment_risk": assignment, "unknown": unknown,
            "within_days": within_days, "extrinsic_threshold": ASSIGNMENT_EXTRINSIC}


# ---------------------------------------------------------------- rollups (C1)
FIELDS = ("delta", "gamma", "vega", "theta", "delta_dollars", "gamma_dollars",
          "daily_pnl", "unrealized_pnl", "market_value")


def aggregate(positions, pnl: dict, greeks_by_con: dict, iv: dict, nav=None, nav_currency=None) -> dict:
    """Roll open options up per underlying and per (underlying, expiry).

    IB quotes Greeks per share, so each is scaled by qty x multiplier: delta and
    gamma read as share-equivalents, theta as dollars a day, vega as dollars per
    vol point. ``delta_dollars`` (delta x underlying) makes a 7,700 index and a
    200 stock comparable; ``gamma_dollars`` is the change in delta $ for a 1% rise.

    Money stays in contract currency; % NAV only when it matches the NAV
    currency (no FX). A missing input makes the affected total missing, never 0.
    """
    buckets: dict[tuple, dict] = {}
    per_ticker: dict[str, dict] = {}

    def blank(**kw):
        return {**{f: 0.0 for f in FIELDS}, "positions": 0, "contracts": 0.0, "greeks_missing": 0,
                "missing_fields": {f: 0 for f in FIELDS}, "currencies": set(),
                "non_live_greeks": 0, "estimated_greeks": 0, **kw}

    for p in positions:
        c = p.contract
        if c.secType != "OPT" or not p.position:
            continue
        sym, exp = c.symbol or c.tradingClass, c.lastTradeDateOrContractMonth
        qty = float(p.position)
        shares = qty * float(c.multiplier or 100)
        per_ticker.setdefault(sym, blank(underlying=sym))
        buckets.setdefault((sym, exp), blank(underlying=sym, expiry=exp, expiry_label=expiry_label(exp)))

        g = greeks_by_con.get(c.conId) or {}
        row = pnl.get((p.account, c.conId)) or {}
        values = {f: (_num(g.get(f)) * shares if _num(g.get(f)) is not None else None)
                  for f in ("delta", "gamma", "vega", "theta")}
        spot = _num(g.get("und_price"))
        ok_spot = spot is not None and spot > 0
        values["delta_dollars"] = values["delta"] * spot if values["delta"] is not None and ok_spot else None
        values["gamma_dollars"] = values["gamma"] * spot * spot / 100 if values["gamma"] is not None and ok_spot else None
        values.update({f: _num(row.get(f)) for f in ("daily_pnl", "unrealized_pnl", "market_value")})
        if row.get("position") is not None and row["position"] != qty:
            for f in ("daily_pnl", "unrealized_pnl", "market_value"):
                values[f] = None  # the position changed while collecting

        for target in (per_ticker[sym], buckets[(sym, exp)]):
            target["currencies"].add(getattr(c, "currency", None) or "unknown")
            if any(values[f] is None for f in ("delta", "gamma", "vega", "theta", "delta_dollars")):
                target["greeks_missing"] += 1
            if g.get("greeks_source") == "prior_close_estimate":
                target["estimated_greeks"] += 1
            elif g and g.get("market_data_type") != 1:
                target["non_live_greeks"] += 1
            for f, v in values.items():
                if v is None:
                    target["missing_fields"][f] += 1
                else:
                    target[f] += v
            target["positions"] += 1
            target["contracts"] += qty

    def finish(d):
        currencies = sorted(d.pop("currencies"))
        d["currency"] = currencies[0] if len(currencies) == 1 else "mixed"
        for f in FIELDS:
            if d["missing_fields"][f] or d["currency"] in ("mixed", "unknown"):
                d[f] = None
        d["daily_pnl_pct_nav"] = (d["daily_pnl"] / nav * 100 if nav and nav > 0 and d["daily_pnl"] is not None
                                  and d["currency"] == nav_currency else None)
        return d

    tickers = []
    for sym, d in per_ticker.items():
        finish(d)
        d.update(iv.get(sym) or {})
        tickers.append(d)
    tickers.sort(key=lambda d: -abs(d["daily_pnl"] or 0))
    expiries = sorted((finish(d) for d in buckets.values()), key=lambda d: (d["expiry"] or "", d["underlying"]))
    return {"by_ticker": tickers, "by_expiry": expiries}


def complete_total(rows, field):
    """Sum of a field, or None when any row is missing it (TM dashboard _complete_total)."""
    vals = [r.get(field) for r in rows]
    return None if any(v is None for v in vals) else sum(vals)


def book_totals(tickers: list[dict]) -> dict:
    """KPI strip: theta, vega, delta $, gamma $ and the +/-1% move including gamma.

    Every total is money, so it exists only when all tickers share one currency
    (no FX conversion; Codex on #13). Otherwise each is missing and
    ``currencies`` lists what was held.
    """
    currencies = sorted({t.get("currency") or "unknown" for t in tickers})
    one = currencies[0] if len(currencies) == 1 and currencies[0] not in ("mixed", "unknown") else None
    rows = tickers if one or not tickers else [{f: None for f in FIELDS}]

    def total(f):
        return complete_total(rows, f)

    theta, vega = total("theta"), total("vega")
    delta, gamma = total("delta_dollars"), total("gamma_dollars")
    both = delta is not None and gamma is not None
    return {"currency": one, "currencies": currencies,
            "theta": theta, "vega": vega, "delta_dollars": delta, "gamma_dollars": gamma,
            "move_up_1pct": delta / 100 + gamma / 200 if both else None,
            "move_down_1pct": -delta / 100 + gamma / 200 if both else None,
            "daily_pnl": total("daily_pnl"), "unrealized_pnl": total("unrealized_pnl"),
            "missing_greeks": sorted(t["underlying"] for t in tickers if t.get("greeks_missing")),
            "estimated": sorted(t["underlying"] for t in tickers if t.get("estimated_greeks")),
            "non_live": sum(t.get("non_live_greeks") or 0 for t in tickers)}
