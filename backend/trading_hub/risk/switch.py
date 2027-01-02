"""C37 the "Market turned" list (2 Jan 2027, Bhavik: "how can app help me make that switch to manage or close the existing trades ... and
either to stay out or even put on strategies for the short market conditions").

Two signals, four steps. Nothing fancier earned its place (docs/research/STRATEGY_CHECK.md):
- calm     VIX/VIX3M closes under 0.90 and the S&P above its 50-day average;
- caution  VIX/VIX3M closed at 0.95 or more, or the S&P closed under its 50-day. It stays until both are calm again;
- turned   the 200-day light is on (exposure.latch, the one tested rule here);
- back     the light went off in the last few sessions: hedges come off.
The step is read on finished daily closes only. What today's prices would make of it is said beside it, never as the step.
A reading that is missing makes the step unknown, never calm. Read-only: it lists and sizes, Stage makes the tickets, nothing is ever refused.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

import numpy as np

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

from . import exposure
from .model import ok
from .plans import TURN_LINE

CALM_LINE, FAST_N = 0.90, 50       # FAST_N: the S&P's faster average. A warning for new trades, not an exit
BACK_DAYS = 5                      # sessions the "light is off again" step is said
ROOM = 0.98                        # of the free money a hedge ticket may use: whole shares and the commission need the rest
SHARE = 0.5                        # of what is still long after the closes: half was the tested size
BET_MAX = 3.0                      # % of net value all open ZEBRAs and call spreads may risk together (judgement)
STEPS = ("calm", "caution", "turned", "back")
LABEL = {"calm": "Calm", "caution": "Caution", "turned": "The market turned", "back": "Back on", "unknown": "Not known"}
DO = {"calm": "Trade as usual. Every trade keeps its own exits.",
      "caution": "Close the A14s and fly + call diagonals if VIX/VIX3M closed at 0.95 or more. New A14s at half size at most, no new short puts or call diagonals. No hedge yet.",
      "turned": "Close only what broke its own line, top to bottom. Then hedge half of what is still long. New trades: stay out, unless one below passes.",
      "back": "The 200-day light went off. Take the hedge off the same day, then trade as usual.",
      "unknown": "A reading is missing, so the hub can't say. Refresh the market data."}
HEDGES = ("ES", "MES", "SH")       # what the hub itself offers against the S&P


def replay(spx: dict[str, float], term: dict[str, float]) -> dict:
    """The step after every close both histories have: {day, step, since, fast, curve, trend_on} of the last one. {"why"} when it can't be read."""
    days = sorted(spx)
    if len(days) <= exposure.TREND_N:
        return {"why": "fewer than 200 daily S&P closes stored"}
    if not term:
        return {"why": "no VIX and VIX3M closes stored"}
    c = np.array([spx[d] for d in days], float)
    avg = lambda n: np.convolve(c, np.ones(n) / n, "valid")  # noqa: E731
    slow, fast = avg(exposure.TREND_N), avg(FAST_N)[exposure.TREND_N - FAST_N:]
    c, days = c[exposure.TREND_N - 1:], days[exposure.TREND_N - 1:]
    on = careful = False
    off_at: int | None = None
    steps: list[tuple[str, str]] = []
    for i, d in enumerate(days):
        was, on = on, True if c[i] < (1 - exposure.BAND) * slow[i] else False if c[i] > (1 + exposure.BAND) * slow[i] else on
        off_at = i if was and not on else None if on else off_at
        r, under = term.get(d), c[i] < fast[i]
        if under or (r is not None and r >= TURN_LINE):
            careful = True
        elif r is not None and r < CALM_LINE:
            careful = False
        steps.append((d, "turned" if on else "back" if off_at is not None and i - off_at < BACK_DAYS else "caution" if careful else "calm"))
    k = len(steps) - 1
    while k > 0 and steps[k - 1][1] == steps[-1][1]:
        k -= 1
    return {"day": days[-1], "step": steps[-1][1], "since": steps[k][0], "was": steps[k - 1][1] if k else None, "trend_on": on, "px": float(c[-1]), "fast": float(fast[-1]), "slow": float(slow[-1]), "curve": term.get(days[-1])}


