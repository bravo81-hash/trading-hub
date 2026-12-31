"""Stage routes (J1, hub side). Tickets only: the staging process (client 77) places them, never this server."""
from __future__ import annotations

import asyncio
import math
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub import hedge_ticket, snapshot, state, ticket_checks, ticket_prices, tickets
from trading_hub.core import clock, security, smsf
from trading_hub.index import service as index_service
from trading_hub.risk import badday, budget, impact, inputs, limits, plans, stress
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
    """The shared verdict on a new trade, or None for a close, a roll or a hedge. Read before the ticket lock is taken: it can build a snapshot."""
    if t.get("closing") is True or t.get("rolling") is True or hedge_ticket.is_hedge(t):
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
    """The cash behind the short puts a new Stocks ticket (or an SMSF index one) leaves bare, or None for any other ticket."""
    try:
        legs, freed = cash.opens(body), None
        if body.get("rolling") is True and legs:
            sym = str(body.get("symbol") or "").strip().upper()
            legs, freed = tickets.roll_cash(tickets.mark_roll(st.settings, body["account"], sym, tickets.legs_only(body, str(body["source"]), sym), st.extras.get("positions")))
        with st.lock:
            return tickets.cash_check(st.con, st.settings, inputs.current(st), body["account"], legs, tickets.lots_of(body), freed=freed, index=body.get("source") == "index")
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
    fits: what one lot does to the limits for one trade, a bad day and a crash, worst: what one lot can lose by its own legs, every
    order on its own ({usd, open: nothing caps it, orders}), impact: the whole book's S&P exposure and margin before it and what
    one lot adds (risk/impact.py)}. Makes nothing."""
    st, body = state.get(), _mine(body)
    prices, money, warning = _look_up(st, body), _cash(st, body), _warning(st, body)
    lines = ticket_checks.rows(st, body, prices, warning, money, _spot_for(st, body))
    if size := _roll_size(st, body):
        lines.append(size)
    block = _symbol_problem(body) or (None if body.get("closing") is True else tickets.price_problem(st.settings, prices)) or cash.problem(body["account"], money)
    return {"block": block or ticket_checks.first_stop(lines), "warning": warning, "prices": prices, "cash": money, "lines": lines,
            "nav": _nav(st, body["account"]), "room": _room(st, body), "fits": _fits(st, body, prices), "worst": _said(body, prices), "impact": _impact(st, body, prices)}


def _said(body: dict, prices: dict) -> dict | None:
    """`_worst` for the Size line: JSON has no inf, so a loss without a cap is a word of its own. A leg that can't be
    read leaves it unknown (usd None), never the page's own figure."""
    if body.get("source") == "hedge":       # its own Size line says what a move costs
        return None
    try:
        w = _worst(body, prices)
    except (KeyError, TypeError, ValueError):
        w = None
    return {"usd": None if w is None or math.isinf(w) else round(w, 2), "open": w is not None and math.isinf(w), "orders": sum(1 for c in body.get("combos") or [] if isinstance(c, dict) and c.get("legs"))}


def _nav(st, account: str) -> float | None:
    """This account's own NAV or nothing: `nav_min` falls back to the smallest of all accounts."""
    return index_service.nav_min(st, account) if account in ((st.extras.get("risk") or {}).get("per_account") or {}) else None


def _on_the_way(st, book: dict, account: str) -> list[dict]:
    """Today's other new trades and rolls on Stage or in TWS that the book doesn't show yet (ticket_claims rows, `open`: still not filled at the
    last positions read). The book (ONE's trades) shows one once it has filled and the book holds as many of each contract as
    IBKR does: adding to a spread he already had looks the same but for the number."""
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
    with st.lock:
        rows = tickets.others(st.con, st.settings, account)
        open_yet = {r["id"] for r in tickets.others(st.con, st.settings, account, read)} if read else {r["id"] for r in rows}

    def in_book(lg: dict) -> bool:
        k, side = tickets.contract(lg), 1 if lg["qty"] > 0 else -1
        return side * (held.get(k, 0.0) - at_ib.get(k, 0.0)) > -1e-9
    return [{**r, "open": r["id"] in open_yet} for r in rows if not r["closing"] and (r["id"] in open_yet or not all(in_book(lg) for lg in r["legs"]))]


