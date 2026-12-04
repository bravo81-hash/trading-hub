"""J2: "orders and alerts to have in TWS" as plain text to read and type by hand. Nothing here builds, stages or
sends anything: the text comes from each open trade's plan (risk/plans.py), so it always matches the
Trade plan (`close_at` and `at`). Ported from OD web/actions.js:229 (orders) and risk.js (orderTxt).
"""
from __future__ import annotations

from datetime import datetime

from trading_hub.risk.model import ok


def _lv(x) -> str:
    return f"{x:,.0f}"


def _alert(underlying: str, level: dict | None, label: str) -> str | None:
    """One alert line: the index level below (or above) which the trade reaches the plan's line, if the move came today."""
    if not level:
        return None
    if level.get("past"):
        return f"{label}: already past"
    parts = []
    if ok(level.get("dn")):
        parts.append(f"ALERT {underlying} ≤ {_lv(level['dn'])}")
    if ok(level.get("up")):
        parts.append(f"ALERT {underlying} ≥ {_lv(level['up'])}")
    return f"{' · '.join(parts)} → \"{label}\"" if parts else None


def lines(row: dict) -> dict:
    """Text for one plan row from /api/risk/plans: {trade, order, alerts}. Missing parts stay missing (None)."""
    q, u = row["plan"], row.get("underlying") or ""
    o = q.get("close_at")
    order = None
    if o:
        order = (f"{u} {o['ratio']}\n{o['side'].upper()} {o['units']} LMT {o['px']:.2f} GTC"
                 + (f"  (now {o['now']:.2f} at mid)" if ok(o.get("now")) else ""))
    at = q.get("at") or {}
    name = row.get("name") or row.get("id") or ""
    alerts = [a for a in (_alert(u, at.get("decide"), f"{name} decide line"), _alert(u, at.get("stop"), f"{name} stop")) if a]
    return {"key": row.get("key"), "trade": name, "account": row.get("account"), "underlying": u, "order": order,
            "entered": row.get("entered"), "dit": row.get("dit"), "alerts": alerts, "action": q.get("label") or q.get("act")}


def payload(plan_rows: list[dict], unpriced: list[dict], now: datetime) -> dict:
    rows = [lines(r) for r in plan_rows if (r.get("plan") or {}).get("close_at") or (r.get("plan") or {}).get("at")]
    return {"rows": sorted(rows, key=lambda r: (r["underlying"], r["trade"] or "")), "unpriced": unpriced, "as_of": now.isoformat(),
            "note": "Read-only text to type in TWS. Target orders are valid until you adjust the trade; re-enter after any "
                    "adjustment. Alert levels assume the move happens today with IVs unchanged."}
