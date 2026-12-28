"""Plans of real trades: a new one before it goes to Stage, and every open one with where it stands today."""
from __future__ import annotations

import logging
from datetime import datetime

from trading_hub import hedge_ticket
from trading_hub.core import clock
from trading_hub.modeler import chain as C  # noqa: N812
from trading_hub.modeler import figures as F  # noqa: N812
from trading_hub.risk import model as M  # noqa: N812
from trading_hub.risk import plans
from trading_hub.stocks import trade_stand as TS  # noqa: N812

from . import live, odds, rules, store

log = logging.getLogger(__name__)
MACRO = {"FOMC": "Fed decision", "CPI": "CPI", "Payrolls": "Jobs report"}
LINE = ("line", "line_basis", "hard", "short", "close", "date", "label", "status")


def macro(st, now: datetime) -> list[dict]:
    """The big US releases the hub knows of. None known is an empty list: the plan then shows none, it doesn't say there are none."""
    from trading_hub.index.service import store_of
    from trading_hub.market import econ
    try:
        return [{"date": r["date"], "title": MACRO[r["kind"]]} for r in econ.releases(store_of(st), now)["rows"] if r["kind"] in MACRO]
    except Exception:  # noqa: BLE001
        log.warning("trade plan: no release dates", exc_info=True)
        return []


def exit_line(st, book: dict, ticker: str, now: datetime) -> dict | None:
    """The stock's own exit line: the row Book > Stocks held shows, or the same rule on a stock he doesn't hold yet."""
    from trading_hub.api import manage as MG  # noqa: N812
    from trading_hub.index.service import store_of
    from trading_hub.stocks import exits
    from trading_hub.stocks import service as SV  # noqa: N812
    t = TS.norm(ticker)
    try:
        row = (MG._held(st, book) if book else {}).get(t)
        if row is None:
            scan, S = (st.extras.get("stocks") or {}).get("scan"), SV.settings_for(st.settings)
            df = exits.bars_for(t, None if (scan or {}).get("demo") else scan, S, store_of(st), now)
            row = exits.held_plan(t, {"bias": "Long"}, [], exits.levels(df), clock.us_date(now))
    except Exception:  # noqa: BLE001 - no bars: the plan has no chart line and says nothing false
        log.warning("trade plan: no exit line for %s", t, exc_info=True)
        return None
    return {k: row.get(k) for k in LINE}


def _vol(parts: list[F.Part] | None, spot: float | None) -> float | None:
    """The volatility of the leg nearest the price, among those that expire first."""
    legs = [x for p in parts or [] for x in p.legs]
    if not legs or not spot:
        return None
    first = min(x["exp_at"] for x in legs)
    return min((x for x in legs if x["exp_at"] == first), key=lambda x: abs(x["strike"] - spot))["vol"]


def _with_odds(plan: dict, parts: list[F.Part] | None, spot: float | None, now: datetime) -> dict:
    try:
        plan["odds"] = odds.simulate(parts, plan, spot, _vol(parts, spot), now)
        if plan["odds"] and parts:
            near = min(abs(x["strike"] / spot - 1) for p in parts for x in p.legs)
            plan["odds"]["iv_far"] = near > odds.FAR       # a put 15% down is priced at more volatility than the stock itself has
    except (ValueError, FloatingPointError, ZeroDivisionError):
        plan["odds"] = None
    return plan


