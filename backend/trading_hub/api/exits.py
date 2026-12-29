"""Exit orders (24 Dec 2026, C17): which open trades have a closing order waiting in TWS, and where it would leave them. Read only."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter

from trading_hub import state
from trading_hub.api import manage as MG  # noqa: N812
from trading_hub.core import clock
from trading_hub.risk import exits, plans
from trading_hub.risk import model as M  # noqa: N812
from trading_hub.stocks import service as SV  # noqa: N812
from trading_hub.tradeplan import service

router = APIRouter(prefix="/api/exits", tags=["exits"])
MAX_AGE = timedelta(minutes=10)            # in the session the orders are read every half minute


def waiting(st, data: dict) -> dict:
    """{status, orders, why, read_at, old}: TWS's open orders as last read with the positions."""
    if data.get("demo"):
        return {"status": "ok", "orders": data.get("orders") or [], "why": None, "read_at": data.get("as_of"), "old": False}
    pos = st.extras.get("positions") or {}
    got = pos.get("orders") or {"status": "missing", "why": "TWS's orders have not been read yet", "orders": []}
    at = pos.get("captured_at")
    return {"status": got["status"], "orders": got.get("orders") or [], "why": got.get("why"), "read_at": at, "old": bool(clock.reading_old(at, MAX_AGE))}


@router.get("")
def get_exits() -> dict:
    """Every open trade: its P&L between stop and target, the orders waiting to close it, and the one to type when there is none."""
    st = state.get()
    data = MG._data(st)
    if not data:
        return {"status": "missing", "why": "no option prices yet: connect TWS and refresh", "trades": []}
    w = waiting(st, data)
    by, loose = exits.match(w["orders"], data["trades"])
    reads, raw, rows = service._Reads(st, data), {str(t.get("id")): t for t in data["trades"]}, []
    for r in MG.rows_of(st, data):
        tid = str(r["id"])
        rows.append({**{k: r.get(k) for k in ("id", "name", "account", "underlying", "strategy", "shape", "expiry", "expiries", "dte", "pnl", "why_no_pnl", "do")},
                     **_lines(reads, raw[tid]), "orders": by.get(tid, []), "cover": exits.cover(by.get(tid, [])) if w["status"] == "ok" else None})
    return SV.jsonable({"status": "ok", "trades": rows, "loose": loose, "read": {k: v for k, v in w.items() if k != "orders"},
                        "as_of": data.get("as_of"), "demo": bool(data.get("demo"))})


def _lines(reads, t: dict) -> dict:
    """The plan's target and stop in dollars, and the closing order that would take the target."""
    out = {"target": None, "stop": None, "max_loss": None, "order": None, "stand": None}
    try:
        p = service.of_trade(reads, t, False)
    except (KeyError, TypeError, ValueError):
        return out
    rule = {x["id"]: x for x in p["exits"]}
    out |= {"target": (rule.get("target") or {}).get("usd"), "stop": (rule.get("stop") or {}).get("usd"), "max_loss": p.get("max_loss")}
    q = M.prep(t, reads.now)
    if M.ok(out["target"]) and q["priced"] and M.ok(q.get("margin")) and q["margin"] > 0:
        out["order"] = plans.close_at(q, 100 * out["target"] / q["margin"])
        out["stand"] = exits.standing(q, out["order"], out["target"])
    return out
