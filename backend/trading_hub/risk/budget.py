"""C24 one risk budget over every strategy (28 Dec 2026, Bhavik's card "All five"; asked for by Gemini's and Muse's reviews).

Each strategy already had a size of its own: ids for A14, 20% of the account for a dip, 10% for managed futures, 1% for a put
spread. Nothing added them up. This does: what every holding loses when it goes badly, all at once, against one line per account
(the limit `budget`, risk/limits.py). Over the line is a warning on the Limits page and beside Send to Stage, never a stop.

What a bad result is:
- options: `badday.bad_result`, the figure of the limit for one trade. Short calls his shares cover have no loss of their own
- one stock: 20% down. Index funds, bonds, gold and commodity or managed futures funds: 10% down
- index shares and index futures are one position: a short MES takes away from long SPY, and from the other stocks he holds long, but
  never from bonds, gold, commodities or managed futures, which don't fall with the S&P
All of it a judgement, not a measurement, and not a forecast: they rarely all go wrong together. A holding without a figure is
counted as unknown, never as nothing. Nothing here places an order.
"""
from __future__ import annotations

import math
from collections import defaultdict

from . import badday, stress
from .limits import uncapped, value_for
from .model import MULT, ok

SLEEVES = {"index": "Index options", "stock_options": "Stock options", "dips": "Index shares, dips and bounce", "stocks": "Stocks", "funds": "Trend and managed futures funds", "hedges": "Hedges"}
INDEX = {"SPX", "XSP", "RUT", "NDX"}
INDEX_FUNDS = {"SPY": 1, "VOO": 1, "IVV": 1, "QQQ": 1, "IWM": 1, "SH": -1}      # SH moves against the index
FUNDS = {"DBMF", "KMLM", "CTA", "EFA", "IEF", "TLT", "GLD", "DBC"}
STOCK_FUNDS = {"EFA"}      # the ones of those that hold stocks
CASH = {"BIL", "SGOV", "SHV", "TBIL", "USFR"}      # Treasury bills: nothing to lose that matters here
STOCK_FALL, INDEX_FALL = 0.20, 0.10


def short_calls(legs: list[dict]) -> float:
    """Contracts short beyond the calls held long."""
    return max(-sum(float(x["qty"]) for x in legs if x["right"] == "C"), 0.0)


def covered_loss(legs: list[dict], cash: float = 0.0) -> float:
    """US$ these options lose at worst while shares cover their short calls: above the top strike the shares pay for it."""
    ks = [0.0, *(float(x["strike"]) for x in legs)]
    at = lambda s: sum(float(x["qty"]) * MULT * (max(s - x["strike"], 0.0) if x["right"] == "C" else max(x["strike"] - s, 0.0)) for x in legs)  # noqa: E731
    return -min(min(at(s) for s in ks) + cash, 0.0)


def _sleeve(t: dict) -> str:
    legs, u = [x for x in t["legs"] if x["qty"]], str(t.get("underlying") or "").upper()
    puts = legs and all(x["right"] == "P" for x in legs) and len({str(x["expiry"])[:10] for x in legs}) == 1
    if puts and len(legs) <= 2 and max(legs, key=lambda x: x["strike"])["qty"] > 0 and sum(x["qty"] for x in legs) >= 0:
        return "hedges"          # a bought put, or a bear put spread
    return "index" if u in INDEX else "dips" if u in INDEX_FUNDS else "stock_options"


