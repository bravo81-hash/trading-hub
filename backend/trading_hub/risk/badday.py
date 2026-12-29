"""What each open trade can cost, three ways he can recognise (24 Dec 2026), for the Limits page and Send to Stage.

Bhavik, 24 Dec: "I'm not happy about these limits as I didn't fully understand" them. The old ones add up worst cases at
expiry, every trade at its worst price at once, which cannot all happen. These three can:
- a bad result: what the strategy loses when it goes wrong. A14: a share of its margin he can set, measured on closed A14s.
  A card with a stop, or a trade he gave a stop of his own: the stop and 40% more, which is how far past its stop an A14 ends
  when it does badly. Any of them: what it has lost already when that is more. A gap overnight can cost more. A bare short put:
  the stock 20% under the strike, or 20% lower than now once it is below the strike. Anything else: all it can lose. All judgement but the first.
- a bad day and a crash: the trade repriced for an index move either way, volatility moving with it (`gap`, the model the
  stress limit already used), so trades that offset each other do so here too.
Nothing here places an order.
"""
from __future__ import annotations

from datetime import datetime

from trading_hub.core import calendar as nyse
from trading_hub.core.pricing import implied_vol

from . import gap
from . import model as M  # noqa: N812
from .limits import A14_BAD, id_worst, value_for
from .plans import CARDS, card_for, trade_key

PAST_STOP = 1.4       # a bad exit against the stop it was meant to have: 28% on a 20% stop
PUT_FALL = 0.20       # a stock this far under a bare short put's strike, or under its price once that is lower
CRASH = 10.0          # % index move of the crash limit


def _bare_put(t: dict) -> dict | None:
    legs = [x for x in t["legs"] if x["qty"]]
    return legs[0] if len(legs) == 1 and legs[0]["right"] == "P" and legs[0]["qty"] < 0 and t.get("underlying") not in M.AM_ROOTS else None


def share_of(strat: str | None, a14_share: float | None = None) -> float | None:
    """The part of its margin (or of what it can lose) a card loses when it goes badly; None for a trade without one."""
    return (a14_share or A14_BAD) / 100 if strat == "A14" else PAST_STOP * -CARDS[strat]["stop"] / 100 if CARDS.get(strat or "", {}).get("stop") else None


def _stop(t: dict, saved: dict | None) -> tuple[float | None, bool]:
    """(the stop its exit plan uses, % of margin, whether he typed it for this trade). `saved`: plans.PlanStore.all()."""
    own = (saved or {}).get(trade_key(t)) or {}
    return (card_for(t, own) or {}).get("stop"), own.get("stop_pct") is not None


def _by_share(t: dict, saved: dict | None) -> bool:
    """An A14 counts at the share of margin set for all A14s, unless he gave this one a stop of its own."""
    return t.get("strategy") == "A14" and not _stop(t, saved)[1]


def _lost(t: dict) -> float | None:
    """US$ the trade is down at its last prices, with what earlier legs made or lost; None when either isn't known."""
    if t.get("realized_missing") or any(not M.ok(x.get("open_price")) or not M.ok((x.get("mark") or {}).get("mid")) for x in t["legs"]):
        return None
    return -((t.get("one_pnl") or 0.0) + sum(x["qty"] * M.MULT * (x["mark"]["mid"] - x["open_price"]) for x in t["legs"]))


def bad_result(t: dict, a14_share: float | None = None, saved: dict | None = None) -> tuple[float | None, str]:
    """(US$ lost when this trade goes badly, how that was worked out). None when it can't be known; inf when nothing caps it."""
    w, m = id_worst(t), t.get("margin")
    most = None if w is None else -min(w, 0.0)
    stop, his = _stop(t, saved)
    by_share = _by_share(t, saved)
    share = share_of("A14", a14_share) if by_share else PAST_STOP * -stop / 100 if stop else None
    if share is not None and M.ok(m) and m > 0:
        part, lost = share * m, _lost(t)
        how = f"{100 * share:g}% of its margin" if by_share else f"{'your own' if his else 'its'} {-stop:g}% stop and 40% more"
        if lost is None:        # the loss so far can be more than this, and nothing here can tell
            how += "; its loss so far isn't known"
        elif lost > part:
            part, how = lost, "lost already"
        return (part, how) if most is None or part < most else (most, "all it can lose")
    if share is not None and most not in (None, float("inf")):     # not opened yet: ONE has no margin, and a butterfly's is what it can lose
        return share * most, f"{100 * share:g}% of what it can lose"
    if (p := _bare_put(t)) and most is not None:        # BUG-162: with what earlier legs of the trade already lost or made
        if not M.ok(t.get("spot")):
            return None, "no price for its stock"       # it may be far below the strike already: not known, never nothing
        low = t["spot"] < p["strike"]
        at = (1 - PUT_FALL) * (t["spot"] if low else p["strike"])
        lost = -p["qty"] * M.MULT * (p["strike"] - at - p["open_price"]) - (t.get("one_pnl") or 0.0)
        return min(max(lost, 0.0), most), f"the stock {100 * PUT_FALL:g}% {'lower than now' if low else 'under the strike'}"
    return (None, "what its closed part made isn't known" if t.get("realized_missing") else "a leg has no entry price") if most is None else (most, "nothing caps its loss" if most == float("inf") else "all it can lose")


