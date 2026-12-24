"""Where an open trade stands on each rule of its plan. The verdicts are the ones Manage shows: for an index trade risk/plans.plan_of,
for a stock trade stocks/trade_stand and the stock's own exit line. This file only sorts them onto the plan's rules, and says how
near each one is: `near` runs from 0 (far away) to 1 (reached)."""
from __future__ import annotations

from datetime import date, datetime

from trading_hub.core import clock
from trading_hub.stocks import trade_stand as TS  # noqa: N812

SOON_DAYS, SOON_USD, SOON_PX, SOON_RATIO = 7, 0.75, 0.02, 0.04


def _set(r: dict, state: str, now: str, near: float | None) -> None:
    r["state"], r["now"], r["near"] = state, now, None if near is None else round(min(max(near, 0.0), 1.0), 3)


def _usd(r: dict, pnl: float | None, why: str | None) -> None:
    if r["usd"] is None or not r["usd"]:
        return _set(r, "info", "no number on this one", None)
    if pnl is None or why:
        return _set(r, "missing", why or "no P&L right now", None)
    if r["kind"] == "target" and r["usd"] < 0:
        return _set(r, "info", "no profit exit can be reached", None)
    near = pnl / r["usd"]
    _set(r, "fired" if near >= 1 else "soon" if near >= SOON_USD else "ok", f"{TS.usd(pnl)} now, {TS.usd(r['usd'])} is the line", near)


def _day(r: dict, today: date, entered: date) -> None:
    d = date.fromisoformat(r["date"])
    left, whole = (d - today).days, max((d - entered).days, 1)
    start = date.fromisoformat(r["start"]) if r.get("start") else None
    state = "fired" if left <= 0 else "soon" if left <= SOON_DAYS or (start and today >= start) else "ok"
    _set(r, state, "today" if left == 0 else f"{-left} days ago" if left < 0 else f"in {left} day{'s' if left != 1 else ''}", 1 - left / whole)


def _close(r: dict, close: dict | None, today: datetime, below: bool | None = None) -> None:
    c = (close or {}).get("price")
    if c is None or r["price"] is None:
        return _set(r, "missing", "no daily close to check it with", None)
    gap = c / r["price"] - 1
    fired = gap < 0 if below is None else below
    _set(r, "fired" if fired else "soon" if gap < SOON_PX else "ok", f"closed at {c:,.0f} on {TS.day_text(close['date'])}, {abs(100 * gap):.1f}% {'below' if gap < 0 else 'above'}", 1 - gap / 0.15)


def index(plan: dict, p: dict | None, t: dict, now: datetime) -> None:
    """`p`: plan_of's answer for this trade, None when no card applies."""
    today, entered, pnl = clock.us_date(now), date.fromisoformat(plan["entered"]), t.get("pnl_now")
    marks = p["why"] if p and p.get("act") == "marks" else t.get("unpriced_why") if not t.get("priced") else None
    iv = (t.get("ivts_close") or {})
    for r in [*plan["manage"], *plan["exits"]]:
        if r["kind"] in ("target", "stop", "decide"):
            _usd(r, pnl, marks)
            if r["kind"] == "stop" and r["ratio"] and r["state"] == "fired" and iv.get("value") is not None and iv["value"] < r["ratio"]:
                r["state"] = "soon"
                r["now"] += f"; VIX/VIX3M closed at {iv['value']:.2f}, so it does not count yet"
        elif r["kind"] == "close":
            _close(r, t.get("index_close"), now)
        elif r["kind"] == "market":
            v = iv.get("value")
            if v is None:
                _set(r, "missing", "no VIX and VIX3M close to check it with", None)
            else:
                _set(r, "fired" if v >= r["ratio"] else "soon" if v >= r["ratio"] - SOON_RATIO else "ok", f"{v:.2f} at the last close", (v - 0.75) / (r["ratio"] - 0.75))
        elif r["date"]:
            _day(r, today, entered)
        elif r["kind"] == "pace" and p and "slow" in str(p.get("label")).lower():
            _set(r, "fired" if p["act"] == "close" else "soon", str(p.get("why") or ""), None)
        elif r["kind"] == "adjust" and p:
            a = p.get("adj") or {}
            _set(r, {"no": "ok", "?": "missing"}.get(a.get("ok"), "soon"), a.get("why") or "", None)
        else:
            _set(r, "info", "", None)


def stock(plan: dict, stand: dict, status: str | None, line: dict | None, now: datetime) -> None:
    """`stand`: trade_stand.stand for this trade; `status`, `line`: the stock's own exit line (exits.held_plan)."""
    today, entered = clock.us_date(now), date.fromisoformat(plan["entered"])
    by = {c["id"]: c for c in stand["checks"]}
    why = stand.get("why") or stand.get("old")
    ids = {"target": ("profit", "campaign"), "stop": ("stop", "campaign"), "close": ("strike",), "time": ("time",), "roll": ("roll",)}
    for r in [*plan["manage"], *plan["exits"]]:
        c = next((by[i] for i in ids.get(r["kind"], ()) if i in by), None)
        if r["kind"] in ("target", "stop"):
            _usd(r, stand.get("pnl"), why)
            if c and c["state"] != "ok" and r["state"] in ("ok", "soon", "fired") and c["id"] != "campaign":
                r["state"], r["now"] = c["state"], c["text"]
        elif r["kind"] == "chart":
            px = (line or {}).get("close")
            gap = None if px is None else px / r["price"] - 1
            state = {"act": "fired", "review": "soon", "hold": "ok"}.get(status or "", "missing")
            _set(r, "soon" if state == "ok" and gap is not None and gap < SOON_PX else state, (line or {}).get("label") or "the stock's exit line can't be read", None if gap is None else 1 - gap / 0.15)
        elif r["date"]:
            _day(r, today, entered)
            if c:
                r["state"], r["now"], r["basis"] = c["state"], c["text"], c["basis"]
        elif c:
            gap = None if not (line or {}).get("close") or not r["price"] else line["close"] / r["price"] - 1
            _set(r, c["state"], c["text"], None if gap is None else 1 - gap / 0.15)
            r["basis"] = c["basis"]
        else:
            _set(r, "info", "", None)


DUE = {"target": "Take profit", "stop": "Stop", "close": "Exit", "market": "Exit", "chart": "Exit", "time": "Time is up", "roll": "Roll", "decide": "Decide", "event": "Event", "pace": "Too slow: close"}


def coming(plan: dict) -> dict | None:
    """The next dated thing to do: {date, days, label, kind}. A rule already reached means today, the ways out first. An expiry only
    counts when nothing comes before it."""
    today = date.fromisoformat(plan["today"])
    if due := next((r for r in [*plan["exits"], *plan["manage"]] if r.get("state") == "fired" and r["kind"] in DUE), None):
        return {"date": plan["today"], "days": 0, "label": DUE[due["kind"]], "kind": due["kind"]}
    todo = [m for m in plan["marks"] if m["kind"] in ("time", "roll", "event", "expiry") and m["date"] >= plan["today"]]
    if not todo:
        return None
    m = todo[0]
    return {**{k: m[k] for k in ("date", "label", "kind")}, "days": (date.fromisoformat(m["date"]) - today).days}
