"""What to do with a held stock option trade: hold it, roll it or close it, side by side (24 Dec 2026).

Bhavik, 24 Dec: the hub said PANW and DIS needed managing, but "to know what to do, what strike/delta, expiry to select was
something I had to think, model and remodel". So every strike and expiry the trade could be rolled to is priced from one
reading (`roll_chain`), with what each does to the trade: cash in or out, new breakeven with past rolls counted, time value
sold per day, and what he keeps when the stock is called away. Up to three are named, with the reason.

Which rule each number comes from:
- when a roll is due, and that a put is never rolled down for a debit: `trade_stand` and `exits` (existing, judgement);
- 1% a month on the capital at risk, early assignment before an ex-dividend date: `held_checks` (existing, judgement);
- the short call's delta: 0.30 is the diagonal card's, 0.60-0.70 the ITM diagonal's; which of the two the stock's own exit
  line asks for, and paying to roll up only for more room than it costs, are new here (judgement, not tested).
A leg without a bid and an ask is missing, never guessed. Nothing here places an order.
"""
from __future__ import annotations

import math
from datetime import date, datetime

from trading_hub.core import clock
from trading_hub.risk import graph as G  # noqa: N812
from trading_hub.risk import model as M  # noqa: N812

from . import held_checks as HC  # noqa: N812
from . import trade_stand as TS  # noqa: N812
from .roll_chain import DAYS, key

TAG = "judgement, not tested"
ROLLABLE = tuple(DAYS)
WIDE = 0.12                  # the roll's half spread, as a share of what the new short sells for (of all the new legs when they are bought)
# (label, lowest, target, highest delta of the option the new short call or put is picked by), by what the stock's exit line says
CALL_AIM = {"hold": ("room to rise", .20, .30, .40), "review": ("protection", .55, .65, .72), "missing": ("a middle strike", .28, .38, .50)}
PUT_AIM = (.12, .22, .35)
DTE_AIM = {"diagonal": (14, 28, 45), "short_put": (21, 35, 50), "put_spread": (21, 35, 50), "zebra": (55, 75, 100), "call_spread": (55, 75, 100)}
LONG_DELTA = {"zebra": (.62, .70, .80), "call_spread": (.48, .58, .68)}
ZEBRA_SHORT = (.42, .50, .60)
BOUGHT = ("zebra", "call_spread")     # paid for, not sold: an earnings report is said, not refused (two months nearly always hold one)


def _dte(e: str, today: date) -> int:
    return (date.fromisoformat(e) - today).days


def intrinsic(right: str, strike: float, spot: float) -> float:
    return max(spot - strike, 0.0) if right == "C" else max(strike - spot, 0.0)


def kind_of(t: dict) -> str:
    """The shape's own name when the hub knows how to roll it, else 'other'. An index trade is never rolled here."""
    if str(t.get("underlying") or "").upper() in M.AM_ROOTS:
        return "other"
    return TS.shape_of([{**x, "qty": float(x["qty"])} for x in t["legs"]])[0]


def reprice(t: dict, chain: dict | None) -> dict:
    """The trade at the chain's own prices, so old and new legs are compared at one moment. A leg the chain has no two-sided
    quote for keeps its IBKR mark."""
    if not chain:
        return t
    legs = []
    for x in t["legs"]:
        q = chain["quotes"].get(key(x["expiry"], x["strike"], x["right"]))
        ok = q and q["mid"] is not None
        legs.append({**x, "mark": {"mid": q["mid"], "iv": q["iv"] or (x.get("mark") or {}).get("iv"), "src": M.MID_SRC, "bid": q["bid"], "ask": q["ask"],
                                   "delta": q["delta"], "quote": "live" if q["live"] else "delayed"}} if ok else x)
    return {**t, "legs": legs, "spot": chain["spot"]}


