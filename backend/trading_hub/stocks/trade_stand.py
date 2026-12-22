"""Where each held stock/ETF option trade stands (23 Dec 2026, Bhavik's pick from the Options Goddess page review).

One entry per open ONE trade: total P&L with everything already realised in it (past rolls, commissions), breakeven with
those included, days left, and the hub's own exit rules for that shape (exits.STRUCTURE_RULES) checked against live marks.
No new rules: the thresholds are the ones already written on the cards, and all of them are judgement, not backtested.

P&L uses the market's bid/ask midpoint only. A leg without one, a leg IBKR no longer holds or an unknown realised P&L
makes the figures and the P&L rules missing, never zero and never "fine". Nothing here changes a held status or places
an order, and nothing is fetched.
"""
from __future__ import annotations

from datetime import datetime

from trading_hub.core import clock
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


def breakevens(legs: list[dict], realised: float) -> list[float] | None:
    """Prices where the trade is flat at the first expiry, `realised` included. A later leg is model-priced at its own TWS
    volatility; without one the answer is unknown (None). An empty list: no breakeven in the range looked at."""
    first = min(x["exp_at"] for x in legs)
    if any(x["exp_at"] > first and x.get("iv_src") != "TWS" for x in legs):
        return None
    cost = sum(x["qty"] * M.MULT * x["open_price"] for x in legs)

    def f(s: float) -> float:
        return realised - cost + M.value({"legs": legs}, s, first)
    ks = [x["strike"] for x in legs]
    lo, hi, n = min(ks) * 0.2, max(ks) * 2.5, 400
    xs = [lo + (hi - lo) * i / n for i in range(n + 1)]
    ys = [f(x) for x in xs]
    out = []
    for a, b, ya, yb in zip(xs, xs[1:], ys, ys[1:]):
        if ya == 0:
            out.append(a)
        elif ya * yb < 0:
            for _ in range(40):
                mid = (a + b) / 2
                ym = f(mid)
                a, b, ya = (mid, b, ym) if ya * ym > 0 else (a, mid, ya)
            out.append((a + b) / 2)
    return [round(x, 2) for x in out]


def _chk(cid: str, state: str, text: str) -> dict:
    return {"id": cid, "state": state, "text": text}


def _time(dte: int, limit: int, fired: str, ok_text: str) -> dict:
    return _chk("time", "fired" if dte <= limit else "soon" if dte <= limit + 7 else "ok",
                f"{dte} days left: {fired}" if dte <= limit else
                f"{dte} days left: {fired.split(':')[0]} at {limit} days" if dte <= limit + 7 else ok_text)


def _checks(kind: str, lo: dict | None, s: dict | None, dte: int, close: float | None, spot: float | None, pnl: float | None, bad: str | None) -> list[dict]:
    """The card's exit rules for one shape. `bad`: why no P&L rule can be judged (None when every leg has a market mid).
    Strike rules use the daily close; time value needs the live price that goes with the option's mark."""
    out: list[dict] = []
    if kind == "zebra":
        out.append(_time(dte, TIME_DTE, "exit or roll out", f"{dte} days left; the time exit is at about {TIME_DTE}"))
        if close is None:
            out.append(_chk("strike", "missing", "No price for the stock, so the long strike can't be checked"))
        elif close <= lo["strike"] and dte > TIME_DTE:
            out.append(_chk("strike", "fired", f"At or below the {lo['strike']:g} long strike: close it, and re-open nearer the price only if the "
                                               "chart still holds"))
        else:
            below = close <= lo["strike"]
            out.append(_chk("strike", "ok", f"Price is {'below' if below else 'above'} the {lo['strike']:g} long strike"))
    elif kind == "call_spread":
        width = s["strike"] - lo["strike"]
        most = width - (lo["open_price"] - s["open_price"])
        if bad:
            out.append(_chk("profit", "missing", f"Profit rule not checked: {bad}"))
        elif most <= 0:
            out.append(_chk("profit", "missing", "Profit rule not checked: the entry prices leave no maximum profit"))
        else:
            got = 100 * ((lo["mid"] - s["mid"]) - (lo["open_price"] - s["open_price"])) / most
            a, b = SPREAD_TAKE
            out.append(_chk("profit", "fired" if got >= a else "ok", f"{got:.0f}% of the maximum profit: take it ({a}-{b}% rule)" if got >= a else
                            f"{got:.0f}% of the maximum profit; take it at {a}-{b}%" if got >= 0 else
                            f"The spread is losing; the profit rule is {a}-{b}% of the maximum"))
        out.append(_time(dte, TIME_DTE, "close: don't hold the last 21 days for the full width",
                         f"{dte} days left; out before the last {TIME_DTE}"))
    elif kind in ("short_put", "put_spread"):
        credit = s["open_price"] - (lo["open_price"] if lo else 0.0)
        if bad:
            out.append(_chk("profit", "missing", f"Profit rule not checked: {bad}"))
        elif credit <= 0:
            out.append(_chk("profit", "missing", "Profit rule not checked: the entry prices show no credit"))
        else:
            got = 100 * (credit - (s["mid"] - (lo["mid"] if lo else 0.0))) / credit
            out.append(_chk("profit", "fired" if got >= PUT_TAKE else "ok",
                            f"{got:.0f}% of the credit made: take it ({PUT_TAKE}% rule)" if got >= PUT_TAKE else
                            f"{got:.0f}% of the credit made; take it at {PUT_TAKE}%" if got >= 0 else
                            f"The {'spread' if lo else 'put'} costs {1 - got / 100:.1f}x its credit to buy back; the profit rule is {PUT_TAKE}% of the credit"))
        out.append(_chk("strike", "missing", "No daily close, so the strike can't be checked") if close is None else
                   _chk("strike", "fired", f"Closed through the {s['strike']:g} strike: close, or roll out for a credit (never down for a debit)")
                   if close < s["strike"] else _chk("strike", "ok", f"Closed above the {s['strike']:g} strike"))
        out.append(_time(dte, PUT_DTE, "close it", f"{dte} days left; close it by {PUT_DTE}"))
    elif kind == "diagonal":
        by_time = "fired" if dte <= ROLL_DTE[0] else "soon" if dte <= ROLL_DTE[1] else "ok"
        if s["mid"] is None or s["src"] != M.MID_SRC or spot is None or not s["open_price"]:
            if by_time == "ok":
                out.append(_chk("roll", "missing", f"Short call's time value not checked: {bad or 'no price for the stock from IBKR'}"))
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
                                                   f"; roll at {ROLL_LEFT[0]}-{ROLL_LEFT[1]}% or {ROLL_DTE[0]}-{ROLL_DTE[1]} days")))
        cost = lo["open_price"] * M.MULT * lo["qty"]
        if bad or pnl is None or cost <= 0:
            out.append(_chk("campaign", "missing", f"Campaign target and stop not checked: {bad or 'no P&L'}"))
        else:
            got = 100 * pnl / cost
            a, b = CAMPAIGN_TAKE
            out.append(_chk("campaign", "fired" if got >= a or got <= CAMPAIGN_STOP else "ok",
                            f"Whole trade {got:+.0f}% of the long call's cost: " + (
                                f"take it (+{a}-{b}% rule)" if got >= a else f"stop ({CAMPAIGN_STOP}% rule)" if got <= CAMPAIGN_STOP else
                                f"target +{a}-{b}%, stop {CAMPAIGN_STOP}%")))
    return sorted(out, key=lambda c: ORDER[c["state"]])