def moves(t: dict, now: datetime, smiles: dict | None = None, day: float = 5.0) -> dict | None:
    """{"day": [down, up], "crash": [down, up]} US$ for a prepped trade: the cells of the gap grid, for this trade alone."""
    if not t.get("priced"):
        return None
    at = nyse.next_open(now)

    def one(g: float) -> float:
        x = g / 100 * (gap.RUT_BETA if t["underlying"] == "RUT" else 1)
        return gap.change(t, x, gap.joint_dv(x), at, now, gap.slid(t, x, smiles or {}, now))
    return {"day": [one(-day), one(day)], "crash": [one(-CRASH), one(CRASH)]}


def rows(trades: list[dict], now: datetime, smiles: dict | None, day: float, a14_share: float | None, saved: dict | None = None) -> list[dict]:
    """One row per open trade: what it adds to each limit, in US$. `lost`: what it is down now, `by_share`: whether `bad` follows the A14 share."""
    out = []
    for t in trades:
        p = M.prep(t, now)
        bad, how = bad_result(p, a14_share, saved)
        w, lost = id_worst(p), _lost(p)
        out.append({"id": t.get("id"), "name": t.get("name"), "account": t.get("account"), "underlying": t.get("underlying"), "strategy": t.get("strategy"),
                    "margin": t.get("margin"), "bad": None if bad in (None, float("inf")) else round(bad), "bad_how": how, "lost": None if lost is None else round(lost), "by_share": _by_share(p, saved), "open_ended": w == float("-inf"),
                    "worst": None if w in (None, float("-inf")) else round(-min(w, 0.0)), "moves": moves(p, now, smiles, day),
                    "guessed": sum(1 for x in p["legs"] if x["iv_src"] != "TWS") + (gap.thin_legs(p, (-day, day, -CRASH, CRASH), smiles, now) if p.get("priced") else 0), "why": p.get("unpriced_why")})
    return out


def of_ticket(body: dict, mids: list[float | None], spot: float | None, now: datetime) -> dict | None:
    """One lot of a ticket as a trade the measures can read, or None when a leg has no price or the index price isn't known.
    Its volatilities come from the ticket's own prices."""
    legs = [lg for c in body.get("combos") or [] for lg in c.get("legs") or []]
    if not legs or len(legs) != len(mids) or not M.ok(spot) or any(not M.ok(m) for m in mids):
        return None
    t = M.normalise({"id": None, "account": body.get("account"), "underlying": str(body.get("symbol") or "").upper(), "strategy": _card(body.get("strategy")), "spot": spot,
                     "one_pnl": 0.0, "legs": [{"qty": lg["qty"], "strike": lg["strike"], "right": lg["right"], "expiry": lg["expiry"],
                                               "root": lg.get("tradingClass"), "open_price": m, "mark": {"mid": m, "src": M.MID_SRC}} for lg, m in zip(legs, mids)]})
    for lg in t["legs"]:
        years = (lg["exp_at"].timestamp() - now.timestamp()) / M.YEAR_S
        lg["mark"]["iv"] = implied_vol(lg["mark"]["mid"], spot, lg["strike"], years, 0.0, 0.0, lg["right"])
    if any(lg["mark"]["iv"] is None for lg in t["legs"]):
        return None
    out = M.prep(t, now)
    if len(sizes := [len(c["legs"]) for c in body["combos"] if c.get("legs")]) > 1:
        cut = [sum(sizes[:i]) for i in range(len(sizes) + 1)]
        out["orders"] = [M.prep({**out, "legs": out["legs"][a:b]}, now) for a, b in zip(cut, cut[1:])]
    return out


def _orders_bad(t: dict, a14_share: float | None) -> tuple[float | None, str]:
    """`bad_result` of a ticket. Combos sent as separate orders are added up: one can fill without the other, so none caps the other."""
    parts = [bad_result(o, a14_share) for o in t.get("orders") or [t]]
    if len(parts) == 1:
        return parts[0]
    if (gap := next((p for p in parts if p[0] in (None, float("inf"))), None)):
        return next((p for p in parts if p[0] == float("inf")), gap)
    return sum(p[0] for p in parts), f"its {len(parts)} orders added up, as one can fill without the other"


LOSERS = "its orders can fill one by one, so only the ones that lose count"