def covered_lots(legs: list[dict], free_shares: float) -> int | None:
    """How many lots of these legs his free shares cover; None when they leave no short call to cover."""
    n = short_calls(legs)
    return int((free_shares + 1e-6) // (MULT * n)) if n else None


def _option(t: dict, share: float | None, free: dict, saved: dict | None = None) -> dict:
    """One trade's row. `free`: shares not yet covering another call, by (account, ticker); a covered call takes its own."""
    legs = [x for x in t["legs"] if not x.get("gone")]
    row = {"id": t.get("id"), "name": t.get("name"), "account": t.get("account"), "sleeve": _sleeve({**t, "legs": legs})}
    if any(not ok(x.get("open_price")) or (t.get("trade_id") is None and "mark" in x and not ok((x["mark"] or {}).get("mid"))) for x in legs):
        return {**row, "usd": None, "how": "a leg has no price"}
    usd, how = badday.bad_result({**t, "legs": legs}, share, saved)
    if usd == math.inf:
        key, need = (t.get("account"), t.get("underlying")), MULT * short_calls(legs)
        if need <= free.get(key, 0.0) + 1e-6:
            free[key] -= need
            cash = (t.get("one_pnl") or 0.0) - sum(float(x["qty"]) * MULT * x["open_price"] for x in legs)
            return {**row, "usd": round(covered_loss(legs, cash)), "how": "your shares cover the short calls"}
        return {**row, "usd": None, "how": how}
    return {**row, "usd": None if usd is None else round(usd), "how": how}


def rows(data: dict, share: float | None = None, saved: dict | None = None) -> tuple[list[dict], dict]:
    """([{id, name, account, sleeve, usd, how}], shares left to cover a new call). `usd`: lost when it goes badly, null when that isn't
    known, below zero for an index short that takes away from what he holds long. `saved`: the stops he typed for single trades (plans.PlanStore.all)."""
    trades, held = stress.whole(data)
    trades = [t for t in trades if t["legs"] and not all(x.get("gone") for x in t["legs"])]
    free: dict = defaultdict(float)
    for h in held:
        if h["kind"] == "STK":
            free[(h["account"], h["underlying"])] += h["qty"]
    for key in free:        # less what a ticket on its way sells (api/stage._hedges_bad): sold shares stand behind no call
        free[key] = max(free[key], 0.0)
    out = [_option(t, share, free, saved) for t in trades]
    net, longs = defaultdict(list), defaultdict(float)
    for h in held:
        u, row = h["underlying"], {"id": h["id"], "name": h["name"], "account": h["account"]}
        if u in CASH:
            continue
        if h["kind"] == "FUT" or u in INDEX_FUNDS:
            net[h["account"]].append((h, h["usd"] * (1 if h["kind"] == "FUT" else INDEX_FUNDS[u])))
            continue
        if u not in FUNDS or u in STOCK_FUNDS:
            longs[h["account"]] += max(h["usd"], 0.0)
        fall = INDEX_FALL if u in FUNDS else STOCK_FALL
        out.append({**row, "sleeve": "funds" if u in FUNDS else "stocks", "usd": round(fall * abs(h["usd"])), "how": f"a {100 * fall:g}% {'fall' if h['usd'] > 0 else 'rise'}"})
    for a, xs in net.items():
        usd = sum(v for _h, v in xs)
        name = xs[0][0]["name"] if len(xs) == 1 else f"{', '.join(sorted({h['name'].split(' ')[1] for h, _v in xs}))} together"
        row = {"id": f"index:{a}", "name": name, "account": a}
        if usd >= 0:
            out.append({**row, "sleeve": "dips", "usd": round(INDEX_FALL * usd), "how": f"the index {100 * INDEX_FALL:g}% down"})
        else:
            covers = min(-usd, longs[a])
            out.append({**row, "sleeve": "hedges", "usd": round(INDEX_FALL * (-usd - 2 * covers)), "how": "a short that takes away from your long stocks" if covers else f"the index {100 * INDEX_FALL:g}% up"})
    for x in data.get("held_out") or []:
        if x.get("size"):
            out.append({"id": x["id"], "name": x["name"], "account": x["account"], "sleeve": "stocks", "usd": None, "how": x["why"]})
    return sorted(out, key=lambda r: -(r["usd"] if r["usd"] is not None else math.inf)), free


def used(items: list[dict], acct: str) -> dict:
    """{usd, unknown} of one account: the sum of the known ones, and how many have no figure."""
    mine = [r for r in items if r["account"] == acct]
    return {"usd": max(sum(r["usd"] for r in mine if r["usd"] is not None), 0), "unknown": sum(1 for r in mine if r["usd"] is None)}


def left_out(data: dict) -> list[dict]:
    """Holdings that are not in the sum and not among the unknown ones: bonds, and what isn't priced in US$."""
    return [{k: x[k] for k in ("name", "account", "why")} for x in data.get("held_out") or [] if not x.get("size")]


def build(data: dict, vals: dict, trial: dict | None, navs: dict, saved: dict | None = None) -> dict:
    """The page: every row, each account's line and value, and what isn't in it."""
    items, _free = rows(data, value_for(vals, "bad:A14"), saved)
    names = sorted(set(navs) | {r["account"] for r in items})
    return {"status": "ok", "sleeves": [{"key": k, "label": v} for k, v in SLEEVES.items()], "rows": items,
            "accounts": [{"id": a, "nav": navs.get(a), "limit": value_for(vals, "budget", a), "trial": value_for(trial, "budget", a) if trial else None, **used(items, a)} for a in names],
            "left_out": left_out(data)}


def of_waiting(strategy: str, lost: float, orders: list[tuple[list[dict], float]]) -> float:
    """US$ a ticket that waits loses when it goes badly, from the most it can lose. `orders`: [(legs with `left`, cost)]."""
    if (share := badday.share_of(badday._card(strategy))) is not None and lost != math.inf:
        return share * lost
    if len(orders) == 1 and len(legs := orders[0][0]) == 1 and legs[0]["right"] == "P" and legs[0]["qty"] < 0:
        return min(lost, max(legs[0]["left"] * MULT * badday.PUT_FALL * float(legs[0]["strike"]) + orders[0][1], 0.0))
    return lost


def ticket_loss(legs: list[dict], bad: float | None, free_shares: float) -> float | None:
    """A new ticket's own bad result for one lot, with his shares behind its short calls."""
    pos: dict = defaultdict(float)
    for x in legs:
        pos[(str(x["expiry"]), float(x["strike"]), x["right"])] += float(x["qty"])
    if bad == math.inf and uncapped(pos) and MULT * short_calls(legs) <= free_shares + 1e-6:
        return covered_loss(legs, -sum(float(x["qty"]) * MULT * x["open_price"] for x in legs))
    return bad