def stand(t: dict, close: float | None, now: datetime) -> dict:
    """One trade. `t`: a risk.inputs trade (account is an alias). `close`: the held row's daily close, else None."""
    spot = t.get("spot") if ok(t.get("spot")) else None
    p = M.prep({**t, "spot": spot if spot is not None else close}, now)
    legs = [{**x, "src": (x.get("mark") or {}).get("src")} for x in p["legs"]]
    kind, lo, s = shape_of(legs)
    first, last = min(x["exp_at"] for x in legs), max(x["exp_at"] for x in legs)
    dte = M.dte_of(first, now)
    out = {"id": t.get("id"), "account": t.get("account"), "name": t.get("name"), "kind": kind, "shape": NAMES[kind], "tag": TAG,
           "legs": " / ".join(f"{x['qty']:+g} {x['expiry']} {x['strike']:g}{x['right']}" for x in legs),
           "dte": dte, "long_dte": M.dte_of(last, now) if last > first else None,
           "pnl": None, "pnl_pct": None, "realised": None, "breakeven": None, "breakeven_open": None, "breakeven_model": last > first,
           "why": None, "delayed": False}
    unheld = [x for x in legs if x.get("mark") is None]
    unquoted = [x for x in legs if x.get("mark") is not None and (x["mid"] is None or x["src"] != M.MID_SRC)]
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
    if no_entry or unheld:      # nothing about the open legs can be trusted: say so once instead of judging rules on them
        out["checks"] = [_chk("legs", "missing", f"Exit rules not checked: {bad}")]
    elif kind == "other":
        out["checks"] = [_chk("shape", "missing", "The hub has no exit rule for this shape: manage it by hand")]
    else:
        out["checks"] = _checks(kind, lo, s, dte, close if close is not None else spot, spot, out["pnl"], bad)
    out["state"] = min((c["state"] for c in out["checks"]), key=ORDER.get)
    return out


def by_ticker(inputs: dict | None, closes: dict[str, float | None], now: datetime | None = None) -> dict[str, list[dict]]:
    """{ticker: [stand, ...]} for the held tickers in `closes`, most urgent first. Demo marks never judge a real holding."""
    if not inputs or inputs.get("demo"):
        return {}
    now = now or clock.now_et()
    want = {norm(t): t for t in closes}
    out: dict[str, list[dict]] = {}
    for t in inputs.get("trades") or []:
        k = want.get(norm(t.get("underlying")))
        if k is not None and t.get("legs"):
            out.setdefault(k, []).append(stand(t, closes[k], now))
    for rows in out.values():
        rows.sort(key=lambda r: (ORDER[r["state"]], r["dte"]))
    return out