def legs_view(t: dict, now: datetime) -> list[dict]:
    """Each leg split into the part that is already in the money and the part that is only time."""
    p, spot = M.prep(t, now), t.get("spot")
    out = []
    for x in p["legs"]:
        mk = x.get("mark") or {}
        i = intrinsic(x["right"], x["strike"], spot) if M.ok(spot) else None
        mid, delta = x["mid"], mk.get("delta")
        if delta is None and M.ok(spot) and x["iv_src"] == "TWS":
            one = [{**x, "qty": 1 / M.MULT}]
            h = spot * 0.001
            delta = (M.value({}, spot + h, now, 0.0, one) - M.value({}, spot - h, now, 0.0, one)) / (2 * h)
        out.append({"qty": x["qty"], "strike": x["strike"], "right": x["right"], "expiry": x["expiry"], "dte": M.dte_of(x["exp_at"], now),
                    "open_price": x.get("open_price"), "mid": mid, "bid": mk.get("bid"), "ask": mk.get("ask"), "src": mk.get("src"),
                    "iv": x["vol"] if x["iv_src"] == "TWS" else None, "delta": None if delta is None else round(delta, 2),
                    "intrinsic": None if i is None or mid is None else round(min(i, mid), 2),
                    "extrinsic": None if i is None or mid is None else round(max(mid - i, 0.0), 2)})
    return out


def _swap(kind: str, legs: list[dict], k: float, e: str, chain: dict) -> tuple[list[dict], list[tuple]] | None:
    """(legs to close, [(qty, strike, right, expiry) to open]) for the roll to strike `k`, expiry `e`; None when a leg isn't quoted."""
    _, lo, s = TS.shape_of(legs)
    qs = {q[1]: v for q, v in chain["quotes"].items() if q[0] == e and q[2] == s["right"] and v["mid"] is not None}
    if k not in qs:
        return None
    if kind in ("diagonal", "short_put"):
        return [s], [(s["qty"], k, s["right"], e)]
    if kind in ("put_spread", "call_spread"):
        width, sign = abs(s["strike"] - lo["strike"]), -1 if kind == "put_spread" else 1
        others = [x for x in qs if 0.5 * width <= sign * (x - k) <= 1.5 * width]
        if not others:
            return None
        k2 = min(others, key=lambda x: abs(sign * (x - k) - width))
        return [lo, s], ([(s["qty"], k, "P", e), (lo["qty"], k2, "P", e)] if kind == "put_spread" else [(lo["qty"], k, "C", e), (s["qty"], k2, "C", e)])
    lo_d, aim, hi_d = ZEBRA_SHORT
    shorts = [x for x, v in qs.items() if x > k and v["delta"] is not None and lo_d <= v["delta"] <= hi_d]
    if not shorts:
        return None
    return [lo, s], [(lo["qty"], k, "C", e), (s["qty"], min(shorts, key=lambda x: abs(qs[x]["delta"] - aim)), "C", e)]


def after(t: dict, close: list[dict], opens: list[tuple], chain: dict) -> dict:
    """The trade once the roll has filled at the mids: closed legs' P&L goes into what is realised."""
    gone = {key(x["expiry"], x["strike"], x["right"]) for x in close}
    made = sum(x["qty"] * M.MULT * (x["mid"] - x["open_price"]) for x in close)
    legs = [x for x in t["legs"] if key(x["expiry"], x["strike"], x["right"]) not in gone]
    for q, k, right, e in opens:
        c = chain["quotes"][key(e, k, right)]
        legs.append({"qty": q, "strike": k, "right": right, "expiry": e, "root": t["legs"][0].get("root"), "open_price": c["mid"], "am_settled": False,
                     "mark": {"mid": c["mid"], "iv": c["iv"], "src": M.MID_SRC, "bid": c["bid"], "ask": c["ask"], "delta": c["delta"],
                              "quote": "live" if c["live"] else "delayed"}})
    clean = [{k: v for k, v in x.items() if k not in ("exp_at", "vol", "iv_src", "mid")} for x in legs]
    return M.normalise({**{k: v for k, v in t.items() if k not in ("full_pnl", "full_at", "last_pnl")}, "legs": clean, "one_pnl": (t.get("one_pnl") or 0.0) + made})


