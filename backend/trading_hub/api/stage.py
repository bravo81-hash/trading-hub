"""Stage routes (J1, hub side). Tickets only: the staging process (client 77) places them, never this server."""
from __future__ import annotations

import math
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub import snapshot, state, ticket_checks, ticket_prices, tickets
from trading_hub.core import security, smsf
from trading_hub.index import service as index_service
from trading_hub.risk import badday, inputs, limits
from trading_hub.stocks import cash

router = APIRouter(prefix="/api/stage", tags=["stage"])


def _run(fn, *a, **kw):
    st = state.get()
    with st.lock:
        try:
            return fn(st.con, *a, **kw)
        except tickets.TicketError as e:
            raise HTTPException(422, str(e)) from e
        except KeyError as e:
            raise HTTPException(404, "no such ticket") from e


@router.get("/status")
def get_status() -> dict:
    return _run(tickets.status, state.get().settings)


@router.get("/tickets")
def get_tickets() -> dict:
    _run(tickets.expire, state.get().settings)
    return {"tickets": _run(tickets.listing), **_run(tickets.status, state.get().settings)}


def _warning(st, t: dict) -> dict | None:
    """The shared verdict on a new trade, or None for a close or a roll. Read before the ticket lock is taken: it can build a snapshot."""
    if t.get("closing") is True or t.get("rolling") is True:
        return None
    return snapshot.entry_warning(st, str(t.get("source") or ""), str(t.get("symbol") or "").strip().upper(), t.get("strategy"), t.get("account"))


@router.get("/warning")
def get_warning(source: str, symbol: str, strategy: str | None = None, account: str | None = None) -> dict:
    """What the screen shows beside Send to Stage: {warning: {level, text} | null}."""
    return {"warning": _warning(state.get(), {"source": source, "symbol": symbol, "strategy": strategy, "account": account})}


def _mine(body: dict) -> dict:
    """The request with its account named the way every rule names it, once, here: " smsf " must not pick another set of rules."""
    return {**body, "account": smsf.alias(body.get("account"))}


def _cash(st, body: dict) -> dict | None:
    """The cash behind the short puts a new Stocks ticket leaves bare, or None for any other ticket."""
    try:
        legs, freed = cash.opens(body), None
        if body.get("rolling") is True and legs:
            sym = str(body.get("symbol") or "").strip().upper()
            legs, freed = tickets.roll_cash(tickets.mark_roll(st.settings, body["account"], sym, tickets.legs_only(body, str(body["source"]), sym), st.extras.get("positions")))
        with st.lock:
            return tickets.cash_check(st.con, st.settings, inputs.current(st), body["account"], legs, tickets.lots_of(body), freed=freed)
    except (KeyError, TypeError, ValueError):   # a leg that can't be read: the Legs line, or `create`, says so
        return None


def _spot_for(st, t: dict) -> float | None:
    """The price a standing order is judged on; nothing else needs it."""
    return _spot(st, inputs.current(st) or {}, str(t.get("symbol") or "").strip().upper()) if t.get("standing") is True else None


def _look_up(st, body: dict) -> dict:
    """The ticket's prices. A standing order's limit comes from his target, so a leg without a live bid and ask doesn't make it a guess."""
    out = ticket_prices.look_up(st, body)
    return {**out, "weak": []} if body.get("standing") is True else out


def _symbol_problem(body: dict) -> str | None:
    try:
        tickets.check_symbol(str(body.get("source") or ""), str(body.get("symbol") or "").strip().upper())
    except tickets.TicketError as e:
        return str(e)
    return None


@router.post("/check", dependencies=[Depends(security.require_token)])
def post_check(body: dict = Body(...)) -> dict:
    """What every Send to Stage button asks before it is pressed, with the same body and the same rules the ticket will meet:
    {block: why it can't go | null, warning, prices, cash: behind bare short puts, lines: what was checked (ticket_checks),
    nav: the account's net liquidation in US$, to size the trade against, room: what your own caps leave,
    fits: what one lot does to the limits for one trade, a bad day and a crash}. Makes nothing."""
    st, body = state.get(), _mine(body)
    prices, money, warning = _look_up(st, body), _cash(st, body), _warning(st, body)
    lines = ticket_checks.rows(st, body, prices, warning, money, _spot_for(st, body))
    if size := _roll_size(st, body):
        lines.append(size)
    block = _symbol_problem(body) or (None if body.get("closing") is True else tickets.price_problem(st.settings, prices)) or cash.problem(body["account"], money)
    return {"block": block or ticket_checks.first_stop(lines), "warning": warning, "prices": prices, "cash": money, "lines": lines,
            "nav": _nav(st, body["account"]), "room": _room(st, body), "fits": _fits(st, body, prices)}


