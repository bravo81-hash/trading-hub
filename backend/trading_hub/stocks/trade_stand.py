"""Where each held stock/ETF option trade stands (23 Dec 2026, Bhavik's pick from the Options Goddess page review).

One entry per open ONE trade: total P&L with everything already realised in it (past rolls, commissions), breakeven with
those included, days left, and the hub's own exit rules for that shape (exits.STRUCTURE_RULES).
No new rules: the thresholds are the ones already written on the cards, and all of them are judgement, not backtested.

P&L uses the market's bid/ask midpoint only. A leg without one, a leg IBKR no longer holds or an unknown realised P&L
makes the figures and the P&L rules missing, never zero and never "fine". Nothing here changes a held status or places
an order, and nothing is fetched. Third review, 23 Dec 2026:
- a rule about closes is judged on the last finished close, with its date, never on the price now;
- a rule about P&L is judged only on option prices that are not old (one session limit, `old_marks`);
- a profit rule counts what past rolls already lost or made.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from trading_hub.core import calendar, clock, freshness
from trading_hub.risk import model as M

ok = M.ok
TIME_DTE = 21                    # ZEBRA and call spread: out (or rolled) by about 21 days
PUT_DTE = 7                      # short puts: closed with 7 days left
SPREAD_TAKE = (50, 75)           # call spread: % of the maximum profit
PUT_TAKE = 50                    # short put: % of the credit
ROLL_LEFT, ROLL_DTE = (10, 20), (5, 7)      # diagonal's short: % of its price left, days left
CAMPAIGN_TAKE, CAMPAIGN_STOP = (50, 100), -30   # diagonal: % of the long call's cost
ORDER = {"fired": 0, "soon": 1, "missing": 2, "ok": 3}
NAMES = {"zebra": "ZEBRA", "call_spread": "bull call spread", "diagonal": "call diagonal", "short_put": "short put",
         "put_spread": "bull put spread", "other": "other shape"}
NOT_LIVE = ("frozen", "delayed", "delayed frozen", "prior close")   # TWS's own words for a price that isn't moving with the market
MATERIAL = 0.05                  # past rolls count in a profit rule from 5% of what the rule measures; below that it is commissions
TAG = "judgement (the card's own rule, not backtested)"


def norm(ticker) -> str:
    return str(ticker or "").upper().strip().replace(" ", "-")


def shape_of(legs: list[dict]) -> tuple[str, dict | None, dict | None]:
    """(kind, long leg, short leg). Anything the hub has no exit rule for is 'other'."""
    longs, shorts = [x for x in legs if x["qty"] > 0], [x for x in legs if x["qty"] < 0]
    if len(shorts) != 1 or len(longs) > 1:
        return "other", None, None
    s = shorts[0]
    if not longs:
        return ("short_put", None, s) if s["right"] == "P" else ("other", None, None)
    lo, n, m = longs[0], longs[0]["qty"], -s["qty"]
    if lo["right"] != s["right"]:
        return "other", None, None
    if lo["expiry"] == s["expiry"]:
        if s["right"] == "C" and lo["strike"] < s["strike"]:
            if n == 2 * m:
                return "zebra", lo, s
            if n == m:
                return "call_spread", lo, s
        if s["right"] == "P" and lo["strike"] < s["strike"] and n == m:
            return "put_spread", lo, s
    elif s["right"] == "C" and lo["expiry"] > s["expiry"] and n == m:
        return "diagonal", lo, s
    return "other", None, None


def at_first_expiry(legs: list[dict], realised: float):
    """P&L at the first expiry as a function of the price, or None: a later leg is model-priced at its own TWS volatility."""
    first = min(x["exp_at"] for x in legs)
    if any(x["exp_at"] > first and x.get("iv_src") != "TWS" for x in legs):
        return None
    base = realised - sum(x["qty"] * M.MULT * x["open_price"] for x in legs)
    # called hundreds of times a trade: a leg that ends then is worth its intrinsic value, only a later one needs the model
    ends = [(x["qty"] * M.MULT, x["strike"], x["right"] == "C") for x in legs if x["exp_at"] == first]
    later = [x for x in legs if x["exp_at"] > first]

    def f(s: float) -> float:
        y = base + sum(q * max(s - k if call else k - s, 0.0) for q, k, call in ends) + (M.value({"legs": later}, s, first) if later else 0.0)
        return 0.0 if abs(y) < 0.005 else y       # half a cent is rounding, not a side
    return f


def grid(legs: list[dict], n: int = 400) -> list[float]:
    ks = [x["strike"] for x in legs]
    lo, hi = min(ks) * 0.01, max(ks) * 2.5
    return [lo + (hi - lo) * i / n for i in range(n + 1)]


def _edge(f, a: float, b: float, same) -> float:
    """Where f stops being `same(y)` between a (it is) and b (it isn't)."""
    for _ in range(40):
        mid = (a + b) / 2
        a, b = (mid, b) if same(f(mid)) else (a, mid)
    return (a + b) / 2


def breakevens(legs: list[dict], realised: float) -> list[float] | None:
    """Prices where the trade is flat at the first expiry, `realised` included; None when that can't be known. An empty list:
    see breakeven_none. A wing that is flat at exactly zero counts once, at the price where it ends: every price on it used
    to be listed (Gemini, 23 Dec 2026)."""
    f = at_first_expiry(legs, realised)
    if f is None:
        return None
    xs = grid(legs)
    ys = [f(x) for x in xs]
    out = []
    for i in range(len(xs) - 1):
        a, b, ya, yb = xs[i], xs[i + 1], ys[i], ys[i + 1]
        if ya * yb < 0:
            out.append(_edge(f, a, b, lambda y, up=ya > 0: (y > 0) == up and y != 0))
        elif ya == 0 and yb != 0:
            out.append(_edge(f, a, b, lambda y: y == 0))
        elif ya != 0 and yb == 0 and i + 2 < len(xs) and ys[i + 2] == 0:      # a flat stretch starts here; a single zero is counted above
            out.append(_edge(f, a, b, lambda y: y != 0))
    if len(ys) > 1 and ys[-1] == 0 and ys[-2] != 0:
        out.append(xs[-1])
    return [round(x, 2) for x in out]


def breakeven_none(legs: list[dict], realised: float) -> dict | None:
    """{short, text} for a trade that is flat nowhere in the range looked at: a bound, or the best (or worst) it can do."""
    f = at_first_expiry(legs, realised)
    if f is None:
        return None
    xs = grid(legs)
    ys = [f(x) for x in xs]
    if ys[-1] < 0 < ys[-1] - ys[-2] and ys[-1] - ys[-2] > 0.01:
        return {"short": f"above {xs[-1]:.0f}", "text": f"Breakeven is above {xs[-1]:.0f}, further than the hub looks"}
    if all(y > 0 for y in ys):
        return {"short": "any price", "text": f"With past rolls counted it makes money at any price at this expiry: at least {usd(min(ys))}"}
    if all(y < 0 for y in ys):
        return {"short": "none", "text": f"No price at this expiry gets the trade back to even: the best is {usd(max(ys))}, with past rolls counted"}
    return {"short": "none", "text": "The trade is flat at every price at this expiry"}


def usd(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.0f}"


def _chk(cid: str, state: str, text: str, basis: str = "days") -> dict:
    """`basis`: what the rule was judged on (days | close | marks), so the phone can tell which ones an old copy takes away."""
    return {"id": cid, "state": state, "text": text, "basis": basis}


def _time(dte: int, limit: int, fired: str, ok_text: str) -> dict:
    return _chk("time", "fired" if dte <= limit else "soon" if dte <= limit + 7 else "ok",
                f"{dte} days left: {fired}" if dte <= limit else
                f"{dte} days left: {fired.split(':')[0]} at {limit} days" if dte <= limit + 7 else ok_text)


def day_text(d) -> str:
    x = date.fromisoformat(str(d)[:10])
    return f"{x.day} {x:%b}"


def _strike(px: dict | None, live: float | None, k: float, at_or_below: bool, what: str, act: str) -> dict:
    """A rule about the daily close. `px`: {close, date, kind} of the last finished session; `live`: a fresh price while the
    session is open, else None. Only a finished close fires it: a price through the strike now is a warning, and a close
    that is missing, old or not in yet is said to be so."""
    def through(x: float) -> bool:
        return x <= k if at_or_below else x < k
    word = "at or below" if at_or_below else "below"
    c = (px or {}).get("close")
    behind = clock.sessions_behind(px["date"], px.get("now")) if c is not None and px.get("date") else None
    if c is None or behind is None:
        out = ("missing", f"No daily close, so the {k:g} {what} can't be checked")
    elif behind > 0:
        out = ("missing", f"The last close the hub has is from {day_text(px['date'])}, {behind} session{'s' if behind > 1 else ''} old: "
                          f"the {k:g} {what} can't be checked")
    elif px.get("kind") != "close":
        how = "saved before the close" if px.get("kind") == "early" else "of unknown time"
        out = ("soon", f"The {day_text(px['date'])} price {how} ({c:g}) is {word} the {k:g} {what}: check the close") if through(c) else (
            "missing", f"No {day_text(px['date'])} close yet; the price {how} ({c:g}) was above the {k:g} {what}")
    elif through(c):
        out = ("fired", f"Closed at {c:g} on {day_text(px['date'])}, {word} the {k:g} {what}: {act}")
    else:
        out = ("ok", f"Closed at {c:g} on {day_text(px['date'])}, above the {k:g} {what}")
    if live is not None and through(live) and out[0] in ("ok", "missing"):
        out = ("soon", f"Trading at {live:g}, {word} the {k:g} {what}: a close there means {act}" + (
            f". Last close {c:g} on {day_text(px['date'])}" if out[0] == "ok" else ". The last close isn't known"))
    return _chk("strike", *out, "close")


def _profit(got: float, base: float, realised: float | None, take: int, done: str, take_text: str, short_of: str) -> dict:
    """A profit rule for the open legs, with what past rolls did counted (third review, brief 6). `got`: % of `base` ($) the
    open legs have made. Past rolls count from MATERIAL of `base`: under that it is commissions. The rule fires only when
    the open legs and the whole trade both reach it."""
    if realised is None:
        note = " (current legs only: what past rolls made isn't in the ONE report)"
        return _chk("profit", "soon", f"{done}{note}: look before taking it", "marks") if got >= take else _chk("profit", "ok", short_of + note, "marks")
    whole = got / 100 * base + realised
    if abs(realised) < MATERIAL * base:
        return _chk("profit", "fired" if got >= take else "ok", f"{done}: {take_text}" if got >= take else short_of, "marks")
    note = f"past rolls {usd(realised)}, whole trade {usd(whole)}"
    if got >= take and whole >= take / 100 * base:
        return _chk("profit", "fired", f"{done}: {take_text}; {note}", "marks")
    if got >= take:
        return _chk("profit", "soon", f"{done} on the current legs, but not on the trade: {note}", "marks")
    return _chk("profit", "ok", f"{short_of} (current legs only; {note})", "marks")


def _checks(kind: str, lo: dict | None, s: dict | None, dte: int, px: dict | None, spot: float | None, live: float | None,
            pnl: float | None, realised: float | None, bad: str | None, own: dict | None = None) -> list[dict]:
    """The card's exit rules for one shape. `own`: his own numbers for this trade; a diagonal's campaign rule leaves out the side he set. `bad`: why no P&L rule can be judged (None when every leg has a market mid that
    isn't old). `px`, `live`: see _strike. Time value needs the price that goes with the option's mark (`spot`)."""
    out: list[dict] = []
    if kind == "zebra":
        out.append(_time(dte, TIME_DTE, "exit or roll out", f"{dte} days left; the time exit is at about {TIME_DTE}"))
        if dte > TIME_DTE:      # after that the time exit is the rule
            out.append(_strike(px, live, lo["strike"], True, "long strike", "close it, and re-open nearer the price only if the chart still holds"))
    elif kind == "call_spread":
        width = s["strike"] - lo["strike"]
        most = width - (lo["open_price"] - s["open_price"])
        if bad:
            out.append(_chk("profit", "missing", f"Profit rule not checked: {bad}", "marks"))
        elif most <= 0:
            out.append(_chk("profit", "missing", "Profit rule not checked: the entry prices leave no maximum profit", "marks"))
        else:
            got = 100 * ((lo["mid"] - s["mid"]) - (lo["open_price"] - s["open_price"])) / most
            a, b = SPREAD_TAKE
            out.append(_profit(got, most * M.MULT * lo["qty"], realised, a, f"{got:.0f}% of the maximum profit", f"take it ({a}-{b}% rule)",
                               f"{got:.0f}% of the maximum profit; take it at {a}-{b}%" if got >= 0 else
                               f"The spread is losing; the profit rule is {a}-{b}% of the maximum"))
        out.append(_time(dte, TIME_DTE, "close: don't hold the last 21 days for the full width",
                         f"{dte} days left; out before the last {TIME_DTE}"))
    elif kind in ("short_put", "put_spread"):
        credit = s["open_price"] - (lo["open_price"] if lo else 0.0)
        if bad:
            out.append(_chk("profit", "missing", f"Profit rule not checked: {bad}", "marks"))
        elif credit <= 0:
            out.append(_chk("profit", "missing", "Profit rule not checked: the entry prices show no credit", "marks"))
        else:
            got = 100 * (credit - (s["mid"] - (lo["mid"] if lo else 0.0))) / credit
            out.append(_profit(got, credit * M.MULT * -s["qty"], realised, PUT_TAKE, f"{got:.0f}% of the credit made", f"take it ({PUT_TAKE}% rule)",
                               f"{got:.0f}% of the credit made; take it at {PUT_TAKE}%" if got >= 0 else
                               f"The {'spread' if lo else 'put'} costs {1 - got / 100:.1f}x its credit to buy back; the profit rule is {PUT_TAKE}% of the credit"))
        out.append(_strike(px, live, s["strike"], False, "short strike", "close, or roll out for a credit (never down for a debit)"))
        out.append(_time(dte, PUT_DTE, "close it", f"{dte} days left; close it by {PUT_DTE}"))
    elif kind == "diagonal":
        by_time = "fired" if dte <= ROLL_DTE[0] else "soon" if dte <= ROLL_DTE[1] else "ok"
        if bad or s["mid"] is None or s["src"] != M.MID_SRC or spot is None or not s["open_price"]:
            if by_time == "ok":
                out.append(_chk("roll", "missing", f"Short call's time value not checked: {bad or 'no price for the stock from IBKR'}", "marks"))
            else:
                out.append(_chk("roll", by_time, f"Short call has {dte} days left: roll it ({ROLL_DTE[0]}-{ROLL_DTE[1]} day rule)"))
        else:
            itm = spot > s["strike"]
            left = max(s["mid"] - max(spot - s["strike"], 0.0), 0.0)
            pct = 100 * left / s["open_price"]
            # sold in the money, the price sold at held intrinsic value too, so the % left reads low: it can only ask for a look
            by_decay = "ok" if pct > ROLL_LEFT[1] else "soon" if pct > ROLL_LEFT[0] or itm else "fired"
            state = min(by_time, by_decay, key=ORDER.get)
            text = f"Short call: {left:.2f} time value left, {pct:.0f}% of the {s['open_price']:.2f} it was sold for, {dte} days left"
            out.append(_chk("roll", state, text + (": roll it" if state == "fired" else ": roll soon" if state == "soon" else
                                                   f"; roll at {ROLL_LEFT[0]}-{ROLL_LEFT[1]}% or {ROLL_DTE[0]}-{ROLL_DTE[1]} days"),
                            "days" if by_time == state != "ok" else "marks"))
        cost, mine = lo["open_price"] * M.MULT * lo["qty"], own or {}
        no_take, no_stop = mine.get("target_usd") is not None, mine.get("stop_usd") is not None
        if no_take and no_stop:
            pass
        elif bad or pnl is None or cost <= 0:
            out.append(_chk("campaign", "missing", f"Campaign target and stop not checked: {bad or 'no P&L'}", "marks"))
        else:
            got = 100 * pnl / cost
            a, b = CAMPAIGN_TAKE
            take, stop = got >= a and not no_take, got <= CAMPAIGN_STOP and not no_stop
            left = ", ".join(x for x in (None if no_take else f"target +{a}-{b}%", None if no_stop else f"stop {CAMPAIGN_STOP}%") if x)
            out.append(_chk("campaign", "fired" if take or stop else "ok",
                            f"Whole trade {got:+.0f}% of the long call's cost: " + (
                                f"take it (+{a}-{b}% rule)" if take else f"stop ({CAMPAIGN_STOP}% rule)" if stop else left), "marks"))
    return sorted(out, key=lambda c: ORDER[c["state"]])


def _own(out: list[dict], own: dict, pnl: float | None, dte: int, bad: str | None) -> list[dict]:
    """His own numbers for this trade (Trade plan, 24 Dec 2026) take the place of the card's: whole-trade dollars and days left."""
    def usd_rule(cid: str, hit, line: float, words: str) -> dict:
        if bad or pnl is None:
            return _chk(cid, "missing", f"Your {words} not checked: {bad or 'no P&L'}", "marks")
        return _chk(cid, "fired" if hit(pnl) else "ok", f"{usd(pnl)} on the whole trade; your {words} is {usd(line)}" + (": close it" if hit(pnl) else ""), "marks")
    take, stop, days = own.get("target_usd"), own.get("stop_usd"), own.get("time_dte")
    if take is not None:
        out = [c for c in out if c["id"] != "profit"] + [usd_rule("profit", lambda y: y >= take, take, "target")]
    if stop is not None:
        out = [*out, usd_rule("stop", lambda y: y <= -stop, -stop, "stop")]
    if days is not None:
        out = [c for c in out if c["id"] != "time"] + [_time(dte, days, "close it (your own date)", f"{dte} days left; your own time exit is at {days}")]
    return sorted(out, key=lambda c: ORDER[c["state"]])


def old_marks(as_of, now: datetime) -> str | None:
    """Why the option prices are too old to judge a P&L rule on, or None. The same limit the data line has for them."""
    age = getattr(freshness.sources().get("risk_marks"), "max_age", timedelta(minutes=12))
    old = clock.reading_old(as_of, age, now, before_close=age)
    return f"the option price reading {old}" if old else None


def stand(t: dict, px: dict | None, now: datetime, as_of=None) -> dict:
    """One trade. `t`: a risk.inputs trade (account is an alias). `px`: the last finished close {close, date, kind}, else
    None. `as_of`: when the marks and the stock's price were read."""
    old = old_marks(as_of, now)
    rth = calendar.is_rth(now)
    spot = t.get("spot") if ok(t.get("spot")) else None
    p = M.prep(t, now)
    legs = [{**x, "src": (x.get("mark") or {}).get("src")} for x in p["legs"]]
    kind, lo, s = shape_of(legs)
    first, last = min(x["exp_at"] for x in legs), max(x["exp_at"] for x in legs)
    dte = M.dte_of(first, now)
    out = {"id": t.get("id"), "account": t.get("account"), "name": t.get("name"), "kind": kind, "shape": NAMES[kind], "tag": TAG,
           "legs": " / ".join(f"{x['qty']:+g} {x['expiry']} {x['strike']:g}{x['right']}" for x in legs),
           "expiries": sorted({x["expiry"] for x in legs}), "dte": dte, "long_dte": M.dte_of(last, now) if last > first else None,
           "pnl": None, "pnl_pct": None, "realised": None, "breakeven": None, "breakeven_open": None, "breakeven_none": None,
           "breakeven_model": last > first, "why": None, "old": old, "delayed": False}
    unheld = [x for x in legs if x.get("mark") is None]
    unquoted = [x for x in legs if x.get("mark") is not None and (x["mid"] is None or x["src"] != M.MID_SRC)]
    still = sorted({q for x in legs if (q := (x.get("mark") or {}).get("quote")) in NOT_LIVE}) if rth else []
    if still and not old:      # read just now, but TWS itself is sending an old price
        out["old"] = old = f"TWS is sending {' and '.join(still)} prices for {'this leg' if len(legs) == 1 else 'these legs'}"
    no_entry = any(x.get("open_price") is None for x in legs)
    bad = ("a leg isn't in IBKR's positions (the ONE report may be older than your last roll)" if unheld else
           "a leg has no entry price in the ONE report" if no_entry else
           "a leg has no two-sided market quote" if unquoted else None)
    realised = None if t.get("realized_missing") or not ok(t.get("one_pnl")) else float(t["one_pnl"])
    why = bad or ("closed legs' P&L is not in the ONE report" if realised is None else None)
    if why is None:
        out["pnl"] = round(realised + sum(x["qty"] * M.MULT * (x["mid"] - x["open_price"]) for x in legs), 2)
        out["pnl_pct"] = round(100 * out["pnl"] / t["margin"], 1) if ok(t.get("margin")) and t["margin"] > 0 else None
        out["delayed"] = any((x.get("mark") or {}).get("quote") not in (None, "live") for x in legs)
    out["why"] = why
    if realised is not None:
        out["realised"] = round(realised, 2)
        if not no_entry and not unheld:
            out["breakeven"], out["breakeven_open"] = breakevens(legs, realised), breakevens(legs, 0.0)
            if out["breakeven"] == []:
                out["breakeven_none"] = breakeven_none(legs, realised)
    if no_entry or unheld:      # nothing about the open legs can be trusted: say so once instead of judging rules on them
        out["checks"] = [_chk("legs", "missing", f"Exit rules not checked: {bad}")]
    elif kind == "other" and not t.get("own_plan"):
        out["checks"] = [_chk("shape", "missing", "The shape changed since entry, so the card's exit rules no longer fit: manage it by hand"
                              if t.get("closed_legs") else "The hub has no exit rule for this shape: manage it by hand")]
    else:
        out["checks"] = _checks(kind, lo, s, dte, None if px is None else {**px, "now": now}, None if old else spot,
                                spot if rth and not old else None, out["pnl"], realised, bad or old, t.get("own_plan")) if kind != "other" else []
        if t.get("own_plan"):
            out["checks"] = _own(out["checks"], t["own_plan"], out["pnl"], dte, why or old)
            out["own"] = True
    out["state"] = min((c["state"] for c in out["checks"]), key=ORDER.get)
    return out


def by_ticker(inputs: dict | None, closes: dict[str, dict | None], now: datetime | None = None) -> dict[str, list[dict]]:
    """{ticker: [stand, ...]} for the held tickers in `closes` ({close, date, kind} of the last finished session), most urgent
    first. Demo marks never judge a real holding."""
    if not inputs or inputs.get("demo"):
        return {}
    now = now or clock.now_et()
    want = {norm(t): t for t in closes}
    out: dict[str, list[dict]] = {}
    for t in inputs.get("trades") or []:
        k = want.get(norm(t.get("underlying")))
        if k is not None and t.get("legs"):
            out.setdefault(k, []).append(stand(t, closes[k], now, inputs.get("as_of")))
    for rows in out.values():
        rows.sort(key=lambda r: (ORDER[r["state"]], r["dte"]))
    return out
