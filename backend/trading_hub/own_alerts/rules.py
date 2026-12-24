"""An alert's conditions: what he may ask for, and whether each one is true now. Plain sums, no database and no TWS here.

Every condition has to be true together, and stay true for `hold` minutes. "Stay true" is counted between readings: prices come once a
minute, a trade's P&L and delta every five, so an alert on those needs two readings in a row that agree. A price that is missing or old
answers nothing: it neither starts nor ends the count, and after LOST the count starts again."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from trading_hub.core import clock

KINDS = ("price", "pnl", "delta", "leg", "dte", "date", "time")
LIVE = ("price", "pnl", "delta", "leg")            # judged on market readings, so only in the US session
OPS = ("above", "below")
MOST, HOLD_MOST = 6, 60
LOST = timedelta(minutes=12)
TOP = {"price": 1_000_000, "pnl": 10_000_000, "delta": 1_000_000, "leg": 100, "dte": 2000}


class BadAlert(ValueError):
    """Something he typed that can't be a condition; the message says why."""


def _leg(x) -> dict:
    try:
        out = {"expiry": date.fromisoformat(str(x["expiry"])).isoformat(), "strike": float(x["strike"]), "right": str(x["right"]).upper()[:1]}
    except (KeyError, TypeError, ValueError):
        raise BadAlert("Pick the option whose delta to follow") from None
    if out["right"] not in ("C", "P") or not math.isfinite(out["strike"]) or out["strike"] <= 0:
        raise BadAlert("Pick the option whose delta to follow")
    return out


def _number(c: dict, kind: str) -> float:
    v = c.get("value")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > TOP[kind]:
        raise BadAlert({"price": "Type a price", "pnl": "Type a P&L in dollars", "delta": "Type a delta", "leg": "An option's delta is between 0 and 100", "dte": "Type a number of days"}[kind])
    if (kind == "price" and v <= 0) or (kind in ("leg", "dte") and v < 0) or (kind == "dte" and v != int(v)):
        raise BadAlert({"price": "A price is above 0", "leg": "An option's delta is between 0 and 100", "dte": "Days left is a whole number, 0 or more"}[kind])
    return float(v)


def clean(raw, held: bool) -> list[dict]:
    """His conditions, checked. `held`: on a trade he holds; without one only a price, a date and a time can be followed."""
    if not isinstance(raw, list) or not raw:
        raise BadAlert("Add at least one condition")
    if len(raw) > MOST:
        raise BadAlert(f"At most {MOST} conditions")
    out = []
    for c in raw:
        kind = c.get("kind") if isinstance(c, dict) else None
        if kind not in KINDS:
            raise BadAlert("Unknown condition")
        if not held and kind in ("pnl", "delta", "leg", "dte"):
            raise BadAlert("P&L, delta and days left need a trade you hold")
        if kind == "date":
            try:
                out.append({"kind": kind, "value": date.fromisoformat(str(c.get("value"))).isoformat()})
            except ValueError:
                raise BadAlert("Pick a date") from None
        elif kind == "time":
            try:
                out.append({"kind": kind, "value": datetime.strptime(str(c.get("value")), "%H:%M").strftime("%H:%M")})  # noqa: DTZ007 - a time of day in New York
            except ValueError:
                raise BadAlert("A time looks like 15:30") from None
        elif kind == "dte":
            out.append({"kind": kind, "op": "below", "value": _number(c, kind)})
        else:
            if c.get("op") not in OPS:
                raise BadAlert("Say above or below")
            out.append({"kind": kind, "op": c["op"], "value": _number(c, kind), **({"leg": _leg(c.get("leg"))} if kind == "leg" else {})})
    if len({(c["kind"], c.get("op"), str(c.get("leg"))) for c in out}) < len(out):
        raise BadAlert("The same condition is in the list twice")
    return out


