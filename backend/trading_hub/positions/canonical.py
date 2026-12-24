# Ported from TWS Matcher canonical_engine.py (A1, A2). Connection handling now lives in
# trading_hub.core.tws (one read-only client); this module only normalises what it returns.
"""Canonical IBKR positions and today's fills (A1, A2): IBKR is the source of truth.

Normalises positions to one leg schema across all accounts and replays IBKR's execution
corrections. avg_price is IBKR avgCost / multiplier (premium per share), comparable with
ONE; avgCost may include commission, so diffs use a small tolerance. fills_today[].price
is the clean per-share fill.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from trading_hub.core.tws import answer


def _f(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _pretty_expiry(exp: str | None) -> str:
    if exp and len(exp) == 8:
        return f"{exp[:4]}-{exp[4:6]}-{exp[6:]}"
    return exp or "?"


def normalize_position(p: Any) -> dict:
    c = p.contract
    mult = _f(c.multiplier, 1.0) or 1.0
    avg_cost = _f(p.avgCost)                      # IBKR: per-contract incl. multiplier (options)
    px_per_share = avg_cost / mult if mult else avg_cost
    return {
        "account": p.account,
        "conId": c.conId,
        "secType": c.secType,
        "underlying": c.symbol,
        "tradingClass": c.tradingClass or c.symbol,   # SPX vs SPXW matters
        "expiry": c.lastTradeDateOrContractMonth or None,
        "strike": _f(c.strike) if c.strike else None,
        "right": c.right or None,                     # 'C' / 'P'
        "multiplier": mult,
        "qty": _f(p.position),                        # signed: negative = short
        "avg_price": round(px_per_share, 4),          # per-share (compare vs ONE/OptionStrat)
        "avg_cost_raw": round(avg_cost, 2),           # IBKR raw (incl. multiplier)
        "localSymbol": c.localSymbol or None,
        "currency": c.currency,
        "exchange": c.exchange or c.primaryExchange or None,
    }


# ---------------------------------------------------------------- exec times
# TWS normally stamps execution times with a zone ("20261007 14:59:57
# US/Central"). A client that connects while TWS is still starting up can get
# bare UTC wall-clock times instead, which ib_async reads as *system local*
# time -- every fill then lands 11 hours early in Sydney. ib_async's decoder
# uses this parser for execution times only, so counting unlabelled results
# there flags a session whose fill times cannot be trusted.
_unlabelled_exec_times = [0]


def _install_exec_time_guard():
    try:
        import ib_async.decoder as decoder
    except ImportError:          # ib_async is optional (tests, demo mode)
        return
    parse = decoder.parseIBDatetime
    if getattr(parse, "_tws_matcher_guard", False):
        return

    def guarded(s):
        t = parse(s)
        if isinstance(t, datetime) and t.tzinfo is None:
            _unlabelled_exec_times[0] += 1
        return t

    guarded._tws_matcher_guard = True
    decoder.parseIBDatetime = guarded


_install_exec_time_guard()


def take_unlabelled_exec_time_count() -> int:
    """Unlabelled execution times seen since the last call (then resets)."""
    n, _unlabelled_exec_times[0] = _unlabelled_exec_times[0], 0
    return n


def _correction_parts(exec_id):
    """'0000f711.6cd1e4d8.02.01' -> ('0000f711.6cd1e4d8.02', 1), else None."""
    base, _, version = str(exec_id or "").strip().rpartition(".")
    return (base, int(version)) if base and version.isdigit() else None


def apply_execution_corrections(fills: list[dict]):
    """Return ``(effective_fills, cancelled_fills)``.

    IBKR reports a correction as a new execution whose execId keeps the
    prefix and increments the last segment (``...02.01`` -> ``...02.02``).
    The latest version replaces every earlier one; a correction to 0 shares
    means the execution was cancelled (busted) and never changed a position.
    Treating the original and its correction as two separate trades books a
    cancelled trade as real -- into reconciliation and into ONE import files.
    ``cancelled_fills`` holds the original executions that were cancelled.
    """
    latest, versions = {}, defaultdict(list)
    for fill in fills or []:
        parts = _correction_parts(fill.get("execId"))
        if not parts:
            continue
        key = (str(fill.get("account") or ""), parts[0])
        versions[key].append((parts[1], fill))
        if key not in latest or parts[1] > latest[key][0]:
            latest[key] = (parts[1], fill)
    effective, cancelled = [], []
    for fill in fills or []:
        parts = _correction_parts(fill.get("execId"))
        if not parts:
            effective.append(fill)
            continue
        key = (str(fill.get("account") or ""), parts[0])
        version, final = latest[key]
        if parts[1] != version:
            continue                      # superseded by a later correction
        if abs(float(final.get("shares") or 0)) > 1e-9:
            effective.append(fill)
        else:
            originals = [f for v, f in sorted(versions[key], key=lambda x: x[0])
                         if abs(float(f.get("shares") or 0)) > 1e-9]
            cancelled.append({**(originals[0] if originals else final),
                              "cancelled_at": final.get("time"),
                              "correction_execId": final.get("execId")})
    return effective, cancelled


def fills_to_dicts(fills: list) -> list[dict]:
    """ib_async Fill objects (from reqExecutions and the fills() cache) -> fill dicts."""
    out: list[dict] = []

    # reqExecutions() also updates the local cache, so the lists usually
    # overlap. Preserve one copy of each broker execution.
    unique = {}
    for fill in fills:
        e = fill.execution
        exec_id = str(getattr(e, "execId", "") or "")
        key = ((str(getattr(e, "acctNumber", "") or ""), exec_id)
               if exec_id else repr((
            getattr(e, "acctNumber", None), getattr(e, "time", None),
            getattr(e, "orderId", None), getattr(e, "side", None),
            getattr(e, "shares", None), getattr(e, "price", None),
            getattr(fill.contract, "conId", None),
        )))
        unique[key] = fill

    for fill in unique.values():
        c, e = fill.contract, fill.execution
        cr = getattr(fill, "commissionReport", None)
        # BUG-15: ib_async attaches an empty CommissionReport (commission 0.0, no
        # execId) until IBKR's report arrives. TM read that as a real $0.
        reported = cr is not None and getattr(cr, "execId", "")
        commission = _f(getattr(cr, "commission", None)) if reported else None
        out.append({
            "account": getattr(e, "acctNumber", None),
            "conId": c.conId,
            "time": str(getattr(e, "time", "")),
            "secType": c.secType,
            "underlying": c.symbol,
            "tradingClass": c.tradingClass or c.symbol,
            "expiry": c.lastTradeDateOrContractMonth or None,
            "strike": _f(c.strike) if c.strike else None,
            "right": c.right or None,
            "multiplier": _f(c.multiplier, 1.0) or 1.0,
            "currency": c.currency,
            "localSymbol": c.localSymbol or None,
            "exchange": c.exchange or c.primaryExchange or None,
            "side": getattr(e, "side", None),         # BOT / SLD
            "shares": _f(getattr(e, "shares", 0)),
            "price": _f(getattr(e, "price", 0)),      # clean per-share fill price
            "commission": commission,                 # signed; None until report arrives
            "commission_currency": getattr(cr, "currency", None) if cr else None,
            "execId": getattr(e, "execId", None),
            "orderId": getattr(e, "orderId", None),
            "permId": getattr(e, "permId", None),
        })
    return out


def leg_label(d: dict) -> str:
    if d.get("right"):
        strike = d.get("strike")
        strike_s = f"{strike:g}" if strike is not None else "?"
        return f'{d["tradingClass"]} {_pretty_expiry(d["expiry"])} {strike_s}{d["right"]}'
    return f'{d["underlying"]} ({d.get("secType", "")})'.strip()


async def build_snapshot(ib: Any, now: datetime | None = None) -> dict:
    """Capture the canonical IBKR snapshot from the connected read-only IB.

    from: TM canonical_engine.py build_snapshot / collect_fills. Executions are
    re-requested every cycle: the local cache alone can be incomplete after a
    reconnect, especially for FA allocations. A failed request is recorded in
    `errors` instead of being swallowed (BUG-12), so the page can say the fill
    list may be short.
    """
    errors = []
    accounts = list(ib.managedAccounts() or [])
    positions = await answer(ib.reqPositionsAsync(), "positions")
    legs = [normalize_position(p) for p in positions]
    raw = []
    try:
        raw.extend(await answer(ib.reqExecutionsAsync(), "today's fills") or [])
    except Exception as exc:  # noqa: BLE001
        errors.append(f"reqExecutions failed: {exc}")
    raw.extend(ib.fills() or [])
    fills, cancelled = apply_execution_corrections(fills_to_dicts(raw))
    return {
        "captured_at": (now or datetime.now(timezone.utc)).isoformat(),
        "source": "IBKR/TWS",
        "managed_accounts": accounts,
        "legs": legs,
        "fills_today": fills,
        "cancelled_fills": cancelled,
        "unlabelled_exec_times": take_unlabelled_exec_time_count(),
        "errors": errors,
    }