def _nav(st, account: str) -> float | None:
    """This account's own NAV or nothing: `nav_min` falls back to the smallest of all accounts."""
    return index_service.nav_min(st, account) if account in ((st.extras.get("risk") or {}).get("per_account") or {}) else None


def _waiting(st, book: dict, account: str) -> list[tuple[int, str, float]]:
    """[(id, STRATEGY, US$ it can lose)] for today's other new trades and rolls on Stage or in TWS that the book doesn't show yet,
    at their own limits and by the caps' own measure (limits.worst): two trades sent in one session must not each be
    checked as if the other weren't there. The book (ONE's trades) shows one once it has filled and the book holds as many
    of each contract as IBKR does: adding to a spread he already had looks the same but for the number."""
    held: dict = {}
    for t in book.get("trades") or []:
        for lg in t["legs"] if t.get("account") == account else []:
            k = tickets.contract({**lg, "tradingClass": lg.get("root") or lg.get("tradingClass") or str(t.get("underlying") or "").upper()})
            held[k] = held.get(k, 0.0) + float(lg["qty"])
    ibkr = st.extras.get("positions") or {}
    read, at_ib = ibkr.get("captured_at"), {}
    for lg in ibkr.get("legs") or []:
        if lg.get("account") == account and lg.get("right"):
            k = tickets.contract(lg)
            at_ib[k] = at_ib.get(k, 0.0) + float(lg["qty"])
    out = []
    with st.lock:
        rows = tickets.others(st.con, st.settings, account)
        open_yet = {r["id"] for r in tickets.others(st.con, st.settings, account, read)} if read else {r["id"] for r in rows}

    def in_book(lg: dict) -> bool:
        k, side = tickets.contract(lg), 1 if lg["qty"] > 0 else -1
        return side * (held.get(k, 0.0) - at_ib.get(k, 0.0)) > -1e-9
    for r in rows:
        if r["closing"] or (r["id"] not in open_yet and all(in_book(lg) for lg in r["legs"])):
            continue
        legs = [(lg["expiry"], float(lg["strike"]), lg["right"], lg["left"] if lg["qty"] > 0 else -lg["left"]) for lg in r["legs"]]
        if r["rolling"]:        # only what it risks beyond the legs it lets go: the book already counts those
            old = [{**lg, "qty": lg["left"] if lg["qty"] > 0 else -lg["left"]} for lg in r["freed"]]
            more = tickets.roll_adds([{"expiry": e, "strike": k, "right": right, "qty": q} for e, k, right, q in legs], old, r["cost"])
            if more > 0:
                out.append((r["id"], str(r["strategy"] or "").upper(), more))
            continue
        pos: dict = {}
        for e, k, right, q in legs:
            pos[(e, k, right)] = pos.get((e, k, right), 0.0) + q
        out.append((r["id"], str(r["strategy"] or "").upper(), math.inf if limits.uncapped(pos) else -min(limits.worst(pos, -r["cost"]), 0.0)))
    return out


def _room(st, body: dict) -> list[dict]:
    """Your worst-case caps this trade counts towards (risk/limits.py): [{name, used, cap, waiting}] in % of NAV, `used` by
    what is open now and by the tickets in `waiting` (_waiting). A cap you have not set is left out; `used` is null when one
    of them can't be priced at its worst."""
    book, acct = inputs.current(st), body["account"]
    if body.get("closing") is True or body.get("rolling") is True or not book or book.get("demo"):
        return []
    vals = limits.Limits(st.con, st.lock, st.settings).current()["values"]
    navs = limits.navs_usd(book.get("margins"))
    by, sent = limits.worst_by(book.get("trades") or [], navs).get(acct) or {}, None
    out = []
    for key, name in ((str(body.get("strategy") or "").upper(), None), ("total", "all open trades")):
        cap = limits.value_for(vals, f"cap:{key}", acct)
        if cap is None:
            continue
        w = by.get(key) or {"pct": 0.0, "open_ended": 0, "unpriced": 0}
        sent = _waiting(st, book, acct) if sent is None else sent
        mine = [x for x in sent if key in ("total", x[1])]
        more = sum(usd for *_, usd in mine)
        blind = w["open_ended"] or w["unpriced"] or w["pct"] is None or (mine and (math.isinf(more) or not navs.get(acct)))
        out.append({"name": name or f"all {key} trades", "used": None if blind else round(w["pct"] + (100 * more / navs[acct] if mine else 0.0), 1),
                    "cap": cap, "waiting": [i for i, *_ in mine]})
    return out