def _n(v: float, d: int = 0) -> str:
    return f"{v:,.{d}f}".rstrip("0").rstrip(".") if d else f"{v:,.0f}"


def usd(v: float) -> str:
    return f"{'−' if v < 0 else '+'}${abs(v):,.0f}"


def _shown(kind: str, v) -> str:
    if kind == "price":
        return _n(v, 2)
    if kind == "pnl":
        return usd(v)
    return f"{_n(v, 1)}".replace("-", "−")


def leg_words(x: dict) -> str:
    d = date.fromisoformat(x["expiry"])
    return f"{d.day} {d:%b} {x['strike']:g}{x['right']}"


def words(c: dict, symbol: str) -> str:
    """One condition as he would say it."""
    k, v = c["kind"], c["value"]
    if k == "date":
        d = date.fromisoformat(v)
        return f"it is {d:%a} {d.day} {d:%b} or later"
    if k == "time":
        return f"it is {v} or later in New York"
    if k == "dte":
        return f"{v:g} day{'s' if v != 1 else ''} or fewer to expiry"
    who = {"price": symbol, "pnl": "P&L", "delta": "the trade's delta", "leg": f"the delta of the {leg_words(c['leg'])}" if k == "leg" else ""}[k]
    return f"{who} is {c['op']} {_shown(k, v)}"


def sentence(clauses: list[dict], symbol: str) -> str:
    s = " and ".join(words(c, symbol) for c in clauses)
    return s[:1].upper() + s[1:]


def key_of(c: dict) -> str:
    return "leg:{expiry}:{strike:g}:{right}".format(**c["leg"]) if c["kind"] == "leg" else c["kind"]


def judge(c: dict, vals: dict, now: datetime) -> dict:
    """{state: yes / no / missing, now, text, at}: one condition now. `vals`: {key_of: {v, at, why}}, `at` when that value was read."""
    now = clock.now_et(now)
    k = c["kind"]
    if k == "date":
        left = (date.fromisoformat(c["value"]) - clock.us_date(now)).days
        return {"state": "yes" if left <= 0 else "no", "now": left, "at": None, "text": "today" if left == 0 else f"{-left} days ago" if left < 0 else f"in {left} day{'s' if left != 1 else ''}"}
    if k == "time":
        return {"state": "yes" if now.strftime("%H:%M") >= c["value"] else "no", "now": now.strftime("%H:%M"), "at": None, "text": f"{now:%H:%M} now"}
    got = vals.get(key_of(c)) or {}
    v = got.get("v")
    if v is None:
        return {"state": "missing", "now": None, "at": None, "text": got.get("why") or "not known right now"}
    yes = v <= c["value"] if k == "dte" else v > c["value"] if c["op"] == "above" else v < c["value"]
    return {"state": "yes" if yes else "no", "now": round(v, 4), "at": None if k == "dte" else got.get("at"), "text": f"{v:g} now" if k == "dte" else f"{_shown(k, v)} now"}


def step(clauses: list[dict], judged: list[dict], hold: int, since: datetime | None, seen: datetime | None, now: datetime) -> dict:
    """{since, seen, met}: the count after this look. `since`: the reading at which everything was first true, `seen`: the newest one."""
    states = [j["state"] for j in judged]
    if "no" in states:
        return {"since": None, "seen": None, "met": False}
    if "missing" in states:
        return {"since": None, "seen": None, "met": False} if seen and now - seen > LOST else {"since": since, "seen": seen, "met": False}
    reads = [datetime.fromisoformat(j["at"]) for c, j in zip(clauses, judged) if c["kind"] in LIVE and j["at"]]
    if not reads:                       # only a date, a time or days left: nothing that could flicker
        return {"since": now, "seen": now, "met": True}
    at = min(reads)                     # as old as the oldest reading behind it
    if since is None or (seen and at - seen > LOST):
        since = at
    return {"since": since, "seen": at, "met": at - since >= timedelta(minutes=hold)}
