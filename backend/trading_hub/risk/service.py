"""One risk cycle: positions, Greeks, IV, balances, P&L per leg, rollups per account.

# from: TWS Matcher market_metrics.collect_all (risk part; the daily P&L report
# and FX are C2 part 2). Account IDs stay in here: results are keyed by the
# aliases from settings ``accounts``.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from trading_hub.core import clock
from trading_hub.core.tws import answer
from trading_hub.positions.service import Aliases

from . import feed, metrics

SCOPE = "Open options in each account. Stock and ETF holdings and fully closed positions are not in the risk book."


def config(settings: dict) -> dict:
    r = dict(settings.get("risk") or {})
    return {"expiry_window_days": int(r.get("expiry_window_days") or 7)}


def _account_view(held, pnl, greeks, iv, values: dict | None, missing: bool, as_of, alias, window) -> dict:
    values = values or {}
    agg = metrics.aggregate(held, pnl, greeks, iv, nav=values.get("NetLiquidation"),
                            nav_currency=values.get("currency"))
    return {"balances": values or None, "balances_missing": missing,
            "nav": values.get("NetLiquidation"), "nav_currency": values.get("currency"),
            "radar": metrics.assess_expiry_risk(held, greeks, window, as_of, alias),
            "totals": metrics.book_totals(agg["by_ticker"]), **agg}


async def run_cycle(ib: Any, settings: dict, iv_cache: metrics.IvCache | None = None,
                    now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    as_of = clock.us_date(now)
    cfg = config(settings)
    positions = list(await answer(ib.reqPositionsAsync(), "positions"))
    known = list(ib.managedAccounts() or []) + [p.account for p in positions]
    alias = Aliases(settings.get("accounts"), known)
    ids = sorted({a for a in known if a})

    greeks = await metrics.greeks(ib, positions, as_of)
    unders = {p.contract.symbol for p in positions if p.contract.secType == "OPT" and p.contract.symbol}
    iv = await metrics.iv_stats(ib, unders, iv_cache, now)
    values = list(ib.accountValues())
    balances = metrics.account_values(values, set(ids))
    opts = [p for p in positions if p.contract.secType == "OPT" and p.position]
    held = [p for p in positions if p.contract.secType in ("STK", "FUT") and p.position]
    other = [p for p in positions if p.contract.secType not in ("OPT", "STK", "FUT", "CASH") and p.position]      # options on futures, bonds, funds: named as not counted
    pnl = await metrics.position_pnl(ib, opts + held)

    per_account = {}
    for a in ids:
        own = [p for p in positions if p.account == a]
        per_account[alias(a)] = _account_view(own, pnl, greeks, iv, balances.get(a), a not in balances,
                                              as_of, alias, cfg["expiry_window_days"])

    currencies = {d.get("currency") for d in balances.values()}
    nav_currency = next(iter(currencies)) if len(currencies) == 1 else None
    missing = [alias(a) for a in ids if a not in balances]
    nav = (sum(d["NetLiquidation"] for d in balances.values())
           if nav_currency and not missing and all(d.get("NetLiquidation") is not None for d in balances.values())
           else None)
    book = _account_view(positions, pnl, greeks, iv, None, False, as_of, alias, cfg["expiry_window_days"])
    book.update(nav=nav, nav_currency=nav_currency, balances=None)
    worst = min((d.get("headroom_pct") for d in balances.values() if d.get("headroom_pct") is not None), default=None)
    return {
        "captured_at": now.isoformat(), "trade_date": as_of.isoformat(), "scope": SCOPE,
        "accounts": [alias(a) for a in ids], "missing_accounts": missing,
        "worst_headroom_pct": worst, "iv": iv, "book": book, "per_account": per_account,
        # private (never sent to the page): what risk/feed.py prices ONE's trades with
        "_feed": {"marks": feed.ibkr_marks(opts, greeks, pnl, alias), "held": feed.shares(held + other, pnl, alias), "balances": {alias(a): v for a, v in balances.items()},
                  "usd_rates": {alias(a): r for a, r in feed.usd_rates(values).items()}},
    }


def public(result: dict | None) -> dict | None:
    return None if result is None else {k: v for k, v in result.items() if not k.startswith("_")}
