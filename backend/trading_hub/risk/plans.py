"""C8 trade plans: target, decide line, hard stop, time stop and whether an adjustment is allowed, per
open trade. Levels are % of ONE margin. Defaults are the strategy cards (OD `web/risk.js`); A14's
target, stop and time stop come from the rule page approved 2 Nov 2026. Your own values per trade
are kept in SQLite (risk_trade_plans) and override the card. Information only."""
from __future__ import annotations

import math
import re
import sqlite3
import threading
from datetime import datetime, timezone
from functools import reduce

from trading_hub.core import calendar as nyse
from trading_hub.core import clock

from . import store  # noqa: F401  registers the risk_trades:1 migration
from .model import AM_ROOTS, MULT, dte_of, greeks, ok, pnl_at, prep

# from: od desk/a14rules.py:21-27 (the rule page)
RULE = {"target": 7.0, "stop": 20, "time_dte": 7, "cap": 4, "worst_nav": 7.5, "delta_band": 3.0, "delta_from": "2026-11-12"}
# from: od web/risk.js:203. 5 Dec 2026 (docs/research/EXITS.md, approved by you 5 Dec): A14 reshaping dropped (roll out only),
# SPX A14 stop fires only in a stressed term structure, RUT A14 and the two-expiry cards exit at VIX/VIX3M >= 1.00,
# F49 out at 7 DTE, a card for the FLY put BWB, Flyagonal gets a -15% stop.
# 5 Dec 2026 (docs/research/LIFECYCLE.md, approved by you 5 Dec): RUT A14 target +10% (model and your fills agree),
# Allantis closes by day 45 in the trade (your fills, 14 trades, one calm stretch).
CAL_EXIT = {"*": 1.00}  # regime exit for structures short the front month, long the back (judgement, untested)
# 2 Jan 2027 (docs/research/STRATEGY_CHECK.md, chosen by you on the card): both A14s out at VIX/VIX3M 0.95, and the fly + call diagonal with
# them. Insurance, not profit: it cost a quarter to a third of the average A14 and cut the worst falls. SPX's -20% stop counts only from that line on
TURN_LINE = 0.95
HIS_STOP = -10          # % of margin: "10% loss as a stop" for iron flies and F49 (Bhavik, 28 Dec 2026). Not tested
CARDS = {
    "A14": {"tp": RULE["target"], "decide": -6, "stop": -RULE["stop"], "time_dte": RULE["time_dte"], "adjust": "gated",
            "pace": True, "hold_past_decide": True, "delta_band": True, "reshape_from": 21, "same_lots": True,
            "rollout_only": True, "stop_ivts": {"SPX": TURN_LINE}, "regime_exit": {"SPX": TURN_LINE, "RUT": TURN_LINE}, "tp_by": {"RUT": 10.0}},
    "Allantis": {"tp": 7, "decide": -6, "stop": -10, "time_dte": 2, "max_days": 45, "adjust": "gated", "pace": True,
                 "regime_exit": {"*": TURN_LINE}},
    # one expiry, a put BWB bought on a fall with VIX at 27+: no curve exit, the curve is often inverted at its entry (BUG-110)
    "HV7": {"tp": 5, "stop": -10, "time_dte": 2, "adjust": "never"},
    "TimeEdge": {"tp": 5, "stop": -15, "time_dte": 1, "adjust": "one", "regime_exit": CAL_EXIT},
    "Triple Cal": {"tp": 5, "stop": -15, "time_dte": 1, "adjust": "one", "regime_exit": CAL_EXIT},
    "TimeZone": {"tp": 5, "stop": -5, "time_dte": 7, "adjust": "one", "regime_exit": CAL_EXIT},
    # his Flyagonal: a call BWB and a put diagonal, 4-14 days. The hub's own fly + call diagonal is the Allantis card (BUG-111)
    "Flyagonal": {"tp": 10, "stop": -15, "time_frac": 2 / 3, "adjust": "one", "regime_exit": CAL_EXIT},
    "F49": {"tp": 7, "stop": HIS_STOP, "time_dte": 7, "adjust": "never", "below_shorts": True},
    # the FLY app's put BWB: no P&L stop (every stop tested made it worse); 75+ DTE at entry adds the close-below-shorts exit
    "Put BWB": {"tp": 10, "time_dte": 21, "adjust": "never", "below_shorts_from_dte": 75},
    # his index iron flies, long-dated ones too: the stop is the only rule he has given, so the card has no target, time stop or
    # adjusting rule. One on a stock keeps the general guide of its Trade plan: he was asked about SPX
    "IF": {"stop": HIS_STOP, "adjust": "your call", "index_only": True},
}
PRI = {"exit": 0, "close": 1, "decide": 2, "review": 2, "marks": 3, "slow": 4, "hold": 5}
COMM_SIDE, TICK = 1.36, 0.05  # from: od web/risk.js:215
DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
OVERRIDES = {"target_pct": "tp", "decide_pct": "decide", "stop_pct": "stop", "time_dte": "time_dte", "adjust": "adjust"}