def _waiting(st, book: dict, account: str, free: dict | None = None) -> list[tuple[int, str, float]]:
    """[(id, STRATEGY, US$ it can lose)] of those, at their own limits and by the caps' own measure (limits.worst): two trades sent in
    one session must not each be checked as if the other weren't there. `free` (budget.rows: shares not yet
    covering a call): what each loses when it goes badly instead, and a call his shares cover takes them out of `free`."""
    out = []
    for r in _sales_first(_on_the_way(st, book, account)):
        if r.get("source") == "hedge":      # a future or shares against the book: no trade of a strategy, so in none of these caps (`_hedges_bad`)
            _sells(r, account, free)
            continue
        legs = [(lg["expiry"], float(lg["strike"]), lg["right"], lg["left"] if lg["qty"] > 0 else -lg["left"]) for lg in r["legs"]]
        if r["rolling"]:        # only what it risks beyond the legs it lets go: the book already counts those
            old = [{**lg, "qty": lg["left"] if lg["qty"] > 0 else -lg["left"]} for lg in r["freed"]]
            more = tickets.roll_adds([{"expiry": e, "strike": k, "right": right, "qty": q} for e, k, right, q in legs], old, r["cost"])
            if more > 0:
                out.append((r["id"], str(r["strategy"] or "").upper(), more))
            continue
        lost = 0.0
        for some, cost in r["orders"]:        # one can fill without the other, so none caps another
            pos: dict = {}
            for lg in some:
                k = (lg["expiry"], float(lg["strike"]), lg["right"])
                pos[k] = pos.get(k, 0.0) + (lg["left"] if lg["qty"] > 0 else -lg["left"])
            own = [{"expiry": e, "strike": k, "right": right, "qty": q} for (e, k, right), q in pos.items()]
            key, n = (account, r["symbol"]), 100 * budget.short_calls(own) if limits.uncapped(pos) else 0.0
            if n and free is not None and n <= free.get(key, 0.0) + 1e-6:
                free[key] -= n
                lost += budget.covered_loss(own, -cost)
            else:
                lost += math.inf if n else -min(limits.worst(pos, -cost), 0.0)
        card = str(r["strategy"] or "").upper()
        out.append((r["id"], card, budget.of_waiting(card, lost, r["orders"]) if free is not None else lost))
    return out


def _sales_first(rows: list[dict]) -> list[dict]:
    """The hedges first: shares one of them sells stand behind no call on the way, whichever ticket he made first (BUG-189)."""
    return sorted(rows, key=lambda r: r.get("source") != "hedge")


def _sells(r: dict, account: str, free: dict | None) -> None:
    """Shares a hedge on the way sells can't stand behind a new call."""
    if free is not None:
        key = (account, r["symbol"])
        free[key] = max(free.get(key, 0.0) - sum(lg["left"] for lg in r["legs"] if lg["sec"] == "STK" and lg["qty"] < 0), 0.0)


def _hedges_bad(st, data: dict, account: str) -> list[tuple[int, float]]:
    """[(id, US$)] of the futures and share hedges on the way: what each adds to the risk budget by its own measure (budget.rows). One that takes risk off
    adds nothing, and isn't counted as help before it has filled: neither for the book nor for another ticket. So those that add to the market and those
    that take away are summed apart, and the side that comes out worse counts (BUG-189). inf when it takes the shares from behind a sold call."""
    rows = [r for r in _on_the_way(st, {**data, "trades": stress.whole(data)[0]}, account) if r.get("source") == "hedge" and r["open"]]
    if not rows:
        return []
    start = budget.used(budget.rows(data)[0], account)

    def side(up: bool) -> dict:
        held, most, blind, out = list(data.get("held") or []), start["usd"], start["unknown"], {}
        for r in (r for r in rows if ((r["legs"][0]["qty"] > 0) != (r["symbol"] == "SH")) == up):
            for lg in r["legs"]:
                n, one = lg["left"], hedge_ticket.held_row(r["symbol"], 1 if lg["qty"] > 0 else -1, r["px"])
                held.append({**one, "id": f"ticket:{r['id']}", "name": f"ticket {r['symbol']}", "account": account, "qty": n * one["qty"], "usd": n * one["usd"]})
            now = budget.used(budget.rows({**data, "held": held})[0], account)
            out[r["id"]] = math.inf if now["unknown"] > blind else max(now["usd"] - most, 0.0)
            most, blind = max(most, now["usd"]), max(blind, now["unknown"])
        return out
    worse = max(side(True), side(False), key=lambda out: sum(out.values()))
    return [(r["id"], worse.get(r["id"], 0.0)) for r in rows]


