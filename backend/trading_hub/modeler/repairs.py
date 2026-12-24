"""Ideas for a stock trade he already holds (24 Dec 2026): the changes worth comparing, built from the real chain.

From the two video pages he sent, minus what doesn't hold up there: their graphs counted the income of future short calls as already
earned. Here an idea is only the legs traded today; the Modeler prices them and draws the trade before and after at one moment.
None of these is tested. An index trade gets no reshaping: its card says to close it, or roll the whole trade out in time.
Rolls of the short leg alone, strike by strike, are Manage's job (stocks/roll.py); one is offered here to compare with. Read-only.
"""
from __future__ import annotations

from datetime import datetime

from trading_hub.core import clock
from trading_hub.stocks import held_checks as HC  # noqa: N812
from trading_hub.stocks import trade_stand as TS  # noqa: N812

from . import chain as C  # noqa: N812

SLOTS = {"near": (24, 50, 35), "mid": (55, 100, 75), "far": (110, 200, 130), "year": (270, 560, 365)}     # days to expiry: least, most, aim
NEEDS = {"zebra": ("near", "mid", "year"), "call_spread": ("mid", "far"), "diagonal": ("near",), "short_put": ("near", "mid"), "put_spread": ("near", "mid")}
TAG = "judgement, not tested"


def slots(chain: dict, kind: str, now: datetime, held: list[dict]) -> dict[str, str]:
    """{slot: expiry} for the ideas of this shape. Later than what he holds where the idea is to buy time."""
    today, out = clock.us_date(now), {}
    first = min(x["expiry"] for x in held)
    left = C.dte(first, today)
    for s in NEEDS.get(kind, ()):
        lo, hi, aim = SLOTS[s]
        if kind in ("short_put", "put_spread"):      # counted from the put he holds: one with a year left rolls to a later one still
            more = {"near": 30, "mid": 70}[s]
            hi, aim = max(hi, left + 3 * more), max(aim, left + more)
        after = first if kind in ("short_put", "put_spread", "diagonal") and s == "near" or s == "mid" else None
        if kind in ("short_put", "put_spread") and s == "mid" and out.get("near"):
            after = max(first, out["near"])
        if e := C.pick_expiry(chain["listed"], lo, hi, aim, today, after=after):
            out[s] = e
    return out


def same_strike(chain: dict, kind: str, held: list[dict], at: dict[str, str]) -> list[tuple]:
    """The short put's own strike in the next expiry, or the nearest listed one under it: the strikes read by delta can miss it."""
    s = next((x for x in held if float(x["qty"]) < 0), None)
    e = at.get("near")
    if kind not in ("short_put", "put_spread") or not s or not e:
        return []
    k = max((k for k in chain["listed"][e]["strikes"] if k <= s["strike"]), default=None)
    return [] if k is None else [C.key(e, k, "P")]


def _by_delta(chain: dict, e: str | None, right: str, aim: float, ok=lambda k: True) -> float | None:
    rows = [(abs(abs(q["delta"]) - aim), k) for (x, k, r), q in chain["quotes"].items() if x == e and r == right and q["mid"] is not None and q["delta"] is not None and ok(k)]
    return min(rows)[1] if rows else None


def _mid(chain: dict, e: str, k: float, r: str) -> float | None:
    return (chain["quotes"].get(C.key(e, k, r)) or {}).get("mid")


def _leg(q: float, k: float, r: str, e: str) -> dict:
    return {"qty": int(q), "strike": k, "right": r, "expiry": e}


def _off(x: dict, n: float | None = None) -> dict:
    """The trade that closes `n` of a held leg, all of it when not said."""
    q = float(x["qty"])
    return _leg(-q if n is None else -n if q > 0 else n, x["strike"], x["right"], x["expiry"])


def ideas(held: list[dict], chain: dict, at: dict[str, str], now: datetime) -> list[dict]:
    """[{key, name, say, when, legs, net}], the most useful first. `held`: the open legs; `at`: slots() with their strikes read.
    `net` is US$ in (+) or out (−) at the middle of bid and ask, None when a held leg has no quote."""
    kind, lo, s = TS.shape_of([{**x, "qty": float(x["qty"])} for x in held])
    out: list[dict] = []

    def add(key: str, name: str, say: str, when: str, legs: list[dict | None]) -> None:
        if any(x is None for x in legs):
            return
        px = [_mid(chain, x["expiry"], x["strike"], x["right"]) for x in legs]
        out.append({"key": key, "name": name, "say": say, "when": when, "legs": legs, "tag": TAG,
                    "net": None if any(p is None for p in px) else round(-100 * sum(x["qty"] * p for x, p in zip(legs, px)))})
    lots = int(min(abs(float(x["qty"])) for x in held)) if held else 0
    if kind == "zebra":
        _zebra(add, lo, s, chain, at)
    elif kind == "call_spread":
        m, k = int(-s["qty"]), None
        if at.get("far") and at["far"] > s["expiry"]:
            k = _by_delta(chain, at["far"], "C", .70, lambda x: x < s["strike"])
        add("diagonal", "Make it a diagonal", "Swap the bought call for a later, deeper one", "Right on direction, wrong on time: the long call gets months more, and the short one still pays", [_off(lo), k and _leg(m, k, "C", at["far"])])
        _again(add, lo, s, chain, at, .50, .28)
        add("free", "Buy the short call back", "Only the bought call is left", "The stock has fallen, the short call is nearly worthless, and you still expect a rise", [_off(s)])
    elif kind == "diagonal":
        m, e = int(-s["qty"]), at.get("near")
        k = _by_delta(chain, e, "C", .30, lambda x: x > lo["strike"]) if e and e < lo["expiry"] else None
        add("later", "Roll the short call out", "A new short call about a month out", "The short call is close to its strike, or nearly spent", [_off(s), k and _leg(-m, k, "C", e)])
        add("free", "Buy the short call back", "Only the long call is left", "The stock has just dropped to support and you expect a bounce", [_off(s)])
    elif kind == "short_put":
        _puts(add, None, s, chain, at)
        d = (chain["quotes"].get(C.key(s["expiry"], s["strike"], "P")) or {}).get("delta")
        k = _by_delta(chain, s["expiry"], "P", min(.15, abs(d) / 2), lambda x: x < s["strike"]) if d else None
        add("cap", "Buy a lower put", "Turns it into a spread, so the most it can lose is fixed", "The size of a crash worries you, or you want back most of the cash it ties up", [k and _leg(-s["qty"], k, "P", s["expiry"])])
    elif kind == "put_spread":
        _puts(add, lo, s, chain, at)
    if lots >= 2 and kind != "other":
        n = lots // 2
        add("half", "Take half off", f"Close {n} of {lots} lots and keep the rest", "You are up and want to bank some, or the size worries you", [_off(x, n * abs(float(x["qty"])) / lots) for x in held])
    return out