def _pct(x) -> str:
    return "–" if not ok(x) else f"{'+' if x > 0 else '−' if x < 0 else ''}{abs(x):.1f}%"


def _f(x, d=0) -> str:
    return "–" if not ok(x) else f"{x:,.{d}f}"


def lots_of(t: dict) -> int | None:
    # from: od web/risk.js:217
    m = re.search(r"(\d+)\s*LOTS?\b", t.get("name") or "", re.I)
    return int(m.group(1)) if m else None


def _gcd_all(qs) -> int:
    # from: od web/risk.js:218
    return reduce(lambda g, x: math.gcd(g, int(abs(round(x)))), qs, 0) or 1


def close_at(t: dict, pct) -> dict | None:
    """The combo price that closes a trade at a total of `pct` % of margin (commissions in), rounded so the
    fill is at least as good as the level: sell limits up, buy limits down. Text to type, not a ticket."""
    # from: od web/risk.js:219 (closeAt)
    if not ok(t.get("margin")) or not ok(pct) or any(not ok(lg.get("open_price")) for lg in t["legs"]):
        return None
    g = _gcd_all(lg["qty"] for lg in t["legs"])
    basis = sum(lg["qty"] * MULT * lg["open_price"] for lg in t["legs"])
    comm = sum(abs(lg["qty"]) for lg in t["legs"]) * COMM_SIDE
    V = t["margin"] * pct / 100 - (t.get("one_pnl") or 0) + basis + comm
    raw = V / (g * MULT)
    sell = raw >= 0
    px = math.ceil(raw / TICK - 1e-9) * TICK if sell else math.floor(-raw / TICK + 1e-9) * TICK
    now_px = sum(lg["qty"] * MULT * lg["mid"] for lg in t["legs"]) / (g * MULT) if t.get("marked") else None
    legs = sorted(t["legs"], key=lambda lg: (lg["exp_at"], -lg["strike"]))
    multi = len({lg["exp_at"] for lg in legs}) > 1
    ratio = ", ".join(f"{'+' if lg['qty'] / g > 0 else ''}{lg['qty'] / g:g} {lg['strike']:g}{lg['right']}"
                      + (f" {lg['exp_at']:%d %b}" if multi else "") for lg in legs)
    shape = " ".join(f"{'+' if lg['qty'] > 0 else '−'}{abs(lg['qty'] / g):g}" for lg in legs)
    return {"side": "Sell" if sell else "Buy", "px": round(px, 2), "units": g, "ratio": ratio, "shape": shape,
            "lots": lots_of(t), "cash": px * g * MULT, "n_legs": len(t["legs"]), "total": V,
            "now": (now_px if sell else -now_px) if ok(now_px) else None}


def level_at(t: dict, pct, now: datetime, dv: float = 0.0) -> dict | None:
    """Index level where the trade would be at `pct` % of margin if the move happened today
    (IVs + dv, sticky strike): {dn, up} or {past: True}."""
    # from: od web/risk.js:237 (levelAt)
    if not ok(t.get("margin")) or not ok(t.get("spot")) or not ok(pct) or not ok(t.get("pnl_now")):
        return None
    goal = t["margin"] * pct / 100
    if t["pnl_now"] <= goal:
        return {"past": True}

    def f(s):
        return pnl_at(t, s, now, dv) - goal

    def find(direction, steps):
        a = t["spot"]
        fa = f(a)
        for k in range(1, steps + 1):
            b = t["spot"] * (1 + direction * 0.0025 * k)
            fb = f(b)
            if fb < 0:
                return a + (b - a) * fa / (fa - fb)
            a, fa = b, fb
        return None
    return {"dn": find(-1, 100), "up": find(1, 60)}