def _roll_size(st, body: dict) -> dict | None:
    """The line about a roll's own size: what it adds to the most he can lose, and your cap on all trades with it. None for anything else."""
    if body.get("rolling") is not True:
        return None
    line = lambda state, text: ticket_checks._line("size", "Added risk", state, text)  # noqa: E731
    try:
        sym, acct = str(body.get("symbol") or "").strip().upper(), body["account"]
        combos = tickets.mark_roll(st.settings, acct, sym, tickets.legs_only(body, str(body["source"]), sym), st.extras.get("positions"))
        limit = body["combos"][0].get("limit")
        if not isinstance(limit, (int, float)) or isinstance(limit, bool) or not math.isfinite(limit):
            return line(ticket_checks.MISSING, "set a limit first: what it adds depends on the price")
        opened, freed = tickets.roll_cash(combos)
        lots = tickets.lots_of(body)
        big = lambda xs: [{**x, "qty": x["qty"] * lots} for x in xs]  # noqa: E731
        more = tickets.roll_adds(big(opened), big(freed), 100 * lots * limit)
    except (tickets.TicketError, KeyError, IndexError, TypeError, ValueError):   # the other lines say what is wrong with it
        return None
    if more <= 0:
        return line(ticket_checks.OK, "it can lose no more than the legs it replaces")
    if math.isinf(more):
        return line(ticket_checks.WARN, "nothing caps what the new legs can lose")
    text, room, book = f"it can lose ${more:,.0f} more than before", _room(st, {**body, "rolling": False}), inputs.current(st) or {}
    nav = limits.navs_usd(book.get("margins")).get(acct)
    for r in room:
        if r["used"] is None or not nav:
            return line(ticket_checks.WARN, f"{text}; your cap on {r['name']} can't be checked: a trade isn't priced")
        if (after := r["used"] + 100 * more / nav) > r["cap"]:
            return line(ticket_checks.WARN, f"{text}: {r['name']} at their worst would be {after:.1f}% of the account, over your {r['cap']:g}%")
    return line(ticket_checks.OK, text + (", inside your caps" if room else ""))


def _spot(st, book: dict, sym: str) -> float | None:
    """The price behind a new trade: a trade he holds on it, else the last Find ideas read."""
    held = next((t["spot"] for t in book.get("trades") or [] if str(t.get("underlying") or "").upper() == sym and t.get("spot")), None)
    if held or sym == "SPX":
        return held or book.get("spx")
    box = st.extras.get("stocks") or {}
    if seen := (box.get("models") or {}).get(sym):
        return seen["spot"]
    rows = [*(box.get("quick") or {}).values(), *((box.get("structurer") or {}).get("rows") or [])]
    return next((s for r in rows if str((r.get("cs") or {}).get("ticker") or "").upper().replace("-", ".") == sym and (s := (r.get("chain") or {}).get("spot"))), None)


def _worst(body: dict, prices: dict) -> float | None:
    """US$ one lot can lose by its own legs at the mid, every option worth only what it is in the money by: inf when nothing caps it,
    None without a price for each."""
    legs = [lg for c in body.get("combos") or [] for lg in c.get("legs") or []]
    mids = [q.get("mid") for q in prices.get("legs") or []]

    def held(some: list[dict]) -> dict:
        pos: dict = {}
        for lg in some:
            k = (str(lg["expiry"]).replace("-", "")[:8], float(lg["strike"]), lg["right"])
            pos[k] = pos.get(k, 0.0) + float(lg["qty"])
        return pos
    # each combo is an order of its own: a call bought in another one caps nothing until that one fills too
    if any(limits.uncapped(held(c.get("legs") or [])) for c in body.get("combos") or []):
        return math.inf
    pos = held(legs)
    if not legs or len(mids) != len(legs) or any(m is None for m in mids):
        return None
    return -min(limits.worst(pos, -100 * sum(float(lg["qty"]) * m for lg, m in zip(legs, mids))), 0.0)