def state(spx: dict[str, float], term: dict[str, float], now: datetime, live: dict | None = None) -> dict:
    """{step, label, do, since, day, signals, soon}. `live`: {spx, term} read now; only ever "if the day closed here"."""
    spx, term = ({str(d)[:10]: float(v) for d, v in x.items() if ok(v)} for x in (spx, term))
    got, oldest = replay(spx, term), nyse.previous_trading_day(nyse.last_completed_session(now)).isoformat()
    why = got.get("why") or (f"the last stored S&P close is from {got['day']}" if got["day"] < oldest else None)
    if not why and got["curve"] is None:
        why = f"no VIX and VIX3M close of {got['day']}, the S&P's last day"
    if why:
        return {"step": "unknown", "label": LABEL["unknown"], "do": DO["unknown"], "why": why, "since": None, "day": got.get("day"), "new": False, "signals": None, "soon": None}
    px, fast, slow, curve, on = (got[k] for k in ("px", "fast", "slow", "curve", "trend_on"))
    signals = [
        {"id": "curve", "name": "VIX / VIX3M", "state": "r" if curve >= TURN_LINE else "a" if curve >= CALM_LINE else "g", "value": round(curve, 3), "line": TURN_LINE, "calm": CALM_LINE,
         "text": f"closed at {curve:.2f}. Out at {TURN_LINE:.2f}, calm under {CALM_LINE:.2f}", "basis": "validated"},
        {"id": "fast", "name": f"S&P and its {FAST_N}-day average", "state": "a" if px < fast else "g", "value": round(px, 1), "line": round(fast, 1), "text": f"{abs(100 * (px / fast - 1)):.1f}% {'under' if px < fast else 'over'} it", "basis": "heuristic"},
        {"id": "trend", "name": f"{exposure.TREND_N}-day light", "state": "r" if on else "g", "value": round(px, 1), "line": round(slow, 1), "text": f"on. Off at a close over {(1 + exposure.BAND) * slow:,.0f}" if on else f"off. On at a close under {(1 - exposure.BAND) * slow:,.0f}", "basis": "validated"}]
    soon = None
    today = clock.us_date(now).isoformat()
    if live and ok(live.get("spx")) and ok(live.get("term")) and today > got["day"]:
        nxt = replay({**spx, today: live["spx"]}, {**term, today: live["term"]})
        soon = {"step": nxt["step"], "label": LABEL[nxt["step"]], "curve": round(live["term"], 3), "crosses": curve < TURN_LINE <= live["term"]}
    fresh = got["was"] is not None and nyse.trading_days_between(date.fromisoformat(got["since"]), nyse.last_completed_session(now)) <= 1
    return {"step": got["step"], "label": LABEL[got["step"]], "do": DO[got["step"]], "why": None, "since": got["since"], "was": got["was"], "day": got["day"], "new": fresh, "trend_on": on, "under_fast": px < fast, "signals": signals, "soon": soon}


def read(store: Any, V: dict | None, now: datetime, spx_live: float | None = None) -> dict:
    """The step from the stored closes. A store that can't be read is unknown."""
    try:
        s, v, v3 = (store.dseries(k).dropna() for k in ("SPX", "VIX", "VIX3M"))
        t = (v / v3).dropna()
        return state({str(d)[:10]: x for d, x in s.items()}, {str(d)[:10]: x for d, x in t.items()}, now, {"spx": spx_live, "term": V.get("term")} if V and V.get("src") == "live" else None)
    except Exception as e:  # noqa: BLE001 - said, never calm
        return {"step": "unknown", "label": LABEL["unknown"], "do": DO["unknown"], "why": f"the stored closes can't be read ({type(e).__name__})", "since": None, "day": None, "new": False, "signals": None, "soon": None}


# ------------------------------------------------------------------ marks on new trades
UNDER = f"The S&P is under its {FAST_N}-day average"
LIGHT = "The 200-day light is on"
_r = lambda text, basis="tested": {"tone": "r", "text": text, "basis": basis}  # noqa: E731
_a = lambda text, basis="tested": {"tone": "a", "text": text, "basis": basis}  # noqa: E731
SHORT_PUTS, LONG_CALLS = ("csp", "bull_put"), ("zebra", "bull_call")
CHECKED = ("a14", *SHORT_PUTS, *LONG_CALLS, "diagonal")