def _ny_day(now: datetime) -> int:
    return (clock.now_et(now).weekday() + 1) % 7  # JS getDay(): Sunday = 0


def window_of(days, now: datetime) -> dict | None:
    # from: od web/risk.js:250
    d = _ny_day(now)
    for k in range(1, 8):
        if (d + k) % 7 in days:
            return {"open": d in days, "day": DAYS[d], "next": DAYS[(d + k) % 7]}
    return None


def delta_lot(t: dict, now: datetime) -> float | None:
    """An id's delta a lot (US$ per index point / lots): the A14 adjustment trigger."""
    # from: od web/risk.js:257
    if not t.get("marked") or not ok(t.get("spot")):
        return None
    lots = lots_of(t) or _gcd_all(lg["qty"] for lg in t["legs"])
    d = greeks(t, now)["delta"]
    return d / lots if ok(d) and lots else None


def short_k(t: dict) -> float | None:
    # from: od web/risk.js:262
    ks = [lg["strike"] for lg in t["legs"] if lg["qty"] < 0 and lg["right"] == "P"]
    return max(ks) if ks else None


def card_for(t: dict, override: dict | None = None) -> dict | None:
    """The strategy card with your saved values on top. A trade with no card gets one only from a saved target."""
    base = CARDS.get(t.get("strategy") or "")
    if (base or {}).get("index_only") and str(t.get("underlying") or "").upper() not in AM_ROOTS:
        base = None
    ov = {OVERRIDES[k]: v for k, v in (override or {}).items() if k in OVERRIDES and v is not None}
    if base is None and "tp" not in ov:
        return None
    c = {"adjust": "never", **(base or {}), **ov}
    if "tp" not in ov and (c.get("tp_by") or {}).get(t.get("underlying") or "") is not None:
        c["tp"] = c["tp_by"][t["underlying"]]  # a per-index target (RUT A14 +10%); your saved target still wins
    if "time_dte" in ov:
        c.pop("time_frac", None)
    if ok(c.get("below_shorts_from_dte")):  # long put BWBs only; an unknown entry DTE gets the exit (the safer side)
        e = t.get("entry_dte")
        c["below_shorts"] = not ok(e) or e >= c["below_shorts_from_dte"]
    return c


def _line(rule: dict | None, und: str | None):
    """A per-underlying line from {"SPX": 0.95} or {"*": 1.0}; None when the card has none for this index."""
    if not rule:
        return None
    return rule.get(und or "", rule.get("*"))


def regime_of(t: dict, c: dict) -> dict:
    """The card's term-structure rules for this trade, read against the last daily VIX/VIX3M close (t["ivts_close"]).
    stop_on: True = the hard stop is live; False = calm curve, a breach is a Review; None = no conditional stop.
    exit: True = the regime exit fires today. unknown: a rule that needs the ratio and has none (never treated as passed)."""
    und, iv = t.get("underlying"), (t.get("ivts_close") or {}).get("value")
    s_line, x_line = _line(c.get("stop_ivts"), und), _line(c.get("regime_exit"), und)
    known = ok(iv)
    return {"ivts": iv if known else None, "date": (t.get("ivts_close") or {}).get("date"),
            "stop_line": s_line, "exit_line": x_line,
            "stop_on": None if s_line is None else (True if not known else iv >= s_line),
            "exit": bool(x_line is not None and known and iv >= x_line),
            "unknown": (s_line is not None or x_line is not None) and not known}