def outcome(t: dict, now: datetime) -> dict:
    """What the trade does by itself from here, at its first expiry: breakevens (past rolls in), flat stock, and the best case
    at the short strike. None where the later leg has no volatility to price it with."""
    p = M.prep(t, now)
    if not p["priced"]:
        return {"why": p["unpriced_why"], "breakeven": None, "breakeven_none": None, "flat": None, "at_short": None, "theta": None, "delta": None, "worst": None}
    legs, realised = p["legs"], float(t.get("one_pnl") or 0.0)
    f = TS.at_first_expiry(legs, realised)
    g = M.greeks(p, now)
    short = next((x for x in legs if x["qty"] < 0), None)
    be = TS.breakevens(legs, realised)
    return {"why": None if f else "the later leg has no volatility", "breakeven": be, "breakeven_none": TS.breakeven_none(legs, realised) if be == [] else None,
            "flat": f and round(f(t["spot"]), 0), "at_short": f and short and round(f(short["strike"]), 0), "worst": f and round(min(f(x) for x in TS.grid(legs)), 0),
            "theta": round(g["theta"], 1), "delta": round(g["delta"], 0)}


def _risk_per_share(kind: str, legs: list[dict]) -> float | None:
    """The capital the 1% a month rule measures against, per share (held_checks.roll_gate)."""
    _, lo, s = TS.shape_of(legs)
    if kind == "diagonal":
        r = lo["open_price"] - s["open_price"]
    elif kind == "short_put":
        r = s["strike"] - s["open_price"]
    elif kind == "put_spread":
        r = (s["strike"] - lo["strike"]) - (s["open_price"] - lo["open_price"])
    else:
        return None
    return r if r > 0 else None


