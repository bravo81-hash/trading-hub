"""The orders waiting in TWS, read only (24 Dec 2026, C17): what each one would close, and at what price.

`reqAllOpenOrders` answers with the orders of every program and the ones typed into TWS by hand. An order he staged but hasn't transmitted
is not in it: TWS doesn't show those to other programs. Nothing here builds, changes or cancels an order.
"""
from __future__ import annotations

import asyncio
import math
from datetime import datetime
from typing import Any

TIMEOUT_S = 8.0
GONE = {"Filled", "Cancelled", "ApiCancelled", "PendingCancel"}
WORKING = {"Submitted", "PreSubmitted"}
STOPS = {"STP", "STP LMT", "TRAIL", "TRAIL LIMIT"}
UNSET = 1e100                    # ib_async's "no value" is the largest float


async def read(ib: Any, legs: list[dict], alias) -> dict:
    """{status, orders} or {status: "failed", why}. `legs`: the raw position legs of the same cycle, to name the contracts of a combo."""
    try:
        trades = await asyncio.wait_for(ib.reqAllOpenOrdersAsync(), TIMEOUT_S)
    except (TimeoutError, asyncio.TimeoutError):
        return {"status": "failed", "why": "TWS did not answer with its open orders", "orders": []}
    except Exception as exc:  # noqa: BLE001  said on the page, never read as "no orders"
        return {"status": "failed", "why": f"open orders unreadable: {exc}"[:160], "orders": []}
    known = {x["conId"]: x for x in legs if x.get("conId")}
    out = [o for o in (_order(t, known, alias) for t in trades or []) if o]
    return {"status": "ok", "orders": out}


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and abs(v) < UNSET else None


def _order(trade, known: dict, alias) -> dict | None:
    c, o, st = trade.contract, trade.order, trade.orderStatus
    status = str(getattr(st, "status", "") or "")
    total, done = _num(getattr(o, "totalQuantity", 0)) or 0.0, _num(getattr(st, "filled", 0)) or 0.0
    left = _num(getattr(st, "remaining", None)) or max(total - done, 0.0)
    if status in GONE or left <= 0:
        return None
    side = 1 if str(o.action).upper() == "BUY" else -1
    if c.secType == "BAG":
        parts = [(int(x.conId), side * (1 if str(x.action).upper() == "BUY" else -1) * int(x.ratio)) for x in getattr(c, "comboLegs", None) or []]
    else:
        parts = [(int(c.conId or 0), side)]
    legs = [_leg(known.get(cid), q, c if c.secType != "BAG" else None) for cid, q in parts]
    kind = str(getattr(o, "orderType", "") or "").upper()
    price = _num(getattr(o, "lmtPrice", None)) if "LMT" in kind or "LIMIT" in kind or kind == "REL" else None
    trigger = _num(getattr(o, "trailStopPrice", None)) if kind.startswith("TRAIL") else _num(getattr(o, "auxPrice", None)) if kind in STOPS else None
    ref = str(getattr(o, "orderRef", "") or "")
    return {"ref": ref if ref.startswith("hub-") else None, "account": alias(getattr(o, "account", "")), "symbol": c.symbol, "secType": c.secType, "side": "BUY" if side > 0 else "SELL", "type": kind,
            "price": price, "trigger": trigger, "units": left, "filled": done, "tif": str(getattr(o, "tif", "") or "DAY").upper(),
            "until": str(getattr(o, "goodTillDate", "") or "") or None, "working": status in WORKING, "status": status,
            "when": [w for w in (_condition(x) for x in getattr(o, "conditions", None) or []) if w], "legs": legs}


def _leg(p: dict | None, qty: int, c=None) -> dict:
    """One leg by name. A contract in no position and inside a combo has only a number: it opens something, so it stays unnamed."""
    if p is None and (c is None or c.secType != "OPT"):
        return {"qty": qty, "root": getattr(c, "symbol", None), "expiry": None, "strike": None, "right": None}
    if p is None:
        return {"qty": qty, "root": c.tradingClass or c.symbol, "expiry": c.lastTradeDateOrContractMonth, "strike": float(c.strike), "right": str(c.right)[:1]}
    return {"qty": qty, "root": p.get("tradingClass") or p.get("underlying"), "expiry": p.get("expiry"), "strike": p.get("strike"), "right": (p.get("right") or None) and p["right"][:1]}


def _condition(x) -> str | None:
    way = "at or above" if getattr(x, "isMore", True) else "at or below"
    kind = getattr(x, "condType", None)
    if kind == 1:
        return f"price {way} {x.price:,g}"
    if kind == 3:
        return f"{'after' if x.isMore else 'before'} {_when(x.time)}"
    if kind == 7:
        return f"change {way} {x.changePercent:g}%"
    return "a condition set in TWS" if kind else None


def _when(s: str) -> str:
    try:
        return datetime.strptime(str(s)[:17].replace("-", " "), "%Y%m%d %H:%M:%S").strftime("%d %b %H:%M").lstrip("0")
    except ValueError:
        return str(s)