def exits_of(c: dict, t: dict) -> dict:
    """Every exit a card has besides the target, short for the Desk tile and spelled out for its tooltip: a card without a
    decide or stop line shows its other exits instead of blanks."""
    short, why = [], []
    if ok(c.get("decide")):
        short.append(f"decide {c['decide']:g}%")
        why.append(f"Decide line {c['decide']:g}% of margin: adjust if the gates pass"
                   + (", else hold to the stop." if c.get("hold_past_decide") else ", else exit."))
    if ok(c.get("stop")):
        lines = ", ".join(f"{u} VIX/VIX3M {v:.2f}+" for u, v in (c.get("stop_ivts") or {}).items())
        short.append(f"stop {c['stop']:g}%")
        why.append(f"Hard stop {c['stop']:g}% of margin" + (f" (fires only at {lines})." if lines else "."))
    if c.get("below_shorts") or c.get("below_shorts_from_dte"):
        sk = short_k(t)
        short.append("close below shorts")
        why.append(f"Exit on a daily close below the short strike{f' ({sk:g})' if ok(sk) else ''}"
                   + (f", for trades opened at {c['below_shorts_from_dte']}+ DTE." if c.get("below_shorts_from_dte") else "."))
    if c.get("regime_exit"):
        lines = ", ".join(f"{v:.2f}" if u == "*" else f"{u} {v:.2f}" for u, v in c["regime_exit"].items())
        short.append("VIX/VIX3M exit")
        why.append(f"Exit when VIX/VIX3M reaches {lines}.")
    if ok(c.get("time_dte")):
        short.append(f"out at {c['time_dte']} DTE")
        why.append(f"Time stop: out at {c['time_dte']} DTE.")
    elif ok(c.get("time_frac")):
        short.append("out at 2/3 of the time")
        why.append("Time stop: out after 2/3 of the days to expiry at entry.")
    if not ok(c.get("stop")):
        why.append("No P&L stop on this card.")
    return {"exits": short, "exits_why": [f"Target +{c['tp']:g}% of margin." if ok(c.get("tp")) else "No target on this card."] + why}


