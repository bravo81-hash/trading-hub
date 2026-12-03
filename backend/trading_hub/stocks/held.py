"""Held positions for the Stocks tab (G7c, "already held" guardrail, roll monitor's real short call).

Replaces PV `scanner/positions.py`'s own TWS session (client 78) and JSON cache: rows come from
the one positions service (C1 `run_cycle`, the same data as `GET /api/positions/held`), already
aliased (MGN / SMSF / Account N), so no account ID ever reaches this tab. Structure detection,
bias and badges are the C1 port of PV's code (`positions/structures.py`).
"""
from __future__ import annotations

from trading_hub.positions import structures
from trading_hub.positions.structures import (  # noqa: F401  (PV names)
    aggregate, badge, bias, compact, detect_structures, public_view,
)

from .timeutil import both_zones


def _captured(res: dict) -> str:
    from datetime import datetime
    at = res.get("captured_at")
    try:
        return both_zones(datetime.fromisoformat(at)) if at else ""
    except (TypeError, ValueError):
        return str(at or "")


def _attach_fills(rows: list[dict], legs: list[dict]) -> None:
    """PV's rows carry `fill` (per-share average price): the roll monitor needs it for 'time value collected'.
    C1's rows_from_legs drops it, so it is copied back here by contract key. Missing stays missing (no key)."""
    fills: dict[tuple, float] = {}
    for leg in legs:
        px = leg.get("avg_price")
        if px is None or (leg.get("secType") or "").upper() not in ("OPT", "FOP"):
            continue
        exp = str(leg.get("expiry") or "")
        if len(exp) == 8 and exp.isdigit():
            exp = f"{exp[:4]}-{exp[4:6]}-{exp[6:]}"
        key = (leg.get("account") or "", str(leg.get("underlying") or "").upper().replace(" ", "-"),
               (leg.get("right") or "")[:1].upper(), float(leg.get("strike") or 0), exp)
        fills[key] = float(px)
    for r in rows:
        if r.get("secType") in ("OPT", "FOP"):
            k = (r.get("account") or "", r["symbol"], r.get("right") or "", float(r.get("strike") or 0), r.get("expiry") or "")
            if k in fills:
                r["fill"] = fills[k]


# from: pv scanner/positions.py:290 (load: live -> cache -> manual held_tickers)
def load(settings: dict, res: dict | None = None) -> dict:
    """{'source', 'saved_at', 'accounts', 'rows', 'agg', 'note'} in PV's shape.

    `res` is the positions service's last cycle (`state.extras["positions"]`). Missing positions are
    reported as missing (source 'none'), never as an empty book that reads as "nothing held".
    """
    if res and res.get("legs") is not None:
        rows = structures.rows_from_legs(res.get("legs") or [])
        _attach_fills(rows, res.get("legs") or [])
        agg = res.get("held") if res.get("held") is not None else aggregate(rows)
        return {"source": "IBKR (positions service, read-only)", "saved_at": _captured(res),
                "accounts": sorted({r["account"] for r in rows if r.get("account")}), "rows": rows, "agg": agg,
                "note": "", "status": "ok"}
    held = [str(t).upper() for t in ((settings.get("positions") or {}).get("held_tickers") or [])]
    rows = [{"symbol": t, "secType": "STK", "right": None, "strike": None, "expiry": None, "qty": 0.0,
             "account": "manual list", "public": "manual list"} for t in held]
    agg = {t: {"ticker": t, "accounts": ["manual list"], "public_accounts": ["manual list"], "structures": [],
               "public_structures": [], "legs": ["listed in settings stocks.positions.held_tickers"],
               "bias": "Long exposure", "multi": False, "shares": 0} for t in held}
    return {"source": "manual" if held else "none", "saved_at": "", "accounts": ["manual list"] if held else [],
            "rows": rows, "agg": agg, "status": "manual" if held else "missing",
            "note": ("Positions not loaded yet (TWS not connected): using stocks.positions.held_tickers." if held else
                     "Positions not loaded yet: connect TWS (read-only) and run Positions → Check now. "
                     "'Already held' badges are missing, not 'none held'.")}