def _orders_moves(t: dict, now: datetime, smiles: dict | None, day: float) -> dict:
    """`moves` of a ticket. Of combos sent as separate orders only the losing ones count at each move: the one that would gain may not have filled.
    So the fall and the rise can each come from other orders: a careful figure for each move, not one scenario."""
    if len(orders := t.get("orders") or [t]) == 1:
        return moves(t, now, smiles, day)
    each = [moves(o, now, smiles, day) for o in orders]
    return {k: [sum(min(m[k][i], 0.0) for m in each) for i in (0, 1)] for k in ("day", "crash")}


def headroom(trades: list[dict], ticket: dict | None, max_loss: float | None, nav: float | None, acct: str, vals: dict, trial: dict | None,
             now: datetime, smiles: dict | None, day: float, budget: dict | None = None) -> list[dict]:
    """What one lot of a new trade does to the three limits, for Send to Stage: [{key, name, limit, trial, base, lot, why}]. `base`
    and `lot` are the account's and one lot's P&L in % of NAV, a fall and a rise ([one] for the trade limit); the page adds as
    many lots as he types. A limit he has neither set nor is trying is left out. `why`: what isn't known, never a pass.
    `budget`: what the account already has on the risk budget, {usd, unknown, free: shares left to cover a call, left: holdings
    that aren't in it} (risk/budget.py). Its `lots`: how many lots the shares cover, None when that doesn't matter."""
    lims = {k: (value_for(vals, k, acct), value_for(trial, k, acct) if trial else None) for k in ("trade", "stress", "crash", *(["budget"] if budget else []))}
    if not any(x is not None for v in lims.values() for x in v):
        return []
    mine = [M.prep(t, now) for t in trades if t.get("account") == acct]
    share = lambda x: None if x is None or not nav else round(100 * x / nav, 3)  # noqa: E731
    out = []
    if any(x is not None for k in ("trade", "budget") for x in lims.get(k, ())):
        bad, how = _orders_bad(ticket, value_for(vals, "bad:A14")) if ticket else (None if max_loss is None else abs(max_loss), "all it can lose")
        if ticket and max_loss is not None and bad is not None and bad > abs(max_loss):
            bad, how = abs(max_loss), "all it can lose"
        if bad == float("inf"):
            how = "nothing caps its loss"
        elif bad is None and not ticket:
            how = "no price on every leg, so what it can lose isn't known"
        known = bad not in (None, float("inf")) and nav
        if budget:
            from .budget import covered_lots, ticket_loss
            own = ticket_loss(ticket["legs"], bad, budget["free"]) if ticket else bad
            gone, lots = budget["unknown"], covered_lots(ticket["legs"], budget["free"]) if ticket and bad == float("inf") != own else None
            why = ("this account's value has not been read" if not nav else f"{gone} holding{'s have' if gone > 1 else ' has'} no figure" if gone
                   else how if own in (None, float("inf")) else "a ticket on Stage or in TWS has no limit to its loss" if budget["usd"] == float("inf") else None)
            out.append({"key": "budget", "name": "every bad result at once", "base": None if why else [share(-budget["usd"])], "lot": None if why else [share(-own)], "how": None, "why": why, "lots": lots, "left": budget.get("left", 0)})
        out.append({"key": "trade", "name": "a bad result", "base": [0.0], "lot": [share(-bad)] if known else None, "how": how,
                    "why": None if known else "this account's value has not been read" if not nav else how})
    if any(x is not None for k in ("stress", "crash") for x in lims[k]):
        blind = sum(1 for t in mine if not t.get("priced"))
        guessed = sum(1 for t in mine if t.get("priced") for lg in t["legs"] if lg["iv_src"] != "TWS")
        thin = 0 if guessed else sum(gap.thin_legs(t, (-day, day, -CRASH, CRASH), smiles, now) for t in mine if t.get("priced"))
        why = ("this account's value has not been read" if not nav else f"{blind} open trade{'s' if blind > 1 else ''} not priced" if blind
               else f"{guessed} open leg{'s' if guessed > 1 else ''} without a live volatility" if guessed
               else f"the last recorded volatilities have a hole at the strikes of {thin} open leg{'s' if thin > 1 else ''}" if thin else "no price on every leg of this trade" if not ticket else None)
        have = [] if why else [moves(t, now, smiles, day) for t in mine]
        lot = None if why else _orders_moves(ticket, now, smiles, day)
        for key, cell, name in (("stress", "day", f"a {day:g}% day"), ("crash", "crash", "a 10% crash")):
            out.append({"key": key, "name": name, "base": None if why else [share(sum(m[cell][i] for m in have)) for i in (0, 1)],
                        "lot": None if why else [share(x) for x in lot[cell]], "how": LOSERS if not why and len(ticket.get("orders") or []) > 1 else None, "why": why})
    return [{**x, "limit": lims[x["key"]][0], "trial": lims[x["key"]][1] if trial else None} for x in out if any(v is not None for v in lims[x["key"]])]


def _card(s) -> str | None:
    """Stage writes a strategy in its own case ("a14", "fly"): the card's name for it, else as it is."""
    return next((k for k in CARDS if k.upper() == str(s or "").upper()), s or None)