def draft(st, body: dict, own: dict | None = None) -> dict:
    """The plan of a trade that isn't on yet. `body`: what Send to Stage sends ({source, symbol, account, strategy, quantity, combos, max_loss})."""
    from trading_hub import ticket_prices
    from trading_hub.api import manage as MG  # noqa: N812
    from trading_hub.api import stage as ST  # noqa: N812
    book = MG._data(st) or {}
    now, sym = MG._now(book) if book else clock.now_et(), str(body.get("symbol") or "").strip().upper()
    lots = max(1, int(body.get("quantity") or 1))
    raw = [lg for c in body.get("combos") or [] for lg in c.get("legs") or []]
    prices = ticket_prices.look_up(st, body).get("legs") or []
    prices = prices if len(prices) == len(raw) else [{}] * len(raw)
    legs, quotes = [], {}
    for lg, q in zip(raw, prices):
        e = str(lg["expiry"]).replace("-", "")[:8]
        k = C.key(f"{e[:4]}-{e[4:6]}-{e[6:]}", lg["strike"], lg["right"])
        legs.append({"qty": float(lg["qty"]) * lots, "expiry": k[0], "strike": k[1], "right": k[2], "root": lg.get("tradingClass"), "open_price": q.get("mid")})
        quotes[k] = {"bid": q.get("bid"), "ask": q.get("ask"), "mid": q.get("mid"), "iv": None, "delta": None, "cls": lg.get("tradingClass") or ""}
    legs = F.net(legs)
    if not legs:
        raise ValueError("no legs to plan")
    gap = _limit_gap(body, prices) * lots * M.MULT
    spot = ST._spot(st, book, sym) or next((r.get("spot") for r in _board(st, sym) if r.get("spot")), None)
    part = F.added_part({"ticker": C.norm(sym), "spot": spot, "quotes": quotes}, legs, now) if spot else "no price for the stock or index"
    parts = [part] if isinstance(part, F.Part) else None
    if parts and abs(gap) > 0.5:          # he pays his limit, not the mid: that much is behind from the first minute
        part.base -= gap
        part.cost += gap
        x = max(legs, key=lambda y: y["open_price"] * abs(y["qty"]))
        x["open_price"] += gap / (M.MULT * x["qty"])
    index = C.is_index(sym)
    most = body.get("max_loss")
    worst = rules.worst_best(parts, spot)["max_loss"]
    margin = -worst if worst else float(most) * lots if M.ok(most) and most > 0 else None
    plan = rules.build({"strategy": body.get("strategy"), "underlying": sym, "legs": legs}, parts=parts, spot=spot, now=now, margin=margin, fill=F.fill(part.legs) if parts else None,
                       own=_as_card(own, margin) if index else own, line=None if index else exit_line(st, book, sym, now), events=None if index else MG._events(st, TS.norm(sym)), macro=macro(st, now))
    plan["why_no_prices"] = None if parts else part
    if index and own:
        plan["own"] = own
    return _with_odds(plan, parts, spot, now)


def _limit_gap(body: dict, prices: list[dict]) -> float:
    """How much more than the mid his limits pay, per share of one lot (less is negative). 0 when a limit or a price is missing."""
    combos, i, out = body.get("combos") or [], 0, 0.0
    for c in combos:
        legs = c.get("legs") or []
        mids, i = [q.get("mid") for q in prices[i:i + len(legs)]], i + len(legs)
        if not M.ok(c.get("limit")) or isinstance(c.get("limit"), bool) or len(mids) < len(legs) or any(m is None for m in mids):
            return 0.0
        out += c["limit"] - sum(float(lg["qty"]) * m for lg, m in zip(legs, mids))
    return out


def _as_card(own: dict | None, margin: float | None) -> dict:
    """His dollars for an index trade, for a card as percentages and for a shape without one as they are."""
    return {**(own or {}), **store.to_card(own or {}, margin)}


def _board(st, sym: str) -> list[dict]:
    if not C.is_index(sym):
        return []
    from trading_hub import snapshot
    try:
        return [r for r in snapshot.for_account(st, None)["board"].get("rows") or [] if r.get("sym") == sym]
    except Exception:  # noqa: BLE001 - no board yet: the plan is made without prices
        return []


