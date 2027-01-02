"""The plan itself: a list of rules with their numbers, a calendar and the prices that matter.

Index trades take their numbers from the strategy card (risk/plans.CARDS), stock trades from the shape's exit rules
(stocks/trade_stand). A shape the hub has no rule for gets a general guide, and says so. His own values win over all three.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from trading_hub.core import calendar, clock
from trading_hub.modeler import figures as F  # noqa: N812
from trading_hub.risk import model as M  # noqa: N812
from trading_hub.risk import plans
from trading_hub.stocks import trade_stand as TS  # noqa: N812

VERSION = 1
FAMILY = {"a14": "A14", "f49": "F49", "put_bwb": "Put BWB", "fly": "Allantis", "put_cal": "TimeEdge", "call_cal": "TimeEdge"}   # review/signals.INDEX_CARDS
TESTED = "tested in the hub's backtests"
CARD = "your strategy card (judgement)"
GENERAL = "a general guide, not a rule the hub has tested"
YOURS = "your own value"
# from the notes on each card (docs/research/EXITS.md): the stop, target and time exits of these three were tested; the others are judgement
CARD_TESTED = ("A14", "Put BWB")
GEN_TAKE, GEN_STOP, GEN_DTE = 50, 50, 21      # general guide: % of the most it can make, % of the most it can lose, days left
NAKED_STOP = 2                                # general guide, a credit with no cap on its loss: out at this many times the credit
ENTER_IF = {
    "zebra": "The stock is above its 50-day average or has just broken out, and Find ideas shows no red gate.",
    "call_spread": "The stock is above its 50-day average or has just broken out, and Find ideas shows no red gate.",
    "diagonal": "The stock is in an uptrend above its 200-day average. A pullback of 1-3 days is a better entry than a jump.",
    "short_put": "A stock you would be happy to own at the strike, above its 50-day average.",
    "put_spread": "The stock is above its 50-day average and the short strike is below support.",
    "A14": "Friday, 42-56 days to expiry, and Today says go. No more than 4 open per index and account.",
    "Put BWB": "The board shows it as allowed today: the verdict and the VIX/VIX3M gate both pass.",
    "F49": "Friday, the expiry nearest 49 days, and Today says go.",
    "Allantis": "The board shows the fly + call diagonal as allowed today.",
    "Flyagonal": "You have your own reason: the hub doesn't scan for this one and has not tested it.",
    "HV7": "SPX is down 2% or more on the day with VIX at 27 or more. The hub's test showed no edge in it.",
    "calendar": "VIX/VIX3M is under 0.90, the index is above its 20-day average, and no big release comes within 3 days.",
}
CALENDARS = ("TimeEdge", "Triple Cal", "TimeZone")


def _rule(rid: str, kind: str, title: str, do: str, tag: str, **kw) -> dict:
    return {"id": rid, "kind": kind, "title": title, "do": do, "tag": tag, "hard": False, "usd": None, "pct": None, "of": None, "price": None, "date": None,
            "dte": None, "ratio": None, **kw}


def _days(n) -> str:
    return "1 day" if n == 1 else f"{n} days"


def session_on_or_before(d: date) -> date:
    return d if calendar.is_trading_day(d) else calendar.previous_trading_day(d)


def money(x: float | None) -> str:
    return "?" if x is None else f"${abs(x):,.0f}"


def legs_words(legs: list[dict]) -> list[dict]:
    """Bought legs first, each with its size, strike and date."""
    out = [{"qty": int(x["qty"]), "strike": x["strike"], "right": x["right"], "expiry": x["expiry"], "price": x.get("open_price")} for x in legs]
    return sorted(out, key=lambda x: (x["qty"] < 0, x["expiry"], x["strike"]))


def worst_best(parts: list[F.Part] | None, spot: float | None) -> dict:
    if not parts or not spot:
        return {"max_gain": None, "max_loss": None, "breakevens": [], "known": False}
    end = min(p.first for p in parts)
    return {**{k: v for k, v in F.outcome(parts, end, spot).items() if k != "legs"}, "known": True}


def price_at(parts: list[F.Part] | None, spot: float | None, now: datetime, usd: float | None) -> dict:
    """{dn, up}: the prices below and above where the trade would stand at `usd` if the move happened today; None when it never does."""
    out: dict = {"dn": None, "up": None}
    if not parts or not spot or usd is None:
        return out
    f = lambda s: sum(p.pnl(s, now) for p in parts) - usd  # noqa: E731
    here = f(spot)
    for side, sign in (("dn", -1), ("up", 1)):
        a, ya = spot, here
        for i in range(1, 61):
            b = spot * (1 + sign * 0.01 * i)
            if b <= 0:
                break
            yb = f(b)
            if (ya >= 0) != (yb >= 0):
                for _ in range(30):
                    m = (a + b) / 2
                    a, b = (m, b) if (f(m) >= 0) == (ya >= 0) else (a, m)
                out[side] = round((a + b) / 2, 2)
                break
            a, ya = b, yb
    return out


def _index_rules(t: dict, c: dict, card: str, margin: float | None, first: date, dte0: int | None, entered: date, own: dict) -> tuple[list[dict], list[dict]]:
    """(exits, on the way) of an index card. `own`: the values that are his, so they say so."""
    und, ex, mg = t["underlying"], [], []
    base = TESTED if card in CARD_TESTED else CARD
    tag = lambda k: YOURS if own.get(k) is not None else base  # noqa: E731
    usd = lambda p: None if margin is None or p is None else margin * p / 100  # noqa: E731
    if c.get("tp") is not None:
        ex.append(_rule("target", "target", f"Take profit at +{c['tp']:g}% of margin", "Close the whole trade. Put the closing order in TWS as good-till-cancelled right after you are filled.",
                        tag("target_pct"), usd=usd(c["tp"]), pct=c["tp"], of="margin"))
    if c.get("stop") is not None:
        line = plans._line(c.get("stop_ivts"), und)
        ex.append(_rule("stop", "stop", f"Hard stop at {c['stop']:g}% of margin".replace("-", "−"), "Close the whole trade today. No adjustment." + (
            f" On {und} it counts only when VIX/VIX3M closes at {line:.2f} or more; with a calm curve you hold." if line else ""),
            tag("stop_pct"), hard=True, usd=usd(c["stop"]), pct=c["stop"], of="margin", ratio=line))
    if c.get("below_shorts"):
        k = max((x["strike"] for x in t["legs"] if x["qty"] < 0 and x["right"] == "P"), default=None)
        ex.append(_rule("close", "close", "Close below the short strike", f"{und} closes the day below {k:g}: exit in the next session." if k else "Exit on a close below the short strike.",
                        base, hard=True, price=k))
    if c.get("stop") is None and not c.get("below_shorts"):
        ex.append(_rule("nostop", "none", "No loss stop on this card", "Every stop tested made this strategy worse, so the size is the stop: never hold more than you can lose in full.", base))
    if (line := plans._line(c.get("regime_exit"), und)) is not None:
        ex.append(_rule("market", "market", f"Market turns: VIX/VIX3M at {line:.2f} or more", "Near-term fear " + ("is above" if line >= 1 else "has caught up with") + " three-month fear, which hurts this trade. Close it at the day's prices.", base,
                        hard=True, ratio=line))
    if c.get("time_dte") is not None:
        d = session_on_or_before(first - timedelta(days=int(c["time_dte"])))
        ex.append(_rule("time", "time", f"Time is up at {_days(c['time_dte'])} to expiry", "Close it, win or lose.", tag("time_dte"), hard=True, date=d.isoformat(), dte=c["time_dte"]))
    elif c.get("time_frac") is not None and dte0:
        held = -int(-c["time_frac"] * dte0 // 1)
        d = session_on_or_before(entered + timedelta(days=held))
        ex.append(_rule("time", "time", "Time is up after two thirds of its days", "Close it, win or lose.", base, hard=True, date=d.isoformat(), dte=(first - d).days))
    if c.get("max_days") is not None:
        d = session_on_or_before(entered + timedelta(days=int(c["max_days"])))
        ex.append(_rule("days", "time", f"Out by day {c['max_days']} in the trade", "Close it: these trades gave back their profit after that.", base, hard=True, date=d.isoformat()))
    if c.get("decide") is not None:
        do = ("Hold to the stop, or roll the whole trade out in time with the same lots. Never reshape it in the same expiry." if c.get("rollout_only")
              else "Adjust if the rules on Manage allow it, " + ("else hold to the stop." if c.get("hold_past_decide") else "else close."))
        mg.append(_rule("decide", "decide", f"Decide at {c['decide']:g}% of margin".replace("-", "−"), do, tag("decide_pct"), usd=usd(c["decide"]), pct=c["decide"], of="margin"))
    adjust = {"never": "Never adjust it. Only the exits below decide.", "one": "One adjustment is allowed in its life. The next breach means exit.",
              "gated": ("Adjust only when its delta is beyond ±3 a lot, and only with more than 21 days left." if c.get("delta_band") else "Adjust only while it loses, never a winner, and only with more than 21 days left."),
              "your call": "The hub has no adjusting rule for this one. Whatever you change, the stop counts the whole trade, with what earlier legs made or lost."}[c["adjust"]]
    mg.append(_rule("adjust", "adjust", "Adjusting", adjust, tag("adjust")))
    if c.get("pace"):
        mg.append(_rule("pace", "pace", "Too slow", "If it earns less a day than your trades usually do, close it on the first green day and free the margin.", base))
    return ex, mg


def _stock_rules(t: dict, kind: str, lo: dict | None, s: dict | None, first: date, own: dict, line: dict | None) -> tuple[list[dict], list[dict]]:
    ex, mg, cost = [], [], sum(x["qty"] * M.MULT * (x.get("open_price") or 0) for x in t["legs"])
    priced = all(x.get("open_price") is not None for x in t["legs"])
    lots = abs(s["qty"]) if s else abs(lo["qty"]) if lo else 1
    target = stop = None
    if kind == "call_spread":
        most = (s["strike"] - lo["strike"]) * M.MULT * lots - cost
        a, b = TS.SPREAD_TAKE
        target = _rule("target", "target", f"Take profit at {a}% of the most it can make", f"Close the whole spread. {a}-{b}% is enough: the last part takes the longest.", CARD,
                       usd=most * a / 100 if priced and most > 0 else None, pct=a, of="the most it can make")
        ex.append(_rule("nostop", "none", "What you paid is the stop", "The most it can lose is the debit. The stock's exit line and the date below get you out before that.", CARD, usd=-cost if priced else None))
    elif kind in ("short_put", "put_spread"):
        target = _rule("target", "target", f"Take profit at {TS.PUT_TAKE}% of the credit", "Buy it back. Put the order in TWS as good-till-cancelled right after you are filled.", CARD,
                       usd=-cost * TS.PUT_TAKE / 100 if priced and cost < 0 else None, pct=TS.PUT_TAKE, of="the credit")
        ex.append(_rule("strike", "close", "Close below the short strike", f"The stock closes the day below {s['strike']:g}: close it, or roll it out for a credit. Never roll down for a debit.", CARD,
                        hard=True, price=s["strike"]))
    elif kind == "zebra":
        target = _rule("target", "target", "No fixed target", "It moves like 100 shares. Take it where you would sell the shares, or set your own number.", CARD)
        ex.append(_rule("strike", "close", "Close at or below the long strike", f"The stock closes the day at {lo['strike']:g} or lower: close it, and open a new one nearer the price only if the chart still holds.",
                        CARD, hard=True, price=lo["strike"]))
    elif kind == "diagonal":
        paid = lo["open_price"] * M.MULT * lo["qty"] if lo.get("open_price") else None
        a, b = TS.CAMPAIGN_TAKE
        target = _rule("target", "target", f"Take profit at +{a}% of the long call's cost", f"Close both legs. +{a}-{b}% for the whole trade, past rolls counted.", CARD, usd=None if paid is None else paid * a / 100, pct=a, of="the long call's cost")
        stop = _rule("stop", "stop", f"Hard stop at {TS.CAMPAIGN_STOP}% of the long call's cost".replace("-", "−"), "Close both legs. Don't sell another call to repair it.", CARD, hard=True,
                     usd=None if paid is None else paid * TS.CAMPAIGN_STOP / 100, pct=TS.CAMPAIGN_STOP, of="the long call's cost")
        near = date.fromisoformat(s["expiry"])
        d0, d1 = (session_on_or_before(near - timedelta(days=x)) for x in (TS.ROLL_DTE[1], TS.ROLL_DTE[0]))
        mg.append(_rule("roll", "roll", "Roll the short call", f"When {TS.ROLL_LEFT[0]}-{TS.ROLL_LEFT[1]}% of its time value is left, or {TS.ROLL_DTE[1]} to {TS.ROLL_DTE[0]} days before it expires, whichever comes first. "
                        "Manage shows which strike and date.", CARD, date=d1.isoformat(), start=d0.isoformat(), dte=TS.ROLL_DTE[0]))
    else:
        return [], []
    limit = {"zebra": TS.TIME_DTE, "call_spread": TS.TIME_DTE, "short_put": TS.PUT_DTE, "put_spread": TS.PUT_DTE}.get(kind)
    if own.get("time_dte") is not None:
        limit = own["time_dte"]
    if limit is not None:
        d = session_on_or_before(first - timedelta(days=int(limit)))
        do = "Close it, or roll it to a later date if the chart still holds." if kind == "zebra" else "Close it, win or lose."
        ex.append(_rule("time", "time", f"Time is up at {_days(limit)} to expiry", do, YOURS if own.get("time_dte") is not None else CARD, hard=True, date=d.isoformat(), dte=limit))
    if line and line.get("line") is not None and not line.get("short"):
        ex.append(_rule("chart", "chart", f"The stock breaks its exit line at {line['line']:g}", f"A daily {line.get('line_basis') or 'close below its line'}: get out of the trade. "
                        + (f"{line['hard']:g} (the 200-day average) is the last line." if line.get("hard") is not None else ""), "the 50-day trail is tested on stocks; the other lines are judgement", price=line["line"], last=line.get("hard")))
    if own.get("target_usd") is not None:
        target = _rule("target", "target", f"Take profit at {money(own['target_usd'])}", "Close the whole trade.", YOURS, usd=own["target_usd"])
    if own.get("stop_usd") is not None:
        stop = _rule("stop", "stop", f"Hard stop at a loss of {money(own['stop_usd'])}", "Close the whole trade today.", YOURS, hard=True, usd=-abs(own["stop_usd"]))
        ex = [x for x in ex if x["id"] != "nostop"]
    return [x for x in (target, stop) if x] + ex, mg


def general_values(best: float | None, worst: float | None, cost: float | None, dte: int) -> dict:
    """The general guide's numbers for a shape with no rule of its own: {target_usd, stop_usd, time_dte}. No target when it can't make
    money, and no stop when nothing caps the loss and there is no credit to measure one by: the plan then says so and asks for his."""
    credit = -cost if cost is not None and cost < 0 else None
    target = best * GEN_TAKE / 100 if best is not None else credit * GEN_TAKE / 100 if credit else cost
    stop = -worst * GEN_STOP / 100 if worst is not None else credit * NAKED_STOP if credit else None
    return {"target_usd": None if target is None or target < 1 else round(target), "stop_usd": None if stop is None else round(stop),
            "time_dte": GEN_DTE if dte >= 35 else max(1, round(dte / 3))}


def _general_rules(first: date, own: dict, auto: dict, mine: bool, known: bool = False) -> list[dict]:
    v, tag = {**auto, **{k: x for k, x in own.items() if x is not None}}, lambda k: YOURS if mine and own.get(k) is not None and own.get(k) != auto.get(k) else GENERAL  # noqa: E731
    ex = []
    if (v.get("target_usd") or 0) > 0:      # a plan saved before 24 Dec 2026 can hold one below zero
        ex.append(_rule("target", "target", f"Take profit at {money(v['target_usd'])}", "Close the whole trade.", tag("target_usd"), usd=v["target_usd"]))
    elif known:
        ex.append(_rule("notarget", "none", "No profit to wait for", "By the model it makes no money at any price at its first expiry. Close it, change it, or set your own target.", GENERAL))
    if v.get("stop_usd") is None and known:
        ex.append(_rule("nostop", "none", "Nothing caps the loss and there is no stop", "The hub has no tested number for this one and doesn't make one up. Set your own stop before you send it.", GENERAL))
    if v.get("stop_usd") is not None:
        ex.append(_rule("stop", "stop", f"Hard stop at a loss of {money(v['stop_usd'])}", "Close the whole trade today.", tag("stop_usd"), hard=True, usd=-abs(v["stop_usd"])))
    if v.get("time_dte") is not None:
        d = session_on_or_before(first - timedelta(days=int(v["time_dte"])))
        ex.append(_rule("time", "time", f"Time is up at {_days(v['time_dte'])} to expiry", "Close it, win or lose.", tag("time_dte"), hard=True, date=d.isoformat(), dte=v["time_dte"]))
    return ex


def _enter(t: dict, key: str, legs: list[dict], fill: dict | None, now: datetime, held: bool) -> list[dict]:
    """When, only if, what and at what price."""
    out = [] if held else [{"id": "when", "label": "When", "text": "Last hour, 3 to 4 PM New York" + (", on a half day 12 to 1 PM." if calendar.is_early_close(clock.us_date(now)) else ".")}]
    only = ENTER_IF.get("calendar" if key in CALENDARS else key)
    out.append({"id": "if", "label": "Only if", "text": only or "You have a reason you can write down. The hub has no entry rule for this structure."})
    if fill and not held:
        kind = "Pay" if fill["mid"] >= 0 else "Get"
        nat = fill.get("natural")
        # a wide market can turn a credit into a cost: then there is no "never less than", only the mid or nothing
        end = "." if nat is None else f". Never {'more' if kind == 'Pay' else 'less'} than {abs(nat):.2f}." if (nat >= 0) == (kind == "Pay") else ", or leave it. Filled at once it would cost " + f"{abs(nat):.2f}."
        out.append({"id": "price", "label": "Price", "text": f"{kind} {abs(fill['mid']):.2f} a share or better, a limit order at the mid" + end})
    return out


def build(t: dict, *, parts: list[F.Part] | None, spot: float | None, now: datetime, margin: float | None = None, fill: dict | None = None, own: dict | None = None,
          line: dict | None = None, events: dict | None = None, macro: list[dict] | None = None, held: bool = False, auto: dict | None = None, light: bool = False) -> dict:
    """The plan of one trade.

    `t`: {strategy, underlying, legs [{qty, strike, right, expiry, open_price}], entered (ISO) | None, entry_dte}; a card key ("a14") or its
    name ("A14") both work. `parts`: the same trade priced (modeler/figures.Part), None when it can't be. `margin`: what the card's
    percentages are of. `own`: his values, {target_usd, stop_usd, time_dte} for stocks, plans.PlanStore's row for an index card.
    `line`: the stock's exit line (exits.held_plan). `macro`: big US releases [{date, title}].
    `auto`: the general guide's numbers fixed when the trade was made. `light`: without the prices each line would be reached at."""
    own, und = own or {}, str(t.get("underlying") or "").upper()
    legs = M.normalise({"id": None, "underlying": und, "legs": t["legs"]})["legs"]
    t = {**t, "underlying": und, "legs": legs}
    today, index = clock.us_date(now), und in M.AM_ROOTS
    first, last = (date.fromisoformat(f(x["expiry"] for x in legs)) for f in (min, max))
    entered = date.fromisoformat(t["entered"]) if t.get("entered") else today
    dte0 = t.get("entry_dte") if t.get("entry_dte") is not None else (first - entered).days
    o = worst_best(parts, spot)
    priced = all(x.get("open_price") is not None for x in legs)
    cost = sum(x["qty"] * M.MULT * x["open_price"] for x in legs) if priced else None
    card = FAMILY.get(t.get("strategy") or "", t.get("strategy") or "")
    kind, lo, s = ("index", None, None) if index else TS.shape_of(legs)
    key, guide = card if index else kind, auto
    auto = None
    c = plans.card_for({"strategy": card, "underlying": und, "entry_dte": dte0}, own) if index else None
    if c:
        ex, mg = _index_rules(t, c, card, margin, first, dte0, entered, own)
    else:
        ex, mg = _stock_rules(t, kind, lo, s, first, own, line) if not index else ([], [])
    basis = "card" if ex else "general"
    if not ex:
        auto = guide or general_values(o["max_gain"] if o["known"] else None, o["max_loss"] if o["known"] else None, cost, (first - entered).days)
        ex, mg = _general_rules(first, own, auto, True, o["known"]), []
        if line and line.get("line") is not None and not line.get("short") and any(x["right"] == "C" and x["qty"] > 0 for x in legs):
            ex.append(_rule("chart", "chart", f"The stock breaks its exit line at {line['line']:g}", f"A daily {line.get('line_basis') or 'close below its line'}: get out of the trade.", GENERAL, price=line["line"]))
    ev = events or {}
    short = any(x["qty"] < 0 for x in legs)
    in_life = lambda d: d and today.isoformat() <= str(d)[:10] <= last.isoformat()  # noqa: E731
    if in_life(ev.get("earnings")):
        d = session_on_or_before(date.fromisoformat(str(ev["earnings"])[:10]) - timedelta(days=1))
        mg.append(_rule("earnings", "event", "Earnings before it expires", ("Close or roll the short option before the report: a gap can jump over every stop." if short else "Close it before the report, or accept that a gap can jump over every stop."),
                        "judgement", hard=True, date=max(d, today).isoformat(), event=str(ev["earnings"])[:10]))
    elif not index and ev.get("earnings_unknown"):
        mg.append(_rule("earnings", "event", "Earnings date unknown", "Look it up before you trade: a gap can jump over every stop.", "judgement"))
    div = (ev.get("dividend") or {}).get("date")
    if in_life(div) and any(x["qty"] < 0 and x["right"] == "C" for x in legs):
        d = session_on_or_before(date.fromisoformat(str(div)[:10]) - timedelta(days=1))
        mg.append(_rule("dividend", "event", "Ex-dividend before it expires", "If the short call is in the money with less time value than the dividend, roll it or buy it back by the day before.", "judgement", date=max(d, today).isoformat(), event=str(div)[:10]))
    here = sum(p.pnl(spot, now) for p in parts) if parts and spot and not light else None
    for r in [*mg, *ex]:        # a line already passed has no price to wait for
        if here is not None and r["usd"] and r["kind"] in ("target", "stop", "decide") and here / r["usd"] < 1:
            r["at"] = price_at(parts, spot, now, r["usd"])
    lots = max(1, min(int(abs(x["qty"])) for x in legs))
    for r in ex:
        if r["kind"] in ("target", "stop") and r["usd"] is not None and cost is not None and not held:
            v = (cost + r["usd"]) / (M.MULT * lots)
            r["close_at"] = {"side": "sell" if v >= 0 else "buy", "price": round(abs(v), 2)}
    return {"v": VERSION, "ticker": und, "strategy": t.get("strategy"), "key": key, "name": card if c else {**TS.NAMES, "index": "custom"}.get(kind, kind), "basis": basis, "index": index,
            "enter": _enter(t, key, legs, fill, now, held), "manage": mg, "exits": ex, "auto": auto, "own": {k: v for k, v in own.items() if v is not None and k in ("target_usd", "stop_usd", "time_dte", "target_pct", "stop_pct", "decide_pct")},
            "entered": entered.isoformat(), "today": today.isoformat(), "first": first.isoformat(), "last": last.isoformat(), "dte": (first - today).days, "margin": margin, "cost": cost, "lots": lots,
            "legs": legs_words(legs), "max_gain": o["max_gain"], "max_loss": o["max_loss"], "known": o["known"], "breakevens": o["breakevens"], "spot": spot,
            "marks": calendar_of(entered, today, first, last, [*mg, *ex], macro or []), "prices": prices_of(legs, spot, o["breakevens"], [*mg, *ex])}