def plan_of(t: dict, now: datetime, override: dict | None = None, speed: dict | None = None) -> dict | None:
    """The plan for one prepped (and paced, see capital.pace_of) trade, or None when no card applies."""
    # from: od web/risk.js:263 (planOf)
    c = card_for(t, override)
    if not c or not ok(t.get("total_pct")):
        return None
    sp = speed or {"target": 0.4, "slow": 0.2}
    p, dte, tp = t["total_pct"], dte_of(t["first_exp"], now), c.get("tp")
    m = t["margin"]

    def usd(x):
        return m * x / 100

    move = 100 * (t["spot"] / t["entry_spot"] - 1) if ok(t.get("entry_spot")) and ok(t.get("spot")) else None
    if ok(c.get("time_dte")):
        time_hit = dte <= c["time_dte"]
    else:
        time_hit = ok(c.get("time_frac")) and ok(t.get("entry_dte")) and (t.get("dit_now") or 0) >= c["time_frac"] * t["entry_dte"]
    days_hit = ok(c.get("max_days")) and ok(t.get("dit_now")) and t["dit_now"] >= c["max_days"]
    days_why = f"held {t.get('dit_now')} days: the card closes by day {c.get('max_days')} in the trade"
    delta_active = bool(c.get("delta_band")) and clock.us_date(now).isoformat() >= RULE["delta_from"]
    slow = bool(c.get("pace")) and bool(t.get("slow_so_far") or t.get("overstay"))
    win = window_of((1, 3, 5), now) if c.get("delta_band") and not delta_active else None
    band = RULE["delta_band"] if delta_active else None
    dl = delta_lot(t, now) if c.get("delta_band") else None
    sk = short_k(t) if c.get("below_shorts") else None
    ic = t.get("index_close") or {}
    below = ok(sk) and ok(ic.get("price")) and ic["price"] < sk
    # the close-below-shorts exit can't be checked without a close: say so, never treat it as passed
    close_unchecked = bool(c.get("below_shorts")) and not (ok(sk) and ok(ic.get("price")))
    close_why = f"{t['underlying']} closed at {_f(ic.get('price'))} on {ic.get('date')}, below the {_f(sk)} shorts ({ic.get('source') or 'daily close'})."
    when = f"on {win['next']}, the next window," if win and not win["open"] else "today"
    if t.get("slow_so_far"):
        slow_why = f"{_f(t.get('per_day'), 2)}%/day after {t.get('dit_now')} days, under the {_f(sp['slow'], 2)}% slow line"
    else:
        slow_why = f"held {t.get('dit_now')}d vs {_f(t.get('usual_hold'))}d usual for this entry DTE"
    common = {"tp": tp, "decide": c.get("decide"), "stop": c.get("stop"), "dte": dte, "time_dte": c.get("time_dte"),
              "max_days": c.get("max_days"), "dit": t.get("dit_now"), "move": move,
              "lv": {"tp": usd(tp) if ok(tp) else None, "decide": usd(c["decide"]) if ok(c.get("decide")) else None,
                     "stop": usd(c["stop"]) if ok(c.get("stop")) else None},
              "band": [t["entry_spot"] * 0.985, t["entry_spot"] * 1.015] if ok(t.get("entry_spot")) else None,
              "close_at": close_at(t, tp), "stop_close_at": close_at(t, c["stop"]) if ok(c.get("stop")) else None,
              "custom": bool(override and any(override.get(k) is not None for k in OVERRIDES)),
              "notes": (override or {}).get("notes"), "close_unchecked": close_unchecked, **exits_of(c, t)}
    unverified = t.get("basis") != "partial" and bool(t.get("unquoted"))
    if t.get("basis") == "partial" or unverified:
        n = sum(1 for lg in t["legs"] if lg.get("mid") is None)
        if unverified:
            u = t["unquoted"]
            miss = (f"P&L {_pct(p)} not verified: {len(u)} of {len(t['legs'])} legs have no bid/ask quote "
                    f"({'; '.join(u[:3])}{'…' if len(u) > 3 else ''})")
        else:
            miss = (f"{n} of {len(t['legs'])} legs have no price{'' if nyse.is_rth(now, index_options=True) else ' with the market shut'}"
                    " and this session has no fully priced total yet")
        rg = regime_of(t, c)
        if below:
            act, label, why = "exit", "Exit: close below shorts", close_why
        elif rg["exit"]:
            act, label, why = "exit", "Exit: VIX line", f"VIX/VIX3M {rg['ivts']:.2f} on {rg['date']}: at or over {rg['exit_line']:.2f}. Marks incomplete: {miss}."
        elif time_hit:
            tw = (f"{dte} DTE: inside the {c['time_dte']} DTE time stop" if ok(c.get("time_dte"))
                  else f"held {t.get('dit_now')}d of {t.get('entry_dte')}: past 2/3 of the duration")
            act, label, why = "close", "Close: time stop", f"{tw}. Marks incomplete: {miss}."
        elif days_hit:
            act, label, why = "close", "Close: days in trade", f"{days_why}. Marks incomplete: {miss}."
        elif unverified:
            act, label = "marks", "Check P&L"
            why = (f"{miss}: no target, stop or adjust call on a model price. Check the trade in TWS or ONE, "
                   "or refresh marks while the legs are quoted.")
        else:
            act, label = "marks", "Marks incomplete"
            why = f"{miss}: no target, stop or adjust call until every leg is priced. Refresh marks with TWS running."
        return {"act": act, "label": label, "why": why, "pri": PRI[act], "partial": not unverified, "unverified": unverified,
                "how": "", "adj": {"ok": "?", "why": "marks not verified: the gates read the total" if unverified
                                   else "marks incomplete: the gates read the total"},
                "at": {"decide": None, "stop": None, "stop_iv": None}, "basis": t.get("basis") if unverified else "partial", **common}
    rg = regime_of(t, c)
    iv_txt = f"VIX/VIX3M {rg['ivts']:.2f}" if ok(rg["ivts"]) else "VIX/VIX3M unknown"
    stop_hit = ok(c.get("stop")) and p <= c["stop"]
    if stop_hit and rg["stop_on"] is False:
        act, label = "review", "Review: stop, calm curve"
        why = (f"{_pct(p)} is past the {c['stop']}% stop, but {iv_txt} is under {rg['stop_line']:.2f}: for {t.get('underlying')} the stop "
               f"fires only in a stressed term structure. Hold to the target, pace or {c.get('time_dte')} DTE exit; exit if the ratio reaches {rg['stop_line']:.2f}.")
    elif stop_hit:
        act, label, why = "exit", "Exit: hard stop", (f"{_pct(p)} is at or past the {c['stop']}% stop. Exit; no adjustment."
                                                      + (f" {iv_txt}: at or over the {rg['stop_line']:.2f} line." if rg["stop_line"] and ok(rg["ivts"])
                                                         else " Term structure unknown, so the stop counts." if rg["stop_line"] else ""))
    elif rg["exit"]:
        act, label, why = "exit", "Exit: VIX line", (f"{iv_txt} on {rg['date']}: at or over {rg['exit_line']:.2f}. Near-term fear is catching up with three-month fear, "
                                                           "which is when this trade gets hurt. Exit at today's prices.")
    elif below:
        act, label, why = "exit", "Exit: close below shorts", close_why
    elif ok(tp) and p >= tp:
        act, label, why = "close", "Close: target", f"{_pct(p)} reached the +{tp:g}% target."
    elif time_hit:
        act, label, why = "close", "Close: time stop", (f"{dte} DTE: inside the {c['time_dte']} DTE time stop." if ok(c.get("time_dte"))
                                                        else f"held {t.get('dit_now')}d of {t.get('entry_dte')}: past 2/3 of the duration.")
    elif days_hit:
        act, label, why = "close", "Close: days in trade", (f"{days_why}. Your Allantis trades peaked around day 25-30 and "
                                                            "gave most of it back by day 66.")
    elif slow and p >= 0:
        act, label, why = "close", "Close: slow, green", f"{slow_why}. Free the margin while it's green."
    elif ok(c.get("decide")) and p <= c["decide"] and c.get("rollout_only"):
        act, label = "review", "Review"
        why = (f"{_pct(p)} is past the {c['decide']}% line: hold to the target, the {c.get('stop')}% stop, pace or time. "
               "No reshaping in this expiry (tested: it lost money); a roll out in time is the only adjustment.")
    elif ok(c.get("decide")) and p <= c["decide"]:
        act, label = "decide", "Decide today"
        why = (f"{_pct(p)} is past the {c['decide']}% line: adjust {when} if the gates pass; "
               f"if you don't adjust, hold to the {c.get('stop')}% stop rather than exiting here."
               if c.get("hold_past_decide") else f"{_pct(p)} is past the {c['decide']}% line: adjust {when} if the gates pass, otherwise exit.")
    elif slow:
        act, label, why = "slow", "Slow: exit at green", f"{slow_why}. Close at the next close at or above 0%; no new adjustments."
    else:
        lo = c["decide"] if ok(c.get("decide")) else c.get("stop") if ok(c.get("stop")) else None
        act, label = "hold", "Hold"
        why = (f"above the {lo}% stop: let it work. This card has no target." if not ok(tp) else
               f"between {lo}% and +{tp:g}%: let it work." if lo is not None else f"below the +{tp:g}% target: let it work.")
        if rg["unknown"] and rg["exit_line"] is not None:
            why += f" The VIX/VIX3M exit ({rg['exit_line']:.2f}) was not checked: no daily VIX and VIX3M close."
        if close_unchecked:
            label = "Hold: close not checked"
            why += f" The close-below-shorts exit was not checked: no {t['underlying']} daily close or short strike."
    if t.get("basis") == "full":
        why = f"As of {t.get('full_at')}, the last time every leg was priced: {why}"
    adj, how = _adjust_gate(t, c, p, dte, move, band, dl, win)
    return {"act": act, "label": label, "why": why, "pri": PRI[act], "adj": adj, "how": how, "delta": dl, "delta_band": band, "regime": rg,
            "short_k": sk, "basis": t.get("basis"), "as_of": t.get("full_at") if t.get("basis") == "full" else None,
            "at": {"decide": level_at(t, c["decide"], now) if ok(c.get("decide")) else None,
                   "stop": level_at(t, c["stop"], now) if ok(c.get("stop")) else None,
                   "stop_iv": level_at(t, c["stop"], now, 0.03) if ok(c.get("stop")) else None}, **common}