def cell(t: dict, kind: str, k: float, e: str, chain: dict, events: dict, now: datetime) -> dict:
    """One strike and expiry. `net` and `natural` are per share of one lot: + is cash in, - is cash out."""
    today = clock.us_date(now)
    base = {"strike": k, "expiry": e, "dte": _dte(e, today)}
    p = M.prep(t, now)
    legs = p["legs"]
    sw = _swap(kind, legs, k, e, chain)
    if sw is None:
        q = chain["quotes"].get(key(e, k, TS.shape_of(legs)[2]["right"]))
        return {**base, "ok": False, "why": "not listed" if q is None else "no bid and ask" if q["mid"] is None else "its other leg isn't quoted"}
    close, opens = sw
    _, _, s = TS.shape_of(legs)
    m = abs(s["qty"])
    qs = [(q / m, chain["quotes"][key(e2, k2, r2)], k2, r2) for q, k2, r2, e2 in opens]
    olds = [(x["qty"] / m, chain["quotes"].get(key(x["expiry"], x["strike"], x["right"]))) for x in close]
    if any(o is None or o["mid"] is None for _, o in olds):
        return {**base, "ok": False, "why": "a leg you hold has no bid and ask"}
    net = sum(q * o["mid"] for q, o in olds) - sum(q * c["mid"] for q, c, *_ in qs)
    natural = sum(q * (o["bid"] if q > 0 else o["ask"]) for q, o in olds) - sum(q * (c["ask"] if q > 0 else c["bid"]) for q, c, *_ in qs)
    sq, sk, sr = next((c, k2, r2) for q, c, k2, r2 in qs if q < 0)
    lead = chain["quotes"][key(e, k, opens[0][2])]
    new = after({**t, "legs": legs}, close, opens, chain)
    out = outcome(new, now)
    tv = max(sq["mid"] - intrinsic(sr, sk, chain["spot"]), 0.0)
    gate = HC.roll_gate(net, _risk_per_share(kind, legs), HC.months_between(s["expiry"], e)) if kind in ("diagonal", "short_put", "put_spread") else None
    notes = []
    if (f := HC.earnings_flag(events.get("earnings"), e, today, f"{sk:g}{sr}")) and date.fromisoformat(str(events["earnings"])[:10]) > today:
        notes.append({"id": "earnings", "bad": kind not in BOUGHT, "text": f"Earnings on {TS.day_text(f['date'])}, before it expires"})
    if sr == "C" and (x := HC.exdiv_flag(events.get("dividend") or {"status": "none"}, sk, e, sq["mid"], chain["spot"], today, f"{sk:g}C")) and x["level"] == "warn":
        notes.append({"id": "dividend", "bad": True, "text": f"Could be called away early: ex-dividend {TS.day_text(x['date'])} pays {x['dividend']:g}, more than the {x['extrinsic']:.2f} of time value"})
    size = sq["mid"] if kind in ("diagonal", "short_put", "put_spread") else sum(abs(q) * c["mid"] for q, c, *_ in qs)
    if size and (net - natural) > WIDE * size:
        notes.append({"id": "wide", "bad": True, "text": f"Wide market: filling at once costs {net - natural:.2f} a share"})
    if kind == "diagonal" and out["at_short"] is not None and out["at_short"] < 0:
        notes.append({"id": "locks_loss", "bad": True, "text": f"If the stock runs through {sk:g} the whole trade still loses {TS.usd(out['at_short'])}"})
    room = sk - s["strike"] if sr == "C" else s["strike"] - sk
    if net < 0 and kind == "diagonal":
        notes.append({"id": "debit", "bad": room < -net, "text": f"Costs {-net:.2f} for {room:g} more room" if room > 0 else f"Costs {-net:.2f} and gives no more room"})
    if net < 0 and kind in ("short_put", "put_spread"):
        notes.append({"id": "debit", "bad": True, "text": f"Costs {-net:.2f}: the rule is to roll a put for a credit or close it"})
    return {**base, "ok": True, "net": round(net, 2), "natural": round(natural, 2), "delta": lead["delta"], "short_strike": sk, "short_delta": sq["delta"], "sold": sq["mid"],
            "time_value": round(tv, 2), "tv_day": round(tv / max(base["dte"], 1), 3), "live": all(c["live"] for _, c, *_ in qs), "room": round(room, 2),
            "pct_month": gate and gate["pct_month"], "pays": gate and gate["status"] == "ok", "gate": gate and gate["text"], "notes": notes,
            "cash": round(net * M.MULT * m, 0), "order": _order(close, opens), **{f"after_{a}": out[a] for a in ("breakeven", "breakeven_none", "flat", "at_short", "theta", "delta", "worst")}}