def marks(sw: dict, V: dict | None = None, scare: dict | None = None) -> dict[str, list[dict]]:
    """{strategy: what the market says against a new one}. Red or amber, always only said: nothing is refused."""
    out: dict[str, list[dict]] = {}
    add = lambda k, m: out.setdefault(k, []).append(m)  # noqa: E731
    if scare and scare.get("warn"):
        add("f49", _r(scare["text"]))
    if V and ok(V.get("term")) and V["term"] >= TURN_LINE:
        add("fly", _r(f"VIX/VIX3M is {V['term']:.2f}, at or over this trade's own exit line of {TURN_LINE:.2f}.", "judgement"))
    if sw.get("step") == "unknown":
        for k in CHECKED:
            add(k, _a(f"Not checked against the market's trend: {sw.get('why')}.", "missing"))
        return out
    if sw.get("under_fast"):
        add("a14", _a(f"{UNDER}: half size at most. SPX A14s opened there lost on average (33 cases)."))
        for k in SHORT_PUTS:
            add(k, _r(f"{UNDER}: no new ones. There the pay didn't cover the risk in the test."))
        add("diagonal", _r(f"{UNDER}: wait. Weaker there on every kind of quote."))
    if sw.get("trend_on"):
        add("zebra", _r(f"{LIGHT}: no new ones.", "judgement"))
        add("bull_call", _r(f"{LIGHT}: no new ones. That was the worst group in the test."))
        for k in SHORT_PUTS:
            add(k, _r(f"{LIGHT}: no new ones."))
    return out


def said(ms: list[dict] | None) -> dict | None:
    """Several marks as one line for the places that show one: {text, tone}."""
    return {"text": " ".join(m["text"] for m in ms), "tone": "r" if any(m["tone"] == "r" for m in ms) else "a"} if ms else None


# ------------------------------------------------------------------ the list
GROUPS = ({"id": "index", "title": "Index tents", "say": "They lose fastest, so they go first"}, {"id": "puts", "title": "Short puts past their line", "say": "Close, or roll out for a credit"},
          {"id": "longs", "title": "Calls and shares that broke their line", "say": "Only these. The rest may recover"})


PUTS = ("short_put", "put_spread")


def _group(r: dict) -> str:
    return "index" if r["kind"] == "index" else "puts" if r["kind"] in PUTS else "longs"


def _shut(r: dict) -> bool:
    """To close now. For a short put "roll or close it today" counts too: rolling is the other way to get out of it. A diagonal's short call that is due is
    ordinary upkeep, so it stays with the ones to decide on."""
    return r["do"]["rank"] == 0 or bool(r["kind"] in PUTS and r["do"]["rank"] == 1 and r.get("due"))


def queue(rows: list[dict], shares: list[dict] | None = None) -> dict:
    """{groups, look, unread, leave}: what its own rules say to close, in the order to do it; what needs a look; where some rule could not be
    checked (never "leave alone", and no tick for its group); what to leave alone.
    `rows`: Book > Manage's own list. `shares`: held stocks that closed through their exit line and have no open option trade of their own."""
    row = lambda r: {**{k: r.get(k) for k in ("id", "key", "name", "account", "underlying", "kind", "shape", "pnl", "dte")}, "group": _group(r), "label": r["do"]["label"], "why": r["do"]["why"]}  # noqa: E731
    shut = [r for r in rows if _shut(r)]
    groups = [{**g, "rows": [row(r) for r in shut if _group(r) == g["id"]]} for g in GROUPS]
    groups[2]["rows"] += [{"id": None, "key": None, "name": s["ticker"], "account": ", ".join(s.get("accounts") or []) or None, "underlying": s["ticker"], "kind": "shares", "shape": "shares", "pnl": None, "dte": None, "label": s.get("label") or "Exit", "why": s.get("why")} for s in shares or []]
    rest = [r for r in rows if not _shut(r) and not r.get("expired")]
    calm = [r for r in rest if r["do"]["rank"] > 2]
    return {"groups": groups, "n": sum(len(g["rows"]) for g in groups), "look": [row(r) for r in rest if r["do"]["rank"] in (1, 2)], 
            "unread": [{**row(r), "why": r["gap"]} for r in calm if r.get("gap")], "leave": [row(r) for r in calm if not r.get("gap")]}


def _held_as(tid: Any) -> str | None:
    """"MES" of "held:MGN:MES:FUT" (feed.holdings): its `underlying` says SPX, as the sums need."""
    p = str(tid).split(":")
    return p[2] if len(p) == 4 and p[0] == "held" else None