def waiting_bad(st, data: dict, accounts: list[str]) -> list[dict]:
    """[{id, account, usd}] for the Risk budget and Limits pages, which count what is held: a ticket on the way isn't in their sum, so they say
    what it would add, as Send to Stage does. `usd` null when nothing caps it."""
    if data.get("demo"):
        return []
    whole, free = {**data, "trades": stress.whole(data)[0]}, budget.rows(data)[1]
    return [{"id": i, "account": a, "usd": None if math.isinf(usd) else round(usd)} for a in accounts
            for i, usd in sorted([*((i, usd) for i, _card, usd in _waiting(st, whole, a, free)), *_hedges_bad(st, data, a)])]


def _room(st, body: dict) -> list[dict]:
    """Your worst-case caps this trade counts towards (risk/limits.py): [{name, used, cap, waiting}] in % of NAV, `used` by
    what is open now and by the tickets in `waiting` (_waiting). A cap you have not set is left out; `used` is null when one
    of them can't be priced at its worst."""
    book, acct = inputs.current(st), body["account"]
    if body.get("closing") is True or body.get("rolling") is True or body.get("source") == "hedge" or not book or book.get("demo"):
        return []
    vals = limits.Limits(st.con, st.lock, st.settings).current()["values"]
    navs = limits.navs_usd(book.get("margins"))
    by, sent = limits.worst_by([*(book.get("trades") or []), *(book.get("extra") or [])], navs).get(acct) or {}, None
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
    None without a price for each. Each combo is an order of its own that can fill alone, so their losses add up: none caps another."""
    combos = [c.get("legs") or [] for c in body.get("combos") or []]
    mids = [q.get("mid") for q in prices.get("legs") or []]

    def held(some: list[dict]) -> dict:
        pos: dict = {}
        for lg in some:
            k = (str(lg["expiry"]).replace("-", "")[:8], float(lg["strike"]), lg["right"])
            pos[k] = pos.get(k, 0.0) + float(lg["qty"])
        return pos
    if any(limits.uncapped(held(c)) for c in combos):
        return math.inf
    if not any(combos) or len(mids) != sum(map(len, combos)) or any(m is None for m in mids):
        return None
    total, at = 0.0, 0
    for legs in filter(None, combos):
        cash = -100 * sum(float(lg["qty"]) * m for lg, m in zip(legs, mids[at:at + len(legs)]))
        total, at = total - min(limits.worst(held(legs), cash), 0.0), at + len(legs)
    return total


def _fits(st, body: dict, prices: dict) -> list[dict]:
    """How many lots of this trade fit under the limits for one trade, a bad day and a crash (risk/badday.headroom), against
    the limits in force and the ones he is trying. Nothing for a close or a roll, or without a real book."""
    book, acct = inputs.current(st), body["account"]
    if body.get("closing") is True or body.get("rolling") is True or body.get("source") == "hedge" or not book or book.get("demo"):
        return []
    lm = limits.Limits(st.con, st.lock, st.settings)
    cur, now = lm.current(), datetime.now(timezone.utc)
    try:
        ticket = badday.of_ticket(body, [q.get("mid") for q in prices.get("legs") or []], _spot(st, book, str(body.get("symbol") or "").strip().upper()), now)
        most = body.get("max_loss")
        if isinstance(most, (int, float)) and not isinstance(most, bool):
            own = _worst(body, prices)              # the page's own figure can't make a trade look smaller than its legs say, nor stand in for them
            most = None if own is None else max(abs(float(most)), own)
        whole = {**book, "trades": stress.whole(book)[0]}
        items, free = budget.rows(book, limits.value_for(cur["values"], "bad:A14"), plans.PlanStore(st.con, st.lock).all())
        spent = budget.used(items, acct)
        spent["usd"] += sum(usd for *_, usd in _waiting(st, whole, acct, free)) + sum(usd for _, usd in _hedges_bad(st, book, acct))
        spent["left"] = sum(1 for x in budget.left_out(book) if x["account"] == acct)
        spent["free"] = free.get((acct, str(body.get("symbol") or "").strip().upper()), 0.0)
        return badday.headroom(whole["trades"], ticket, float(most) if isinstance(most, (int, float)) and not isinstance(most, bool) else None,
                               limits.navs_usd(book.get("margins")).get(acct), acct, cur["values"], lm.trial_values(), now, book.get("smiles"), cur["move"], spent)
    except (KeyError, TypeError, ValueError):   # a leg that can't be read: the Legs line, or `create`, says so
        return []


def _impact(st, body: dict, prices: dict) -> dict | None:
    """The book before this order and what one lot changes. Nothing without a real book."""
    from trading_hub.api.risk_trades import _links
    book, acct = inputs.current(st), body["account"]
    if not book or book.get("demo"):
        return None
    sym, now = str(body.get("symbol") or "").strip().upper(), datetime.now(timezone.utc)
    try:
        unit = None
        if body.get("source") == "hedge":
            side, mid = 1 if body["combos"][0]["legs"][0]["qty"] > 0 else -1, (prices.get("legs") or [{}])[0].get("mid")
            spot, ticket, unit = mid, None, hedge_ticket.held_row(sym, side, mid)
        else:
            spot = _spot(st, book, sym)
            ticket = badday.of_ticket(body, [q.get("mid") for q in prices.get("legs") or []], spot, now)
        order = "close" if body.get("closing") is True else "roll" if body.get("rolling") is True else "open"
        free, sent = budget.rows(book)[1], []
        for r in _sales_first(_on_the_way(st, {**book, "trades": stress.whole(book)[0]}, acct)):       # first: their calls take their shares before this one's do
            if r.get("source") == "hedge":
                got = [hedge_ticket.takes(acct, r["symbol"], 1 if lg["qty"] > 0 else -1, r["px"])[0] for lg in r["legs"]]
                _sells(r, acct, free)
                sent.append((r["id"], sum(lg["left"] * x for lg, x in zip(r["legs"], got)) if r["open"] else 0.0))
                continue
            usd, used = impact.of_waiting(r["orders"], acct, r["symbol"], _spot(st, book, r["symbol"]), free.get((acct, r["symbol"]), 0.0)) if not r["rolling"] else (None, 0.0)
            free[(acct, r["symbol"])] = free.get((acct, r["symbol"]), 0.0) - used
            sent.append((r["id"], usd if r["open"] else 0.0))        # filled, but not in the ONE report yet: IBKR's margin already counts it
        if unit:
            usd, how = hedge_ticket.takes(acct, sym, side, mid)
            margin = {"usd": usd and round(usd, 2), "how": how, "why": how if usd is None else None, "lots": None}
        else:
            margin = impact.margin_of(ticket, acct, sym, spot, free.get((acct, sym), 0.0), order)
        return impact.build(book, now, _links(st, book, sym), ticket, acct, margin, sent, unit)
    except (KeyError, TypeError, ValueError):   # a leg that can't be read: the Legs line, or `create`, says so
        return None


@router.get("/after")
def get_after() -> dict:
    """C31: the book now and when every order that waits on Stage or in TWS fills, per account: a 5% day, a crash, the money tied up, what 1% and a day are worth."""
    from trading_hub.api.risk_trades import _betas, _meta, _now
    from trading_hub.risk import after
    st = state.get()
    book = inputs.current(st)
    if not book:
        return {"status": "missing", "why": "the hub has no prices of your trades yet"}
    now = _now(book)
    navs, read, rows = limits.navs_usd(book.get("margins")), (st.extras.get("positions") or {}).get("captured_at"), []
    for acct in sorted(set(navs) | {t["account"] for t in book["trades"]}):
        with st.lock:
            on = [(r, tickets.get(st.con, r["id"])) for r in tickets.others(st.con, st.settings, acct, read)]
        free = budget.rows(book)[1]
        mine = [x for x in inputs.everything(book) if x["account"] == acct]
        for r, t in on:
            first = t["combos"][0]["legs"][0]
            share = r["legs"][0]["left"] / abs(first["qty"]) if r["legs"] else 0.0       # lots still to fill
            row = {"id": t["id"], "name": t["name"], "account": acct, "lots": share, "ticket": None, "usd": None, "why": None, "usd_why": None}
            rows.append(row)
            if t["hedge"]:
                row["why"] = row["usd_why"] = "futures and shares are not in this sum"
                continue
            try:
                spot = _spot(st, book, t["symbol"])
                row["ticket"] = badday.of_ticket(t, [q.get("mid") for q in (t.get("prices") or {}).get("legs") or []], spot, now)
                if not t["closing"] and not t["rolling"]:
                    m = impact.margin_of(row["ticket"], acct, t["symbol"], spot, free.get((acct, t["symbol"]), 0.0), "open")
                    row["usd"], row["usd_why"] = None if m["usd"] is None else m["usd"] * share, m["why"]
                else:       # BUG-224: one close or roll that waits left "money tied up" blank for the whole account
                    shares = sum(h["qty"] for h in book.get("held") or [] if h["kind"] == "STK" and (h["account"], h["underlying"]) == (acct, t["symbol"]))
                    raw = impact.trade_of(mine, t["name"])
                    shares -= sum(100 * budget.short_calls(x["legs"]) for x in mine if x is not raw and x["underlying"] == t["symbol"])       # the same shares stand behind one call only (BUG-229)
                    row["usd"], row["usd_why"] = impact.change_of(raw, row["ticket"], share, max(shares, 0.0), now)
            except (KeyError, TypeError, ValueError):
                row["why"] = row["usd_why"] = "its legs can't be read"
    move = limits.Limits(st.con, st.lock, st.settings).current()["move"]
    return {**after.build(inputs.everything(book), book.get("margins"), now, _betas(st, book), book.get("smiles"), move, rows, book.get("held"), book.get("held_out")), **_meta(st, book)}


@router.post("/hedge", dependencies=[Depends(security.require_token)])
async def post_hedge(body: dict = Body(...)) -> dict:
    """A hedge he picked, made ready for a ticket: {source, symbol, side} for a future or shares, {source, symbol, legs} for options. Reads
    the live price of each leg and answers {legs, moved: what had to go to a listed strike or expiry, most: the largest ticket}. Makes nothing."""
    from trading_hub.api import modeler as MD  # noqa: N812
    from trading_hub.modeler import chain as C  # noqa: N812
    from trading_hub.stocks import service as SV  # noqa: N812
    st, source, sym = state.get(), str(body.get("source") or ""), str(body.get("symbol") or "").strip().upper()
    if why := _symbol_problem({"source": source, "symbol": sym}):
        raise HTTPException(422, why)
    book = MD._book(st)
    now = MD._now(book)
    if source == "hedge":
        side = body.get("side")
        if side not in (1, -1) or isinstance(side, bool):
            raise HTTPException(422, "say whether the hedge buys or sells")
        try:
            q = await hedge_ticket.read(st, sym, datetime.now(timezone.utc))
        except LookupError as e:
            raise HTTPException(502, str(e)) from e
        return {"legs": [{**hedge_ticket.leg(sym, side, clock.us_date()), "mid": q["mid"]}], "moved": [], "tick": hedge_ticket.PLAIN[sym].tick, "most": hedge_ticket.PLAIN[sym].most}
    legs, S_ = MD._legs(body.get("legs")), SV.settings_for(st.settings)
    if not legs:
        raise HTTPException(422, "no legs")
    try:
        async with MD._locks.setdefault(sym, asyncio.Lock()):
            ch = await MD._chain(st, book, sym, now)
            legs, moved = hedge_ticket.nearest(ch["listed"], legs, clock.us_date(now))
            if ch["source"] == "yahoo" and (new := [e for e in {x["expiry"] for x in legs} if not ch["listed"][e]["strikes"]]):
                await MD._add(st, ch, [], new, S_, now)       # Yahoo's strikes come with the expiry
            legs, off = hedge_ticket.on_strikes(ch["listed"], legs, ch["spot"])
            wants = [C.key(x["expiry"], x["strike"], x["right"]) for x in legs]
            if due := [*C.missing(ch, wants), *C.old(ch, wants, now)]:
                await MD._add(st, ch, due, [], S_, now)
    except LookupError as e:
        raise HTTPException(409, f"{sym}: {e}") from e
    return SV.jsonable({"legs": [{**x, "mid": ch["quotes"][w]["mid"]} for x, w in zip(legs, wants, strict=True)], "moved": [*moved, *off], "most": tickets.MAX_LOTS})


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
