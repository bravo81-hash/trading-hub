"""Which open trade each order waiting in TWS would close (C17), and what the trade would have made then. Pure: orders in, matches out."""
from __future__ import annotations

from datetime import date

from .model import MULT, ok
from .plans import COMM_SIDE

STOPS = {"STP", "STP LMT", "TRAIL", "TRAIL LIMIT"}


def _day(s) -> date | None:
    s = str(s or "").replace("-", "")[:8]
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None


def _same(a: dict, lg: dict, und: str) -> bool:
    """An order's leg is this leg of the trade. ONE lists AM monthlies a day later, so a day either way counts."""
    if a.get("strike") is None or a["right"] != lg["right"] or abs(a["strike"] - lg["strike"]) > 1e-6 or a.get("root") != (lg.get("root") or und):
        return False
    x, y = _day(a["expiry"]), _day(lg["expiry"])
    return bool(x and y) and abs((x - y).days) <= 1


def fit(order: dict, t: dict) -> dict | None:
    """{closes: how much of its most-closed leg goes, 0 to 1, full: every leg of every lot goes and nothing opens, opens}. None: not its order."""
    shut, opens = [0.0] * len(t["legs"]), False
    for a in order["legs"]:
        i = next((i for i, lg in enumerate(t["legs"]) if a["qty"] * lg["qty"] < 0 and _same(a, lg, t.get("underlying") or "")), None)
        if i is None:
            opens = True
        else:
            shut[i] += abs(a["qty"]) * order["units"] / abs(t["legs"][i]["qty"])
    return {"closes": min(max(shut), 1.0), "full": min(shut) >= 1 - 1e-9 and not opens, "opens": opens} if any(shut) else None


def result(order: dict, t: dict, price: float | None) -> float | None:
    """The trade's whole P&L if the order fills in full at `price`, commissions in. Only for an order that closes all of it."""
    if not ok(price) or any(not ok(lg.get("open_price")) for lg in t["legs"]):
        return None
    cash = (price if order["side"] == "SELL" else -price) * order["units"] * MULT
    basis = sum(lg["qty"] * MULT * lg["open_price"] for lg in t["legs"])
    return (t.get("one_pnl") or 0.0) + cash - basis - COMM_SIDE * sum(abs(lg["qty"]) for lg in t["legs"])


def role(order: dict) -> str:
    """target · stop · condition · market"""
    if order["when"]:
        return "condition"
    return "stop" if order["type"] in STOPS else "target" if order["price"] is not None else "market"


def match(orders: list[dict], trades: list[dict]) -> tuple[dict[str, list[dict]], list[dict]]:
    """({trade id: its orders}, the orders that close nothing he holds). An order that fits two trades in one account stands on both, marked."""
    by: dict[str, list[dict]] = {}
    loose = []
    for o in orders:
        hits = [(t, f) for t in trades if t.get("account") == o["account"] and t.get("legs") and (f := fit(o, t))]
        hits = [h for h in hits if h[1]["full"]] or [h for h in hits if not h[1]["opens"]] or hits
        for t, f in hits:
            by.setdefault(str(t["id"]), []).append({
                **{k: o[k] for k in ("side", "type", "price", "trigger", "units", "tif", "until", "working", "when")}, **f, "role": role(o),
                "usd": result(o, t, o["trigger"] if role(o) == "stop" else o["price"]) if f["full"] else None,
                "also": [str(x.get("name")) for x, _f in hits if x is not t]})
        if not hits:
            loose.append({k: o[k] for k in ("account", "symbol", "side", "type", "price", "units", "tif", "working")})
    return by, loose


def cover(orders: list[dict]) -> str:
    """both · target · stop · part (closes some of it, or rolls it) · none. Only orders already working at the exchange count."""
    live = [o for o in orders if o["working"]]
    have = {("stop" if o["role"] in ("stop", "condition") else "target") for o in live if o["full"]}
    return "both" if len(have) == 2 else next(iter(have)) if have else "part" if live else "none"