def _adjust_gate(t, c, p, dte, move, band, dl, win) -> tuple[dict, str]:
    # from: od web/risk.js:300-324
    how = ""
    if c["adjust"] == "never":
        return {"ok": "no", "why": "this strategy is never adjusted"}, how
    if c["adjust"] == "your call":
        return {"ok": "?", "why": "the hub has no adjusting rule for this strategy: your call"}, how
    if c["adjust"] == "one":
        n = t.get("adjustments")
        if not ok(n):
            return {"ok": "?", "why": "adjustment count unknown: export a ONE Detail Report"}, how
        if n >= 1:
            return {"ok": "no", "why": f"{n} adjustment{'s' if n > 1 else ''} made already: the card allows one, so a further breach means exit"}, how
        return {"ok": "one", "why": "one adjustment allowed by the card, then exit"}, how
    und = t.get("underlying")
    no = []
    if p >= 3:
        vs = f"{_pct(p)}, at or over the +3% line"
    elif p >= 0 and ok(move) and abs(move) < 1.5:
        vs = f"{_pct(p)}, {und} moved only {_pct(move)}"
    else:
        vs = f"{_pct(p)}, under the +3% line"
    if p >= 3:
        no.append(f"up {_pct(p)}: never adjust a winner")
    if not band and 0 <= p < 3 and ok(move) and abs(move) < 1.5:
        no.append(f"green and {und} only {_pct(move)} from entry")
    if not band and 0 <= p < 3 and not ok(move):
        no.append("green, and the entry price is unknown")
    if ok(c.get("stop")) and p <= c["stop"]:
        no.append("past the hard stop")
    if ok(c.get("time_dte")) and dte <= c["time_dte"]:
        no.append("inside the time stop")
    if ok(c.get("max_days")) and ok(t.get("dit_now")) and t["dit_now"] >= c["max_days"]:
        no.append(f"past the card's day {c['max_days']} limit: close, don't roll")
    def sgn(x):
        return f"{'+' if x > 0 else ''}{_f(x, 1)}"
    if no:
        adj = {"ok": "no", "why": " · ".join(no)}
    elif ok(c.get("reshape_from")) and dte <= c["reshape_from"]:
        adj = {"ok": "no", "why": f"{dte} DTE: no adjustments at {c['reshape_from']} DTE or less; "
                                  f"the target, the stop or the {c.get('time_dte')} DTE exit decides"}
    elif win and not win["open"]:
        adj = {"ok": "wait", "why": f"{win['day']} isn't a window day: look again on {win['next']}"}
    elif band and not ok(dl):
        adj = {"ok": "?", "why": f"delta unknown until every leg is priced: the rule adjusts only beyond ±{band:g} deltas a lot"}
    elif band and abs(dl) <= band:
        adj = {"ok": "no", "why": f"delta {sgn(dl)} a lot, inside ±{band:g}: nothing to adjust"}
    elif dte <= 10:
        adj = {"ok": "reduce", "why": f"{dte} DTE: only adjustments that reduce risk; otherwise let the target, stop or time stop decide"}
    elif dte <= 21:
        adj = {"ok": "roll out", "why": f"{dte} DTE: inside 10–21, roll out to a new expiry or close; no reshaping"}
    else:
        head = f"delta {sgn(dl)} a lot, beyond ±{band:g}" if band else ("red" if p < 0 else "moved")
        adj = {"ok": "yes", "why": f"{head}{f', {und} {_pct(move)} from entry' if ok(move) else ''}, {dte} DTE"}
    if c.get("rollout_only") and adj["ok"] == "yes":
        adj = {"ok": "roll out", "why": adj["why"] + ": roll out to a later expiry, same lots. No reshaping in this expiry (tested 5 Dec: it lost money)"}
    adj["vs"] = f"{_pct(p)}{f', delta {sgn(dl)} a lot' if ok(dl) else ''}" if band else vs
    if c.get("rollout_only") and adj["ok"] != "no":
        how = "roll out in time, same lots; never reshape in the same expiry; new risk is a new id"
    elif adj["ok"] != "no":
        if ok(move) and move >= 1.5:
            how = "roll the shorts up, same lots; new risk is a new id" if c.get("same_lots") else "roll the shorts up or add a call side"
        elif ok(move) and move <= -1.5 and dte > 21:
            how = "roll out in time; don't roll the shorts down"
        else:
            how = "roll out in time or reduce; reshaping in the same expiry is a coin flip"
    return adj, how