def _order(close: list[dict], opens: list[tuple]) -> dict:
    """The roll as one order for Stage: {lots, legs}, legs in their smallest ratio, what he holds turned round first."""
    legs = [(-x["qty"], x["strike"], x["right"], x["expiry"]) for x in close] + opens
    lots = math.gcd(*(int(abs(q)) for q, *_ in legs)) or 1
    return {"lots": lots, "legs": [{"qty": int(q) // lots, "strike": k, "right": r, "expiry": e} for q, k, r, e in legs]}


def _clean(c: dict) -> bool:
    return c["ok"] and not any(n["bad"] for n in c["notes"])


def _near(c: dict, aim: float, dtes: tuple) -> tuple:
    """Closest to the wanted delta, then to the wanted days. A tenth of delta counts as much as two weeks."""
    return (abs(abs(c["delta"] or 0) - aim) / 0.10 + abs(c["dte"] - dtes[1]) / 14, -c["tv_day"])


def picks(kind: str, cells: list[dict], stance: str) -> list[dict]:
    """Up to three named choices, best first: [{id, label, strike, expiry, why}]. Empty when nothing passes: then holding or
    closing is the answer, and the screen says so."""
    lo, mid, hi = DTE_AIM[kind]
    good = [c for c in cells if _clean(c) and c["delta"] is not None and lo <= c["dte"] <= hi]
    out: list[dict] = []

    def add(pid, label, c, why):
        if c and all((c["strike"], c["expiry"]) != (o["strike"], o["expiry"]) for o in out):
            out.append({"id": pid, "label": label, "strike": c["strike"], "expiry": c["expiry"], "why": why})
    if kind == "diagonal":
        word, a, aim, b = CALL_AIM.get(stance, CALL_AIM["missing"])
        fit = [c for c in good if a <= c["delta"] <= b]
        best = min(fit, key=lambda c: _near(c, aim, DTE_AIM[kind]), default=None)
        why = {"hold": "The stock is above its exit line, so leave it room to rise", "review": "The stock is below its 50-day line, so take more protection",
               "missing": "The stock's trend isn't known, so a middle strike"}.get(stance, "")
        add("suggested", "Suggested", best, f"{why}: a call near {aim:.2f} delta" if best else "")
        add("income", "More income", max((c for c in good if c["delta"] <= .72 and c["net"] > 0), key=lambda c: c["tv_day"], default=None), "The most time value sold per day of the strikes that pass")
        add("room", "More room", max((c for c in good if c["net"] >= 0), key=lambda c: (c["strike"], -c["dte"]), default=None), "The highest strike you can move to without paying")
    elif kind in ("short_put", "put_spread"):
        a, aim, b = PUT_AIM
        paying = [c for c in good if c["pays"]]
        add("suggested", "Suggested", min((c for c in paying if a <= abs(c["delta"]) <= b), key=lambda c: _near(c, aim, DTE_AIM[kind]), default=None),
            f"Pays at least 1% a month near {aim:.2f} delta")
        add("room", "Lowest strike", min(paying, key=lambda c: (c["strike"], c["dte"]), default=None), "The lowest strike that still pays 1% a month")
        add("income", "More credit", max((c for c in paying if abs(c["delta"]) <= .45), key=lambda c: c["pct_month"], default=None), "The most credit a month of the strikes that pass")
    else:
        a, aim, b = LONG_DELTA[kind]
        add("suggested", "Suggested", min((c for c in good if a <= c["delta"] <= b), key=lambda c: _near(c, aim, DTE_AIM[kind]), default=None),
            f"The same shape again, {'the long calls' if kind == 'zebra' else 'the long call'} near {aim:.2f} delta")
    return out


def advise(kind: str, stand: dict, status: str | None, chosen: list[dict] | None) -> dict:
    """{action: hold | roll | close | look, title, why}: the hub's own fired rules in one line. `status`: the stock's exit line
    (exits.held_plan: act | review | hold | missing). `chosen`: the picks, or None before the prices are read."""
    fired = {c["id"]: c for c in stand["checks"] if c["state"] == "fired"}
    soon = [c for c in stand["checks"] if c["state"] == "soon"]
    has = bool(chosen)

    def say(action, title, why):
        return {"action": action, "title": title, "why": why, "tag": TAG}
    if kind == "other" and not stand.get("own"):
        c = stand["checks"][0] if stand.get("checks") else None
        return say("look", "No roll rules for this shape", c["text"] if c else "The hub shows where it stands; the choice is yours")
    if "legs" in {c["id"] for c in stand["checks"]}:
        return say("look", "Can't be judged yet", stand["checks"][0]["text"])
    if hit := fired.get("stop") or fired.get("campaign") or fired.get("profit"):
        return say("close", "Close the trade", hit["text"])
    if status == "act" and kind in ("diagonal", "zebra", "call_spread"):
        return say("close", "Close the trade", "The stock is through its own exit line: a new short call only delays that")
    if kind == "zebra" and "strike" in fired:
        return say("close", "Close the trade", fired["strike"]["text"])
    due = next((fired[i] for i in ("roll", "strike", "time") if i in fired), None)
    if due:
        if kind in ("call_spread", "other"):
            return say("close", "Close the trade", due["text"])
        if chosen is None:
            return say("roll", "Roll or close it today", due["text"])
        if has:
            return say("roll", "Roll it today", due["text"])
        return say("close" if kind != "diagonal" else "look", "Close it: no roll passes" if kind != "diagonal" else "No roll passes: buy the short back, or close", due["text"])
    if soon:
        return say("roll" if soon[0]["id"] == "roll" else "hold", "Roll soon" if soon[0]["id"] == "roll" else "Hold, but watch it", soon[0]["text"])
    c = next((x for x in stand["checks"] if x["state"] == "missing"), None)
    if c:
        return say("look", "Not everything could be checked", c["text"])
    return say("hold", "Hold: nothing is due", stand["checks"][0]["text"])


def board(t: dict, chain: dict | None, stand: dict, status: str | None, events: dict, now: datetime) -> dict:
    """Everything one screen needs. `t`: a risk.inputs trade; `chain`: roll_chain's reading or None (not read yet)."""
    kind = kind_of(t)
    p = reprice(t, chain)
    today = clock.us_date(now)
    held = outcome(p, now)
    prep = M.prep(p, now)
    marked = prep.get("priced") and all(x["mid"] is not None for x in prep["legs"]) and prep.get("basis") != "partial"
    out = {"kind": kind, "rollable": kind in ROLLABLE, "spot": p.get("spot"), "legs": legs_view(p, now), "hold": held,
           "close": {"pnl": round(prep["pnl_now"], 0) if marked else None, "cash": round(sum(x["qty"] * M.MULT * x["mid"] for x in prep["legs"]), 0) if marked else None},
           "events": {"earnings": events.get("earnings"), "earnings_unknown": bool(events.get("earnings_unknown")), "dividend": events.get("dividend")},
           "chain": None, "cells": [], "picks": [], "advice": advise(kind, stand, status, None), "tag": TAG}
    if not chain or kind not in ROLLABLE or any(x.get("open_price") is None for x in t["legs"]):
        return out
    cells = [cell(p, kind, k, e, chain, events, now) for e in chain["expiries"] for k in chain["strikes"]]
    # a strike no expiry lists is noise; a spread's wing is read for its quote but is not a choice of its own
    alive = {c["strike"] for c in cells if c["ok"]}
    chosen = picks(kind, cells, status or "missing")
    return {**out, "chain": {k: chain[k] for k in ("source", "fetched_at")} | {"expiries": [{"expiry": e, "dte": _dte(e, today)} for e in chain["expiries"]],
                                                                              "strikes": [k for k in chain["strikes"] if k in alive]},
            "cells": [c for c in cells if c["strike"] in alive], "picks": chosen, "advice": advise(kind, stand, status, chosen)}


def graphs(t: dict, chain: dict | None, k: float | None, e: str | None, now: datetime, days: float = 0, dv: float = 0.0) -> dict:
    """{before, after}: the trade as it is and after the roll, drawn over the same prices, wide enough for both. `days`, `dv`: the two sliders of the desk
    (days from now, points of 30-day volatility)."""
    p, new = reprice(t, chain), None
    if chain and k is not None and e:
        kind = kind_of(t)
        legs = M.prep(p, now)["legs"]
        sw = _swap(kind, legs, k, e, chain) if kind in ROLLABLE else None
        if sw and all(x["mid"] is not None and x.get("open_price") is not None for x in sw[0]):
            new = after({**p, "legs": legs}, *sw, chain)
    both = [x for x in (M.prep(y, now) for y in (p, new) if y) if x["priced"]]
    over = G.frame(both, now) if both else None
    return {"before": G.trade_graph(p, now, days, dv, rng=None, over=over, term=True, follow=True), "after": G.trade_graph(new, now, days, dv, rng=None, over=over, term=True, follow=True) if new else None}