def save_with_ticket(st, ticket: dict, body: dict) -> None:
    """Keep the plan a new ticket was sent with. A failure here never touches the ticket."""
    if ticket.get("duplicate") or body.get("closing") is True or body.get("rolling") is True or hedge_ticket.is_hedge(body):      # a hedge has no target or stop of its own
        return
    try:
        mine = body.get("plan") if isinstance(body.get("plan"), dict) else {}
        own = store.clean(mine.get("own"))
        plan = draft(st, body, own)
        if plan["basis"] == "general":      # no rule of the hub's own: the guide's numbers become this trade's, so Manage can check them
            own = {**{k: v for k, v in (plan["auto"] or {}).items() if v is not None}, **own}
        lots = max(1, int(body.get("quantity") or 1))
        store.Store(st.con, st.lock).add(account=ticket["account"], symbol=ticket["symbol"], name=ticket["name"], strategy=body.get("strategy"), ticket_id=ticket["id"], plan=plan, own=own, why=mine.get("why"),
                                         legs=[{**lg, "qty": float(lg["qty"]) * lots} for c in body["combos"] for lg in c["legs"]])
    except Exception:  # noqa: BLE001
        log.warning("no plan saved for ticket %s", ticket.get("id"), exc_info=True)


class _Reads:
    """What every open trade's plan is made from, read once for all of them."""

    def __init__(self, st, book: dict):
        from trading_hub.api import manage as MG  # noqa: N812
        self.st, self.book, self.now = st, book, MG._now(book)
        self.held, self.macro = MG._held(st, book), macro(st, self.now)
        self.cards = plans.PlanStore(st.con, st.lock).all()
        self.saved = store.Store(st.con, st.lock)


def of_trade(r: _Reads, t: dict, full: bool) -> dict:
    """One open trade's plan with where each rule stands. `full`: also the prices its lines are reached at, and the odds."""
    from trading_hub.api import manage as MG  # noqa: N812
    st, now, key = r.st, r.now, plans.trade_key(t)
    p = M.prep(t, now)
    part = F.held_part(t, now)[0] if p["priced"] and p["basis"] != "partial" else None
    parts, index, kept = [part] if part else None, store.is_index(t), r.saved.of_trade(key)
    row = r.held.get(TS.norm(t.get("underlying"))) or {}
    line = None if index else {k: row.get(k) for k in LINE} if row else None
    auto = ((kept or {}).get("plan") or {}).get("auto")
    own = r.cards.get(key) if index else (kept or {}).get("own")
    if index and own is None and kept and kept["own"]:      # an index trade with no card and no margin: his dollars still count
        own = kept["own"]
    plan = rules.build({**t, "strategy": (kept or {}).get("strategy") if not t.get("strategy") else t["strategy"], "entered": p.get("entered"), "entry_dte": p.get("entry_dte")},
                       parts=parts, spot=t.get("spot"), now=now, margin=t.get("margin"), own=own, line=line, events=None if index else MG._events(st, TS.norm(t.get("underlying"))),
                       macro=r.macro if index else [], held=True, auto=auto, light=not full)
    if index:
        got = plans.plan_of(_paced(t, p, now, r.book), now, r.cards.get(key), (r.book.get("stats") or {}).get("speed"))
        live.index(plan, got, p, now)
    else:
        stand, status = MG._stand(t, r.held, r.book, now)
        live.stock(plan, stand, status, line, now)
    plan["next"] = live.coming(plan)
    plan["saved"] = None if kept is None else {"created": kept["created"], "why": kept["why"], "own": kept["own"], "entry": _short(kept["plan"])}
    if not full:
        return plan
    # with a way out already reached the answer is on the screen: what a simulation says about tomorrow's close is noise
    return {**plan, "odds": None} if any(x["state"] == "fired" for x in plan["exits"]) else _with_odds(plan, parts, t.get("spot"), now)


def _paced(t: dict, p: dict, now: datetime, book: dict) -> dict:
    from trading_hub.risk.capital import pace_of
    return pace_of(p, now, book.get("stats")) if p["priced"] else p


def _short(plan: dict) -> dict | None:
    """The entry plan's own numbers, to read beside today's."""
    if not plan:
        return None
    by = {x["id"]: x for x in plan.get("exits") or []}
    return {"target": (by.get("target") or {}).get("usd"), "stop": (by.get("stop") or {}).get("usd"), "time": (by.get("time") or {}).get("date"), "max_loss": plan.get("max_loss"), "spot": plan.get("spot")}