def calendar_of(entered: date, today: date, first: date, last: date, rules: list[dict], macro: list[dict]) -> list[dict]:
    """Every dated thing in the trade's life, oldest first: {date, kind, label, hard, start}."""
    out = [{"date": entered.isoformat(), "kind": "enter", "label": "Enter" if entered == today else "Entered", "hard": False}]
    out += [{"date": r["date"], "kind": r["kind"], "label": {"time": "Out by", "roll": "Roll by"}.get(r["kind"], r["title"].split(" before")[0]), "hard": r["hard"], "start": r.get("start"), "event": r.get("event"), "rule": r["id"]}
            for r in rules if r.get("date")]
    out += [{"date": m["date"], "kind": "macro", "label": m["title"], "hard": False} for m in macro if today.isoformat() <= m["date"] <= first.isoformat()]
    out.append({"date": first.isoformat(), "kind": "expiry", "label": "Expires" if first == last else "Short leg expires", "hard": False})
    if last > first:
        out.append({"date": last.isoformat(), "kind": "expiry", "label": "Long leg expires", "hard": False})
    return sorted(out, key=lambda x: (x["date"], x["kind"] == "expiry"))


def prices_of(legs: list[dict], spot: float | None, breakevens: list[float], rules: list[dict]) -> list[dict]:
    """The prices of the stock or index that matter, highest first: {price, kind, label}."""
    out = [] if spot is None else [{"price": spot, "kind": "spot", "label": "Now"}]
    seen: dict = {}
    for x in legs:
        seen[(x["strike"], x["right"])] = seen.get((x["strike"], x["right"]), 0) + x["qty"]
    out += [{"price": k, "kind": "short" if q < 0 else "long", "label": f"{'Short' if q < 0 else 'Long'} {k:g}{r}"} for (k, r), q in seen.items() if q]
    out += [{"price": b, "kind": "breakeven", "label": "Breakeven"} for b in breakevens]
    for r in rules:
        if r["kind"] == "chart":
            out.append({"price": r["price"], "kind": "chart", "label": "Exit line (daily close)"})
            if r.get("last") is not None:
                out.append({"price": r["last"], "kind": "chart", "label": "200-day average"})
        for side in ("dn", "up"):
            if (p := (r.get("at") or {}).get(side)) is not None and r["kind"] in ("target", "stop"):
                out.append({"price": p, "kind": r["kind"], "label": f"{'Target' if r['kind'] == 'target' else 'Stop'} if today"})
    return sorted(out, key=lambda x: -x["price"])