def _fits(st, body: dict, prices: dict) -> list[dict]:
    """How many lots of this trade fit under the limits for one trade, a bad day and a crash (risk/badday.headroom), against
    the limits in force and the ones he is trying. Nothing for a close or a roll, or without a real book."""
    book, acct = inputs.current(st), body["account"]
    if body.get("closing") is True or body.get("rolling") is True or not book or book.get("demo"):
        return []
    lm = limits.Limits(st.con, st.lock, st.settings)
    cur, now = lm.current(), datetime.now(timezone.utc)
    try:
        ticket = badday.of_ticket(body, [q.get("mid") for q in prices.get("legs") or []], _spot(st, book, str(body.get("symbol") or "").strip().upper()), now)
        most = body.get("max_loss")
        if isinstance(most, (int, float)) and not isinstance(most, bool):
            own = _worst(body, prices)              # the page's own figure can't make a trade look smaller than its legs say, nor stand in for them
            most = None if own is None else max(abs(float(most)), own)
        return badday.headroom(book.get("trades") or [], ticket, float(most) if isinstance(most, (int, float)) and not isinstance(most, bool) else None,
                               limits.navs_usd(book.get("margins")).get(acct), acct, cur["values"], lm.trial_values(), now, book.get("smiles"), cur["move"])
    except (KeyError, TypeError, ValueError):   # a leg that can't be read: the Legs line, or `create`, says so
        return []


@router.post("/tickets", dependencies=[Depends(security.require_token)])
def post_ticket(body: dict = Body(...)) -> dict:
    """Send to Stage: {source: index | stocks, symbol, account, name, strategy, quantity, combos: [{name, legs, limit}]}, with `closing` for a close and `rolling` for a roll sent as one order, and
    `standing` for a target order that waits in TWS until it fills or is cancelled.
    `plan`: {own: {target_usd, stop_usd, time_dte}, why} his own numbers and reason, kept with a new trade (tradeplan/).
    A trade the hub marks Stand aside still goes through, with the warning on its ticket (his choice, 22 Dec 2026). One
    without a fresh quote for every leg doesn't: the hub looks the legs up itself, whatever the request says."""
    st, body = state.get(), _mine(body)
    ticket = _run(tickets.create, st.settings, body, positions=st.extras.get("positions"), warning=_warning(st, body), prices=_look_up(st, body),
                  book=inputs.current(st), spot=_spot_for(st, body))
    from trading_hub.tradeplan import service as trade_plans
    trade_plans.save_with_ticket(st, ticket, body)
    return ticket


@router.post("/tickets/{tid}/confirm", dependencies=[Depends(security.require_token)])
def post_confirm(tid: int, body: dict = Body(...)) -> dict:
    st = state.get()
    _run(tickets.require_process, st.settings)
    t = _run(tickets.get, tid)
    return _run(tickets.confirm, st.settings, tid, str(body.get("symbol") or ""), body.get("ticked") is True,
                positions=st.extras.get("positions"), warning=_warning(st, t), book=inputs.current(st), spot=_spot_for(st, t))


@router.post("/tickets/{tid}/retry", dependencies=[Depends(security.require_token)])
def post_retry(tid: int) -> dict:
    """The combos of a failed ticket that never reached TWS, as a new ticket to confirm."""
    st = state.get()
    t = _run(tickets.get, tid)
    return _run(tickets.retry, st.settings, tid, positions=st.extras.get("positions"), warning=_warning(st, t), book=inputs.current(st), spot=_spot_for(st, t))


@router.post("/tickets/{tid}/not-in-tws", dependencies=[Depends(security.require_token)])
def post_not_in_tws(tid: int) -> dict:
    """He looked and the order isn't in TWS: the hub stops counting it. Changes the hub's own note only, nothing in TWS."""
    return _run(tickets.not_in_tws, tid)


@router.post("/tickets/{tid}/cancel", dependencies=[Depends(security.require_token)])
def post_cancel(tid: int) -> dict:
    return _run(tickets.cancel, tid)