def hedge(ex: dict, closing: set[str], step: str) -> dict:
    """Per account: how long it still is once the list is closed, the hedge it has and what half would take. US$ of the S&P.
    A part of the book without a price makes the size unknown: a hedge for half of an unknown number is a guess."""
    if ex.get("status") != "ok":
        return {"status": "missing", "why": ex.get("why") or "the exposure can't be worked out", "rows": []}
    j, spx, out = ex["moves"].index(0), ex.get("spx"), []
    for a in ex["accounts"]:
        items = [i for i in ex["items"] if i["account"] == a["id"]]
        is_hedge = lambda i: _held_as(i["id"]) in HEDGES and i["slope"][j] < 0  # noqa: E731
        long = 100 * sum(i["slope"][j] for i in items if not is_hedge(i) and str(i["id"]) not in closing)
        have = -100 * sum(i["slope"][j] for i in items if is_hedge(i))
        gone = [s["name"] for s in ex.get("skipped") or [] if s.get("account") == a["id"] and s.get("size")]
        want = max(0.0, SHARE * long - have)
        unit = 1000.0 if a["smsf"] else 5 * spx if ok(spx) else None
        n = None if unit is None or gone else round(want / unit)
        need = None if n is None else n * (unit if a["smsf"] else ex["margin"]["MES"])
        free, each = a.get("excess"), None if unit is None else unit if a["smsf"] else ex["margin"]["MES"]
        fits = None if n is None or not ok(free) else min(n, max(0, int(ROOM * free // each)))      # a ticket never starts bigger than the money there is
        out.append({"account": a["id"], "smsf": a["smsf"], "tool": "SH" if a["smsf"] else "MES", "long": round(long), "have": round(have), "want": round(want), "n": n, "usd": None if n is None else round(n * unit), "need": need, "excess": free, "fits": fits, "fits_usd": None if fits is None else round(fits * unit),
                    "off": bool(have > 0 and step in ("calm", "caution", "back")), "why": f"no price for {', '.join(gone[:3])}{' and more' if len(gone) > 3 else ''}" if gone else "no S&P price" if unit is None else None})
    return {"status": "ok", "share": SHARE, "rows": [r for r in out if r["long"] or r["have"] or r["why"]]}


def bets(trades: list[dict], navs: dict[str, float]) -> dict[str, dict]:
    """{account: {usd, pct, n}}: what every open ZEBRA and call spread can lose together. None where a price paid isn't known."""
    from trading_hub.stocks import trade_stand as TS  # noqa: N812
    out: dict[str, dict] = {}
    for t in trades:
        if TS.shape_of(t.get("legs") or [])[0] not in ("zebra", "call_spread"):
            continue
        b = out.setdefault(str(t.get("account")), {"usd": 0.0, "n": 0, "pct": None})
        b["n"] += 1
        paid = [lg["qty"] * 100 * lg["open_price"] if ok(lg.get("open_price")) else None for lg in t["legs"]]
        b["usd"] = None if b["usd"] is None or None in paid else b["usd"] + max(0.0, sum(paid))
    for a, b in out.items():
        b["pct"] = None if b["usd"] is None or not navs.get(a) else 100 * b["usd"] / navs[a]
    return out


def choices(sw: dict, scare: dict | None, V: dict | None) -> list[dict]:
    """What he could still open, and the plain answer first."""
    v, hard = (V or {}).get("term"), 1.0
    f49 = ({"tone": "n", "text": "The VIX rule can't be checked now"} if not scare or scare.get("value") is None or not ok(v) else
           {"tone": "r", "text": f"VIX/VIX3M is {v:.2f}: blocked at {hard:.2f}"} if v >= hard else {"tone": "r", "text": scare.get("text") or "VIX is still close to its recent high"} if scare.get("warn") else
           {"tone": "g", "text": "VIX has calmed down enough. Watch only in the hub: smallest size"})
    return [{"id": "out", "name": "Stay out", "suggested": sw.get("step") in ("caution", "turned", "unknown"), "tone": "g", "text": "Cash lost nothing in any of these falls. The default.", "at": None},
            {"id": "f49", "name": "F49 put fly", **f49, "at": "today/new?c=f49"},
            {"id": "bear_put", "name": "Bear put spread", "tone": "a", "text": "Only on your own view, after a bounce. 1% of the account. It broke even in the test", "at": "stocks/falling"}]