def _again(add, lo: dict, s: dict, chain: dict, at: dict, long: float, short: float) -> None:
    e = at.get("mid")
    a = _by_delta(chain, e, "C", long)
    b = _by_delta(chain, e, "C", short, lambda x: a is not None and x > a)
    add("later", "Same trade, more time", "Close it and open the same shape about 75 days out", "Under a month left, and the reason you bought it still holds",
        [_off(lo), _off(s), a and _leg(lo["qty"], a, "C", e), b and _leg(s["qty"], b, "C", e)])


def _zebra(add, lo: dict, s: dict, chain: dict, at: dict) -> None:
    m, y, e = int(-s["qty"]), at.get("year"), at.get("near")
    a = _by_delta(chain, y, "C", .80)
    b = _by_delta(chain, e, "C", .30, lambda x: a is not None and x > a)
    add("diagonal", "Make it a diagonal", "One call a year out, and a one-month call sold against it", "The stock has stalled but you still want to own it for months: rent pays you to wait", [_off(lo), _off(s), a and _leg(m, a, "C", y), b and _leg(-m, b, "C", e)])
    _again(add, lo, s, chain, at, .70, .50)
    k = _by_delta(chain, lo["expiry"], "C", .28, lambda x: x > s["strike"])
    add("cap", "Sell one more call", "Turns the spare bought call into a spread", "You want some money back now, and a big rise is no longer likely", [k and _leg(-m, k, "C", lo["expiry"])])
    add("free", "Buy the short call back", "Two bought calls are left", "The stock has dropped to support and you expect a sharp bounce", [_off(s)])


def _puts(add, lo: dict | None, s: dict, chain: dict, at: dict) -> None:
    """Later at the same strike, and the lowest strike a later expiry still pays enough for: 1% a month on the cash at risk, the rule Manage
    and the card use (held_checks.roll_gate). When none pays that much the best one is still shown, and says so. Never down for a debit."""
    old = [_off(s)] + ([_off(lo)] if lo else [])
    width = s["strike"] - lo["strike"] if lo else 0.0

    def new(e: str, k: float) -> list[dict] | None:
        legs = [_leg(s["qty"], k, "P", e)]
        if lo:
            wing = [x for (d, x, r), q in chain["quotes"].items() if d == e and r == "P" and q["mid"] is not None and .5 * width <= k - x <= 1.5 * width]
            if not wing:
                return None
            legs.append(_leg(lo["qty"], min(wing, key=lambda x: abs(k - x - width)), "P", e))
        return legs

    def net(legs: list[dict]) -> float | None:
        px = [_mid(chain, x["expiry"], x["strike"], x["right"]) for x in legs]
        return None if any(p is None for p in px) else -sum(x["qty"] * p for x, p in zip(legs, px))
    seen = set()
    for key, slot, name, say, when in (("down", "mid", "Down and out", "A later put at the lowest strike worth its time", "The stock is near or under your strike and you would still own it lower"),
                                       ("later", "near", "Same strike, more time", "The same strike about a month later, for more credit", "You still like the strike: this only buys time and is paid for it")):
        e = at.get(slot)
        if not e:
            continue
        ks = sorted(k for (d, k, r), q in chain["quotes"].items() if d == e and r == "P" and q["mid"] is not None and k <= s["strike"])
        ks = [k for k in ks if k < s["strike"]] if key == "down" else ks[-1:]
        found = [(k, legs, n) for k in ks if (legs := new(e, k)) and (n := net(old + legs)) is not None and n > 0 and (e, k) not in seen]
        if not found:
            continue
        gate = lambda n: HC.roll_gate(n / abs(float(s["qty"])), width or s["strike"], HC.months_between(s["expiry"], e))  # noqa: B023, E731
        k, legs, n = next((x for x in found if gate(x[2])["status"] == "ok"), found[0] if key == "later" else found[-1])
        g, wide = gate(n), k - legs[1]["strike"] if lo else 0.0
        seen.add((e, k))
        if key == "later" and k != s["strike"]:
            name, say = "Next strike, more time", f"About a month later at {k:g}: {s['strike']:g} isn't listed there"
        say += f". Pays {g['pct_month']:.1f}% a month" + ("" if g["status"] == "ok" else ", under your card's 1%: closing it is usually better")
        if abs(wide - width) >= 0.01:
            say += f". The spread is {wide:g} wide, not {width:g}, so it can lose {'more' if wide > width else 'less'}"
        add(key, name, say, when, old + legs)
