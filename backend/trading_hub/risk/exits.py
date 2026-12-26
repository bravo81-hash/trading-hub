"""Which open trade each order waiting in TWS would close (C17), and what the trade would have made then. Pure: orders in, matches out."""
from __future__ import annotations

from trading_hub import tickets
from trading_hub.index import conflicts as clash

from .model import MULT, ok
from .plans import COMM_SIDE

STOPS = {"STP", "STP LMT", "TRAIL", "TRAIL LIMIT"}


def _same(a: dict, lg: dict, und: str) -> bool:
    """An order's leg is this leg of the trade: the same class, right, strike and settlement day."""
    root = lg.get("root") or und
    if a.get("strike") is None or not a.get("expiry") or a["right"] != lg["right"] or abs(a["strike"] - lg["strike"]) > 1e-6 or a.get("root") != root:
        return False
    return clash.contract_day(root, a["expiry"]) == clash.contract_day(root, lg["expiry"])


def fit(order: dict, t: dict) -> dict | None:
    """{closes: how much of its most-closed leg goes, 0 to 1, full: every leg of every lot goes and nothing opens, opens}. None: not its order.
    An order for more than the trade holds opens the rest: selling 2 of 1 is a new short, not a full exit."""
    shut, opens = [0.0] * len(t["legs"]), False
    for a in order["legs"]:
        i = next((i for i, lg in enumerate(t["legs"]) if a["qty"] * lg["qty"] < 0 and _same(a, lg, t.get("underlying") or "")), None)
        if i is None:
            opens = True
        else:
            shut[i] += abs(a["qty"]) * order["units"] / abs(t["legs"][i]["qty"])
    opens = opens or max(shut) > 1 + 1e-9
    return {"closes": min(max(shut), 1.0), "full": min(shut) >= 1 - 1e-9 and not opens, "opens": opens} if any(shut) else None


def share(order: dict, trades: list[dict]) -> list[tuple[dict, dict]]:
    """One order over several trades that hold the same contracts: each trade gets its own size's worth, first come first served,
    until the order is used up. Only when the trades together need all of it; otherwise it opens something and nothing is shared."""
    out, left = [], float(order["units"])
    for t in trades:
        need = [abs(lg["qty"]) / abs(a["qty"]) for a in order["legs"] for lg in t["legs"] if a["qty"] * lg["qty"] < 0 and _same(a, lg, t.get("underlying") or "")]
        if len(need) != len(order["legs"]) or left <= 1e-9:
            continue
        use = min(left, max(need))
        if f := fit({**order, "units": use}, t):
            out.append((t, {**f, "units": use}))
            left -= use
    return out if len(out) > 1 and left <= 1e-9 else []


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
    """({trade id: its orders}, the orders that close nothing he holds). An order as large as two trades together is shared between
    them. One that fits either of two trades covers only one: it stands on both, marked, and counts as cover for the first without any."""
    by: dict[str, list[dict]] = {}
    loose, taken = [], set()
    for o in orders:
        hits = [(t, f) for t in trades if t.get("account") == o["account"] and t.get("legs") and (f := fit(o, t))]
        full = [h for h in hits if h[1]["full"]]
        both = [] if full else share(o, [t for t, _f in hits])
        hits = both or full or [h for h in hits if not h[1]["opens"]] or hits
        kind = "stop" if role(o) in ("stop", "condition") else "target"
        mine = next((t["id"] for t, _f in full if (t["id"], kind) not in taken), None) if len(full) > 1 else None
        if mine is not None:
            taken.add((mine, kind))
        for t, f in hits:
            by.setdefault(str(t["id"]), []).append({
                **{k: o[k] for k in ("side", "type", "price", "trigger", "units", "tif", "until", "working", "when")}, **f, "role": role(o), "other": len(full) > 1 and t["id"] != mine,
                "usd": result({**o, "units": f.get("units", o["units"])}, t, o["trigger"] if role(o) == "stop" else o["price"]) if f["full"] else None,
                "also": [str(x.get("name")) for x, _f in hits if x is not t]})
        if not hits:
            loose.append({k: o[k] for k in ("account", "symbol", "side", "type", "price", "units", "tif", "working")})
    return by, loose


def standing(t: dict, at: dict | None, target: float | None) -> dict | None:
    """The order that takes the target and stands in TWS until it fills: {limit: for all of it, + debit / − credit, usd: what the whole trade would then
    have made, legs: turned round, why: no such order gets offered, or None}. None without a target price."""
    if not at:
        return None
    legs = [{**{k: lg.get(k) for k in ("strike", "right", "expiry", "root")}, "qty": -lg["qty"], "mid": lg.get("mid")} for lg in t["legs"]]
    sell = at["side"] == "Sell"
    why = tickets.standing_problem([{"legs": legs}], t.get("spot"))
    if at["px"] <= 0:
        why = "its target leaves nothing to pay, so no order can take it"
    elif ok(t.get("pnl_now")) and ok(target) and t["pnl_now"] >= target:
        why = "it is at its target now: close it instead"
    usd = result({"side": "SELL" if sell else "BUY", "units": at["units"]}, t, at["px"])
    return {"limit": round(at["px"] * at["units"] * (-1 if sell else 1), 2), "usd": usd, "legs": legs, "why": why}


def cover(orders: list[dict]) -> str:
    """both · target · stop · part (closes some of it, or rolls it) · none. Only orders already working at the exchange count."""
    live = [o for o in orders if o["working"] and not o.get("other")]
    have = {("stop" if o["role"] in ("stop", "condition") else "target") for o in live if o["full"]}
    return "both" if len(have) == 2 else next(iter(have)) if have else "part" if live else "none"