GONE = "Its options have expired since the last reading. It leaves the list with the next one from TWS."


def plans(trades: list[dict], now: datetime, saved: dict | None = None, stats: dict | None = None) -> list[dict]:
    """Every open trade with a card or a saved plan, most urgent first."""
    # from: od web/risk.js:486 (planView ordering)
    from .capital import pace_of
    out = []
    for raw in trades:
        t = prep(raw, now)
        if not t["priced"]:
            continue
        pace_of(t, now, stats)
        key = trade_key(t)
        p = plan_of(t, now, (saved or {}).get(key), (stats or {}).get("speed"))
        if p and t["last_exp"] < now:       # the book is older than its options (TWS closed since): nothing is left to close
            p |= {"act": "marks", "label": "Expired", "why": GONE, "pri": PRI["marks"], "how": ""}
        if p:
            out.append({"key": key, "id": t.get("id"), "name": t.get("name"), "account": t.get("account"),
                        "underlying": t.get("underlying"), "strategy": t.get("strategy"), "total_pct": t["total_pct"],
                        "pnl_now": t["pnl_now"], "unquoted": t.get("unquoted") or [], "spot": t["spot"], "entered": t.get("entered"),
                        "dit": t.get("dit_now"), "expiries": sorted({x["expiry"] for x in t["legs"]}), "plan": p})
    return sorted(out, key=lambda r: (r["plan"]["pri"], r["total_pct"] if ok(r["total_pct"]) else 0))


def unpriced(trades: list[dict], now: datetime) -> list[dict]:
    """Open trades the plans can't be computed for, with the reason: shown, never dropped silently."""
    out = []
    for raw in trades:
        t = prep(raw, now)
        why = t.get("unpriced_why") if not t["priced"] else (
            "no usable margin (ONE has none for it), so its P&L as a % of margin (and its plan) can't be stated"
            if card_for(t, None) and not ok(t.get("total_pct")) else None)  # Codex on #17: never dropped silently
        if why:
            out.append({"id": t.get("id"), "name": t.get("name"), "account": t.get("account"),
                        "strategy": t.get("strategy"), "entered": t.get("entered"), "dit": t.get("dit_now"), "why": why})
    return out


def trade_key(t: dict) -> str:
    """Stable plan key: alias + ONE trade id (or the trade's own id)."""
    return t.get("key") or f"{t.get('account')}#{t.get('trade_id') or t.get('id')}"


class PlanStore:
    """Your saved plan values per trade (SQLite risk_trade_plans)."""

    FIELDS = ("target_pct", "decide_pct", "stop_pct", "time_dte", "adjust", "notes")

    def __init__(self, con: sqlite3.Connection, lock: threading.RLock):
        self.con, self.lock = con, lock

    def all(self) -> dict:
        with self.lock:
            return {r["trade_key"]: dict(r) for r in self.con.execute("SELECT * FROM risk_trade_plans")}

    def get(self, key: str) -> dict | None:
        with self.lock:
            r = self.con.execute("SELECT * FROM risk_trade_plans WHERE trade_key=?", (key,)).fetchone()
        return dict(r) if r else None

    def save(self, key: str, values: dict, now: datetime | None = None) -> dict:
        """Upsert; a field left out keeps its value, a field sent as None goes back to the card."""
        err = validate(values)
        if err:
            return {"error": err}
        cur = self.get(key) or {}
        row = {f: values[f] if f in values else cur.get(f) for f in self.FIELDS}
        stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
        with self.lock:
            self.con.execute(
                "INSERT INTO risk_trade_plans (trade_key, target_pct, decide_pct, stop_pct, time_dte, adjust, notes, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(trade_key) DO UPDATE SET target_pct=excluded.target_pct,"
                " decide_pct=excluded.decide_pct, stop_pct=excluded.stop_pct, time_dte=excluded.time_dte,"
                " adjust=excluded.adjust, notes=excluded.notes, updated_at=excluded.updated_at",
                (key, *[row[f] for f in self.FIELDS], stamp))
            self.con.commit()
        return self.get(key)

    def delete(self, key: str) -> bool:
        with self.lock:
            n = self.con.execute("DELETE FROM risk_trade_plans WHERE trade_key=?", (key,)).rowcount
            self.con.commit()
        return n > 0


def validate(v: dict) -> str | None:
    unknown = set(v) - set(PlanStore.FIELDS)
    if unknown:
        return f"Unknown plan field: {', '.join(sorted(unknown))}."
    for k in ("target_pct", "decide_pct", "stop_pct"):
        x = v.get(k)
        if x is not None and (not ok(x) or abs(x) > 100):
            return f"{k} is a % of margin between −100 and 100."
    if v.get("target_pct") is not None and v["target_pct"] <= 0:
        return "The target is above 0%."
    if v.get("stop_pct") is not None and v["stop_pct"] >= 0:
        return "The stop is below 0%."
    if (v.get("decide_pct") is not None and v.get("stop_pct") is not None and v["decide_pct"] <= v["stop_pct"]):
        return "The decide line sits above the stop."
    x = v.get("time_dte")
    if x is not None and (not isinstance(x, int) or isinstance(x, bool) or not 0 <= x <= 365):
        return "The time stop is a whole number of DTE, 0 to 365."
    if v.get("adjust") is not None and v["adjust"] not in ("gated", "one", "never"):
        return "adjust is gated, one or never."
    if v.get("notes") is not None and (not isinstance(v["notes"], str) or len(v["notes"]) > 2000):
        return "Notes are text, up to 2,000 characters."
    return None
