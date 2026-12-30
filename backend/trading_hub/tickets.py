"""Stage tickets (J1, hub side): what Index sends to Stage, and the confirm step. No order code here.

A ticket is a row in `stage_tickets`: the combos to stage (legs by class, expiry, strike and right; a signed
limit per combo, + debit / − credit), lots and the account alias. Index (`source: index`, SPX/RUT on Cboe),
since 16 Dec 2026 Stocks (`source: stocks`, single-stock/ETF options routed SMART), and since 29 Dec 2026 the hedge pages
(`source: hedge`, one future or share order, see hedge_ticket.py) create one.
It becomes `confirmed` only when staging is switched on, the box is ticked and the symbol is typed. The
staging process (trading_hub.staging, client 77, its own process) picks up confirmed tickets, places them
with transmit=False and writes back `staged` or `failed`. The hub never imports the staging package.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import replace
from datetime import datetime, timedelta
from itertools import combinations

from trading_hub import hedge_ticket, ticket_claims
from trading_hub.core import calendar, clock, db, smsf
from trading_hub.core.tws import places, port_mode, where
from trading_hub.index import conflicts as clash
from trading_hub.risk import limits
from trading_hub.stocks import cash
from trading_hub.twin import role

db.migration("stage:1", """
CREATE TABLE IF NOT EXISTS stage_tickets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created     TEXT NOT NULL,
    source      TEXT NOT NULL,
    strategy    TEXT,
    account     TEXT NOT NULL,
    symbol      TEXT NOT NULL,
    name        TEXT NOT NULL,
    quantity    INTEGER NOT NULL,
    combos      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'new',
    confirmed   TEXT,
    staged      TEXT,
    result      TEXT,
    note        TEXT
);
CREATE TABLE IF NOT EXISTS stage_heartbeat (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    ts          TEXT NOT NULL,
    connected   INTEGER NOT NULL,
    port        INTEGER,
    detail      TEXT
)
""")

# 24 Dec 2026: TWS on two computers, one login. Which of tws.places the staging process is on.
db.migration("stage:place", """
ALTER TABLE stage_heartbeat ADD COLUMN place TEXT
""")

# 22 Dec 2026 (Meta Muse review): a close is checked against what you hold, and the clash result is kept.
db.migration("stage:2", """
ALTER TABLE stage_tickets ADD COLUMN closing INTEGER NOT NULL DEFAULT 0;
ALTER TABLE stage_tickets ADD COLUMN checks TEXT
""")

# 23 Dec 2026 (second review): when a retried ticket's limits were first set, the quotes behind them, and the IBKR
# account the alias meant when it was confirmed. The account ID stays in this file: `_row` never returns it.
db.migration("stage:3", """
ALTER TABLE stage_tickets ADD COLUMN priced TEXT;
ALTER TABLE stage_tickets ADD COLUMN prices TEXT;
ALTER TABLE stage_tickets ADD COLUMN account_id TEXT
""")

# 26 Dec 2026: a target order stands in TWS until it fills or is cancelled (GTC); every other order is for the day.
db.migration("stage:4", """
ALTER TABLE stage_tickets ADD COLUMN tif TEXT NOT NULL DEFAULT 'DAY'
""")

SYMBOLS = {"SPX": {"SPX", "SPXW"}, "RUT": {"RUT", "RUTW"}}
STATUSES = ("new", "confirmed", "staging", "staged", "failed", "cancelled", "expired")
SOURCES = ("index", "stocks", "hedge")
# Stocks tickets: a plain US ticker (BRK.B style allowed); cash-settled indexes go through Index, never SMART.
STOCK_TICKER = re.compile(r"^[A-Z][A-Z0-9]{0,5}(\.[A-Z])?$")
NOT_STOCKS = {"SPX", "SPXW", "RUT", "RUTW", "NDX", "NDXP", "XSP", "VIX", "DJX", "OEX", "XEO", "MRUT"}
MAX_LOTS = 50
HEARTBEAT_S = 30
TTL_NEW_MIN = 60          # staging.ticket_ttl_min: an unconfirmed ticket's limit is too old after this
TTL_CONFIRMED_MIN = 10    # staging.confirmed_ttl_min: a confirmed ticket never waits for a later session
SAME_TICKET_S = 120       # an identical ticket sent again inside this window is a double click, not a second order
BASE_ACCOUNTS = ("MGN", "SMSF")
UNSEEN = (None, "sent_unseen")    # sent, and TWS has not reported it: normal while transmit is off (staging/orders.progress)
LIVE_SOURCES = ("tws", "yahoo")   # ticket_prices.look_up: a real quote for every leg (Yahoo's are late, and say so)


class TicketError(ValueError):
    """A ticket that can't be created or confirmed; the message says why."""


def enabled(settings: dict | None) -> bool:
    return bool(((settings or {}).get("staging") or {}).get("enabled", False))


def ttl_min(settings: dict | None) -> tuple[float, float, str]:
    """(minutes an unconfirmed ticket lasts, minutes a confirmed one waits, what is wrong in settings or ""). A value that
    isn't a positive number falls back to the default and is said on the Stage tab; it must never stop the staging process."""
    s, out, bad = (settings or {}).get("staging") or {}, [], []
    for key, default in (("ticket_ttl_min", TTL_NEW_MIN), ("confirmed_ttl_min", TTL_CONFIRMED_MIN)):
        v = s.get(key, default)
        good = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0
        out.append(float(v if good else default))
        if not good:
            bad.append(f"staging.{key} is {v!r}, not a number of minutes: using {default}")
    return out[0], out[1], "; ".join(bad)


def account_id(settings: dict | None, alias: str) -> str | None:
    """The IBKR account ID for a ticket's alias, from settings ``accounts`` (settings.local.yaml); None if unset."""
    want = smsf.alias(alias)   # tickets hold BORG, settings may say Borg
    v = next((str(x or "").strip() for k, x in ((settings or {}).get("accounts") or {}).items() if smsf.alias(k) == want), "")
    return v if v and v != "U0000000" else None


def classes_for(source: str, symbol: str) -> set[str]:
    """Option trading classes a ticket's legs may use: SPX/SPXW (or RUT/RUTW) for Index, the ticker for Stocks."""
    return SYMBOLS[symbol] if source == "index" else {symbol}


def check_symbol(source: str, symbol: str) -> None:
    if source == "index":
        if symbol not in SYMBOLS:
            raise TicketError("Index stages SPX or RUT combos only")
    elif source == "hedge":
        if symbol not in hedge_ticket.PLAIN:
            raise TicketError(f"{symbol or 'no ticker'}: a hedge without options is {', '.join(hedge_ticket.PLAIN)} only")
    elif not STOCK_TICKER.match(symbol) or symbol in NOT_STOCKS:
        raise TicketError(f"{symbol or 'no ticker'}: Stocks stages single-stock or ETF options only")


def _plain(lg: dict, symbol: str) -> dict:
    """The one leg of a futures or share hedge: a side and nothing else is taken from the request, but its month has to be the one the hub would use."""
    want = hedge_ticket.leg(symbol, 1, clock.us_date())
    if lg.get("qty") not in (1, -1) or isinstance(lg.get("qty"), bool) or lg.get("sec") != want["sec"] or str(lg.get("expiry") or "") != want["expiry"]:
        raise TicketError(f"bad hedge leg {lg!r}: open the hedge again")
    return {**want, "qty": int(lg["qty"])}


def _leg(lg: dict, symbol: str, classes: set[str], source: str = "") -> dict:
    if source == "hedge":
        return _plain(lg, symbol)
    try:
        out = {"qty": int(lg["qty"]), "right": str(lg["right"]).upper()[:1], "strike": float(lg["strike"]),
               "expiry": str(lg["expiry"]).replace("-", "")[:8], "tradingClass": str(lg.get("tradingClass") or symbol).upper()}
    except (KeyError, TypeError, ValueError) as e:
        raise TicketError(f"bad leg {lg!r}: {e}") from e
    if out["qty"] != lg["qty"] or abs(out["qty"]) > MAX_LOTS:
        raise TicketError(f"a leg is a whole number of contracts, at most {MAX_LOTS} for one lot: {lg.get('qty')!r}")
    if out["qty"] == 0 or out["right"] not in ("C", "P") or out["strike"] <= 0 or len(out["expiry"]) != 8:
        raise TicketError(f"bad leg {lg!r}")
    if out["tradingClass"] not in classes:
        raise TicketError(f"leg class {out['tradingClass']} is not a {symbol} option")
    # a conId in the request is dropped on purpose: staging looks every leg up in TWS from the fields you confirmed,
    # so a stale or made-up id (the model chain has those) can never swap in another contract
    return {**out, "opens": True} if lg.get("opens") is True else out      # a roll's new leg, as the page means it: it can only make `mark_roll` stricter


def _combo(c: dict, symbol: str, classes: set[str], source: str = "") -> dict:
    legs = [_leg(lg, symbol, classes, source) for lg in c.get("legs") or []]
    if not legs:
        raise TicketError("a combo needs legs")
    if len(legs) > 4:
        raise TicketError(f"{c.get('name') or 'combo'} has {len(legs)} legs (max 4 per combo): "
                          "split 5-leg strategies into 2 combos (Put fly + Call calendar/diagonal)")
    seen = set()
    for lg in legs:   # 18 Dec 2026: MU "-1 900C / +2 900C" reached TWS as a BAG with one conId twice (error 6079)
        k = (lg["tradingClass"], lg["expiry"], lg["strike"], lg["right"])
        if k in seen:
            raise TicketError(f"{c.get('name') or 'combo'}: two legs are the same contract ({lg['tradingClass']} "
                              f"{lg['expiry']} {lg['strike']:g}{lg['right']}), so they would cancel or repeat: not staged")
        seen.add(k)
    lim = c.get("limit")
    if lim is None or isinstance(lim, bool) or not isinstance(lim, (int, float)) or not math.isfinite(lim):
        raise TicketError(f"{c.get('name') or 'combo'}: set a limit price (+ debit, − credit)")
    lim = round(float(lim), 2)
    if source == "hedge":
        tick = hedge_ticket.PLAIN[symbol].tick
        if len(legs) != 1 or lim == 0 or (legs[0]["qty"] > 0) != (lim > 0):
            raise TicketError(f"a hedge in {symbol} is one order: a plus price to buy, a minus price to sell")
        if abs(lim - hedge_ticket.on_tick(lim, tick)) > 1e-9:
            raise TicketError(f"{symbol} moves in steps of {tick:g}: {abs(hedge_ticket.on_tick(lim, tick)):,.2f} is the nearest price")
    if len(legs) == 1 and (lim == 0 or (legs[0]["qty"] > 0) != (lim > 0)):  # one leg is sent as a plain option order
        raise TicketError(f"{c.get('name') or 'combo'}: a bought option is a debit (+), a sold one a credit (−), never zero")
    unit = math.gcd(*(abs(lg["qty"]) for lg in legs))
    if lim and round(lim / unit, 2) == 0:   # sell 3 at -0.01 in total goes out per option, and that rounds to a free sale
        raise TicketError(f"{c.get('name') or 'combo'}: {lim:+.2f} is under a cent for each of the {unit} units TWS is sent")
    return {"name": str(c.get("name") or "Combo")[:80], "legs": legs, "limit": lim}


def legs_only(body: dict, source: str, symbol: str) -> list[dict]:
    """The request's combos with their legs read and no limit asked for: what can be checked before he sets one."""
    check_symbol(source, symbol)
    combos = [{"name": str(c.get("name") or "Combo")[:80], "legs": [_leg(lg, symbol, classes_for(source, symbol), source) for lg in c.get("legs") or []]}
              for c in body.get("combos") or []]
    if not any(c["legs"] for c in combos):
        raise TicketError("a ticket needs at least one combo")
    return combos


def lots_of(body: dict) -> int:
    try:
        return int(body.get("quantity") or 1)
    except (TypeError, ValueError):
        return 1        # `create` says what is wrong with it


def account_alias(settings: dict | None, account) -> str:
    """The account alias, upper-cased, refused unless it is one of yours: a typo such as SMSF1 must never slip past
    the SMSF rules or scope the clash check to an account that doesn't exist."""
    a = smsf.alias(account)
    if not a or a == "ALL":
        raise TicketError("pick one account (alias) in the top bar before staging")
    known = {smsf.alias(k) for k in ((settings or {}).get("accounts") or {})} | set(BASE_ACCOUNTS)
    if a not in known:
        raise TicketError(f"{a} is not one of your accounts ({', '.join(sorted(known))})")
    return a


def _held_net(held) -> dict:
    net: dict = {}
    for h in held:
        k = (h.trading_class, *h.key)
        net[k] = net.get(k, 0.0) + h.qty
    return net


def contract(lg: dict) -> tuple:
    """One option contract by its class and settlement day: IBKR and ONE date the same monthly a day apart."""
    return (lg["tradingClass"], clash.settle_expiry(lg["tradingClass"], lg["expiry"]), lg["right"], round(float(lg["strike"]), 2))


def _say(k: tuple) -> str:
    return f"{k[0]} {k[1]} {k[3]:g}{k[2]}"


def in_tws(positions: dict | None, account: str, others: list[dict] | None = None) -> tuple[dict, dict, str | None]:
    """({contract: [contracts, words]} that working limit orders in TWS would trade, the same for stops and orders with a condition, why
    it can't be read). Contracts are signed. Every program's orders and the ones typed by hand; one that belongs to a ticket in
    `others` is counted there already."""
    got = (positions or {}).get("orders")
    if not got:
        return {}, {}, None
    if got.get("status") != "ok":
        return {}, {}, str(got.get("why") or "TWS's open orders could not be read")
    mine, sure, maybe = {o["id"] for o in others or []}, {}, {}
    for o in got.get("orders") or []:
        ref = str(o.get("ref") or "").split("-")
        if o.get("account") != account or not o.get("working") or (len(ref) == 3 and ref[1].isdigit() and int(ref[1]) in mine):
            continue
        into = maybe if o.get("when") or o.get("price") is None or o.get("trigger") is not None else sure
        words = f"{o['side'].lower()} {o['units']:g} {o['symbol']} {'at ' + format(o['price'], '.2f') if into is sure else o['type']}{', stands until cancelled' if o.get('tif') == 'GTC' else ''}"
        for lg in o["legs"]:
            if lg.get("strike") is None or not lg.get("expiry"):
                continue
            x = into.setdefault(contract({**lg, "tradingClass": lg.get("root") or o["symbol"]}), [0.0, words])
            x[0] += lg["qty"] * o["units"]
    return sure, maybe, None


def closing_check(chk, account: str, symbol: str, combos: list[dict], lots: int, others: list[dict] | None = None, positions: dict | None = None) -> list[str]:
    """A closing ticket may only reduce what the account holds: every leg of every combo, on its own. Combos are never set
    off against each other, or a close in one would hide the same contract being opened in the next. `others`
    (ticket_claims.on_the_way): what another closing ticket will already close can't be closed again, or the second one
    opens a new short. The same goes for a limit order that works in TWS (`positions`), whoever put it there. Returns what he
    should know: a stop there that would stay behind, or orders that can't be read."""
    net, want, bad = _held_net(chk.held), {}, []
    taken: dict = {}
    for o in others or []:
        for lg in o["legs"] if o["closing"] else []:
            t = taken.setdefault(contract(lg), [0.0, []])
            t[0] += lg["left"]
            t[1].append(o)
    for lg in (lg for c in combos for lg in c["legs"]):
        k = contract(lg)
        q, held = lg["qty"] * lots, net.get(k, 0.0)
        want[k] = want.get(k, 0) + abs(q)
        if (held * q >= 0 or want[k] > abs(held) + 1e-9) and k not in bad:
            bad.append(k)
    if bad:
        raise TicketError(f"not a close: {account} doesn't hold enough of " + ", ".join(
            f"{c} {e} {s:g}{r}" for c, e, r, s in bad[:3]) + " at IBKR. Refresh positions, or close it in TWS")
    twice = [k for k, n in want.items() if k in taken and n + taken[k][0] > abs(net[k]) + 1e-9]
    if twice:
        c, e, r, s = twice[0]
        by = list({o["id"]: o for k in twice for o in taken[k][1]}.values())
        stands = next((o for o in by if o.get("standing") and o["status"] not in ("new", "confirmed")), None)
        if stands:
            raise TicketError(f"your target order is in the way: {ticket_claims.names([stands])} already closes {c} {e} {s:g}{r}, and both could fill. "
                              "Cancel it in TWS first, or change its price there. Once it is gone the hub sees that by itself while staging runs; one you never "
                              "transmitted: open that ticket and say it isn't in TWS")
        raise TicketError(f"already being closed by {ticket_claims.names(by)}: {account} holds {abs(net[twice[0]]):g} of {c} {e} {s:g}{r}, so a second "
                          f"close would open a new trade. {'Confirm that one or cancel it' if by[0]['status'] == 'new' else 'Use that order; if it is no longer in TWS, open that ticket and say so'}")
    sure, maybe, unread = in_tws(positions, account, others)
    clash_ = next((k for k, n in want.items() if k in sure and sure[k][0] * net[k] < 0 and n + abs(sure[k][0]) + taken.get(k, [0.0])[0] > abs(net[k]) + 1e-9), None)
    if clash_:
        raise TicketError(f"TWS already has an order that closes {_say(clash_)} ({sure[clash_][1]}), and both could fill. Cancel it in TWS first, or change "
                          "its price there, then refresh positions")
    if unread:
        return [f"can't see whether an order in TWS already closes this: {unread}"]
    left = next((k for k in want if k in maybe and maybe[k][0] * net[k] < 0), None)
    return [f"TWS has a stop on {_say(left)} ({maybe[left][1]}): cancel it once this fills, or it opens a new trade"] if left else []


def standing_problem(combos: list[dict], spot: float | None) -> str | None:
    """Why these legs get no order that stands until cancelled, or None. It takes profit weeks from now without him, so it has to be one order,
    and a short call in the money is left out (Bhavik, 26 Dec 2026): a cheap buy-back there only fills once the stock has dropped."""
    if len(combos) != 1 or len(combos[0]["legs"]) > 4:
        return "it closes in more than one order, and one could fill weeks before the other"
    calls = [float(lg["strike"]) for lg in combos[0]["legs"] if str(lg["right"])[:1] == "C" and lg["qty"] > 0]
    if calls and not spot:
        return "no price for the stock or index, so the hub can't tell whether its short call is in the money"
    if calls and min(calls) < spot:
        return f"its short {min(calls):g} call is in the money, so a cheap order would only fill after a drop"
    return None


def _netted(legs: list[dict]) -> dict:
    out: dict = {}
    for lg in legs:
        out[contract(lg)] = out.get(contract(lg), 0.0) + lg["qty"]
    return out


def _bare(net: dict, right: str) -> float:
    """Short calls (or puts) in `net` that no long one lasting at least as long stands behind."""
    # cash.need does this count for puts; a call spread is covered the same way
    return cash.need([{"right": "P", "expiry": e, "strike": k, "qty": q} for (_, e, r, k), q in net.items() if r == right and q])[1]


def _lean(net: dict) -> float:
    """Short calls that lean on a long one of a later expiry: what the SMSF may not hold on an index."""
    by: dict = {}
    for (_, e, r, _k), q in net.items():
        if r == "C":
            by[e] = by.get(e, 0.0) + q
    return sum(-q for q in by.values() if q < 0)


def _parts(combos: list[dict]) -> tuple[list[dict], list[dict]]:
    """(legs that close what is held, legs that open) of a roll whose legs are marked (`mark_roll`)."""
    legs = [lg for c in combos for lg in c["legs"]]
    return [lg for lg in legs if lg.get("off")], [lg for lg in legs if not lg.get("off")]


def mark_roll(settings: dict | None, account: str, symbol: str, combos: list[dict], positions: dict | None) -> list[dict]:
    """The combos of a roll with `off` on every leg that takes off something the account holds at IBKR. Read from the positions,
    never from the request: that is what makes the other legs the new trade."""
    chk = clash.position_check(positions, settings, account, symbol, True)
    if chk.status != "live":
        raise TicketError("a roll needs a live IBKR positions read, to know which legs you hold: refresh positions first")
    net = _held_net(chk.held)
    other = next((lg for c in combos for lg in c["legs"] if lg.get("opens") and net.get(contract(lg), 0.0) * lg["qty"] < 0), None)
    if other:
        raise TicketError(f"{_say(contract(other))} is meant to be new, but {account} holds the other side of it in another trade: the order would close that. Pick another strike")
    return [{**c, "legs": [{**lg, "off": True} if net.get(contract(lg), 0.0) * lg["qty"] < 0 else {k: v for k, v in lg.items() if k != "off"} for lg in c["legs"]]}
            for c in combos]


def _shares(positions: dict | None, account: str, symbol: str) -> float:
    """Shares of `symbol` the account holds at IBKR, never below zero."""
    return max(sum(float(lg.get("qty") or 0) for lg in (positions or {}).get("legs") or [] if lg.get("secType") == "STK" and str(lg.get("account") or "").upper() == account
                   and str(lg.get("underlying") or "").upper().replace(" ", ".") == symbol), 0.0)


def _selling(others: list[dict] | None, symbol: str) -> tuple[float, list[dict]]:
    """(shares of `symbol` that other tickets already sell, those tickets): only a hedge sells shares."""
    by = [o for o in others or [] if o.get("source") == "hedge" and o["symbol"] == symbol and any(lg["sec"] == "STK" and lg["qty"] < 0 for lg in o["legs"])]
    return sum(lg["left"] for o in by for lg in o["legs"]), by


def _covering(positions: dict | None, account: str, symbol: str, others: list[dict] | None) -> float:
    """How many short calls the account's shares can stand behind, without the ones another ticket sells (BUG-165)."""
    return max(_shares(positions, account, symbol) - _selling(others, symbol)[0], 0.0) // 100


MOST_ORDERS = 6     # up to this many waiting orders on one ticker every mix of filled and not filled is tried (64)


def _outcomes(held, others: list[dict] | None, symbol: str) -> list[dict]:
    """The options held on `symbol` once each mix of the orders on their way has filled, the first with none of them (BUG-186). An order fills
    as a whole and another may not, so two orders of one ticket never stand behind each other. A rule that has to hold is tried on every one."""
    net, orders = _held_net(held), {}
    for o in (o for o in others or [] if o["symbol"] == symbol and o.get("source") != "hedge"):
        for lg in o["legs"]:
            one = orders.setdefault((o["id"], lg.get("order")), {})
            one[contract(lg)] = one.get(contract(lg), 0.0) + (lg["left"] if lg["qty"] > 0 else -lg["left"])

    def after(some) -> dict:
        out = dict(net)
        for one in some:
            for k, q in one.items():
                out[k] = out.get(k, 0.0) + q
        return out
    sent = list(orders.values())
    if len(sent) > MOST_ORDERS:       # too many to try: everything sold fills and nothing bought does, which is at least as bad as any mix
        return [net, after([{k: q for k, q in one.items() if q < 0} for one in sent])]
    return [after(some) for n in range(len(sent) + 1) for some in combinations(sent, n)]


def _counts(others: list[dict] | None) -> list[dict]:
    """Those a close or a roll has to reckon with. A new trade or a roll he hasn't confirmed has taken nothing yet, so it can't hold up a close: it is
    checked again when he confirms it."""
    return [o for o in others or [] if o.get("status") != "new" or (o["closing"] and not o["rolling"])]


def bare_calls(settings: dict | None, account: str, symbol: str, combos: list[dict], lots: int, positions: dict | None,
               others: list[dict] | None = None) -> tuple[str, str] | None:
    """(state, why) when a new ticket leaves short calls that neither the account's long calls nor its shares stand behind;
    None when it doesn't. 24 Dec 2026 (Muse review): "Sell one more call" on a held trade is its own ticket, and at 50 lots it was 48
    naked calls nobody named. `stop` in the SMSF, and wherever the calls lean on something he holds that is too small for them; a
    plain uncovered call in MGN is his to send, so it is `warn`; `missing` when the positions can't be read. `others`: confirmed tickets."""
    alone = [net for c in combos if _bare(net := {k: q * lots for k, q in _netted(c["legs"]).items()}, "C") > 0]
    own = sum(_bare(net, "C") for net in alone)          # each combo is an order of its own: one that fills alone has only its own legs behind it
    if own <= 0:
        return None
    chk = clash.position_check(positions, settings, account, symbol, True)
    if chk.status != "live":
        return "missing", f"{own:g} short call{'s' if own > 1 else ''} with nothing behind in this order, and IBKR positions have not been read"
    room, n, before = _covering(positions, account, symbol, others), 0.0, {}
    for now_ in _outcomes(chk.held, others, symbol):
        after = dict(now_)
        for net in alone:
            for k, q in net.items():
                after[k] = after.get(k, 0.0) + q
        extra = max(_bare(after, "C") - room, 0.0) - max(_bare(now_, "C") - room, 0.0)
        if extra > n + 1e-9:
            n, before = extra, now_
    if n <= 0:
        return None
    behind = room > 0 or any(q > 0 and k[2] == "C" for k, q in before.items())
    text = f"{n:g} short call{'s' if n > 1 else ''} with no long call or shares behind: the loss has no limit"
    if smsf.is_smsf(account) or behind:
        return "stop", text + (f". What {account} holds covers {own - n:g}" if behind else "")
    return "warn", text


def close_problem(con, settings: dict | None, book: dict | None, account: str, symbol: str, combos: list[dict], lots: int, positions: dict | None,
                  others: list[dict] | None = None, skip: int | None = None, now: datetime | None = None, index: bool = False) -> str | None:
    """Why a close can't go in the SMSF: it sells the long leg that stands behind a short one he keeps, or None (BUG-161). A short call then
    needs shares, a short put its cash. Each order is also looked at alone, as one can fill without the other. `others`: tickets on the way, closing
    ones and new ones (BUG-187): a call one of them sells may lean on the same shares."""
    if not smsf.is_smsf(account):
        return None
    chk = clash.position_check(positions, settings, account, symbol, True)
    if chk.status != "live":        # nothing to compare with yet: `confirm` needs a live read
        return None
    room, sent = _covering(positions, account, symbol, others), None
    puts = lambda net: [{"right": "P", "expiry": e, "strike": k, "qty": q} for (_, e, r, k), q in net.items() if r == "P" and q]  # noqa: E731
    mine = [_netted([lg for c in some for lg in c["legs"]]) for n in range(1, len(combos) + 1) for some in combinations(combos, n)]
    for before in _outcomes(chk.held, _counts(others), symbol):
        for some in mine:
            after = dict(before)
            for k, q in some.items():
                after[k] = after.get(k, 0.0) + q * lots
            n = max(_bare(after, "C") - room, 0.0) - max(_bare(before, "C") - room, 0.0)
            if n > 1e-9:
                return f"this would leave {n:g} short call{'s' if n > 1 else ''} with no long call or shares behind: buy the short leg back in the same order, or before this one"
            n = _bare(after, "P") - _bare(before, "P")
            if n > 1e-9:
                sent = _on_way(con, settings, account, (book or {}).get("as_of"), skip, False, now) if sent is None else sent
                if why := cash.problem(account, cash.behind(book, account, puts(after), 1, sent, now, puts(before), index)):
                    return f"this would leave {n:g} short put{'s' if n > 1 else ''} with no long put behind: buy the short leg back in the same order, or before this one. {why}"
    return None


def roll_check(settings: dict | None, account: str, symbol: str, combos: list[dict], lots: int, positions: dict | None,
               others: list[dict] | None = None) -> dict:
    """A roll: one order that closes legs he holds and opens the ones that replace them. The closing legs meet the rules of a
    close, the new ones those of a new trade, and what is left may not have more uncovered shorts than there were before."""
    off, new = _parts(combos)
    if len(combos) != 1 or not off or not new:
        raise TicketError(f"not a roll: it needs legs {account} holds at IBKR and legs that replace them, in one order. Refresh positions, or roll it in TWS")
    chk = clash.position_check(positions, settings, account, symbol, True)
    told = closing_check(chk, account, symbol, [{"legs": off}], lots, others, positions)
    before = _held_net(chk.held)
    left = dict(before)
    for k, q in _netted(off).items():
        left[k] += q * lots
    after = dict(left)
    for k, q in _netted(new).items():
        after[k] = after.get(k, 0.0) + q * lots
    change = {k: q - before.get(k, 0.0) for k, q in after.items()}
    mixes = _outcomes(chk.held, _counts(others), symbol)        # a long leg another ticket sells stands behind nothing new
    for right, word in (("C", "call"), ("P", "put")):
        sold = -sum(lg["qty"] for lg in new if lg["right"] == right and lg["qty"] < 0)
        back = sum(lg["qty"] for lg in off if lg["right"] == right and lg["qty"] > 0)
        if sold > back:
            raise TicketError(f"not a roll: it sells {sold * lots} {word}{'s' if sold * lots > 1 else ''} and buys back {back * lots}")
        if any(_bare({**now_, **{k: now_.get(k, 0.0) + q for k, q in change.items()}}, right) > _bare(now_, right) + 1e-9 for now_ in mixes):
            raise TicketError(f"this roll would leave a short {word} with no long {word} behind it: not staged")
    if smsf.is_smsf(account) and smsf.is_cash_index(symbol, settings) and _lean(after) > _lean(before) + 1e-9:
        raise TicketError(smsf.CASH_INDEX_NOTE)
    held = [replace(h, qty=left[k]) for h in chk.held if left.get(k := (h.trading_class, *h.key))]
    found = clash.find_conflicts(new, replace(chk, held=held), bool(clash.cfg(settings).get("skip_same_side", False)))
    if blocking := [c for c in found if c.blocking]:
        raise TicketError("leg clash, not staged: " + "; ".join(c.text for c in blocking[:3]))
    avoided = [c for c in clash.find_conflicts(off, replace(chk, held=[])) if c.kind == "avoid"]
    return {"status": chk.status, "scope": chk.scope, "summary": chk.summary, "flags": [*told, *(c.text for c in [*found, *avoided])], "rolling": True,
            "bare_calls": max(_bare(after, "C") - _covering(positions, account, symbol, others), 0.0)}


def roll_cash(combos: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the legs a roll opens, the held legs it lets go) for the cash behind a bare short put: only the difference is new."""
    off, new = _parts(combos)
    return new, [{**lg, "qty": -lg["qty"]} for lg in off]


def others(con, settings: dict | None, account: str, since=None, skip: int | None = None, new: bool = True, now: datetime | None = None) -> list[dict]:
    """The other tickets that can still trade in this account (ticket_claims), once those out of time are let go."""
    expire(con, settings, now)
    return ticket_claims.on_the_way(con, account, since, skip, new, now)


_on_way = others        # the same, where a parameter is called `others`


def roll_adds(legs: list[dict], freed: list[dict], cost: float) -> float:
    """US$ a roll adds to the most the trade can lose: what the new legs risk beyond the ones they replace, with what it costs.
    `legs` and `freed` hold signed contracts (all lots), `cost` is US$ paid (a credit is negative). inf when nothing caps it."""
    def pos(xs: list[dict], sign: int = 1) -> dict:
        out: dict = {}
        for x in xs:
            k = (str(x["expiry"]).replace("-", "")[:8], float(x["strike"]), str(x["right"])[:1])
            out[k] = out.get(k, 0.0) + sign * float(x["qty"])
        return out
    new, old = pos(legs), pos(freed)
    both = {k: new.get(k, 0.0) - old.get(k, 0.0) for k in {*new, *old}}
    # the difference at every price can't be beaten; two whole trades side by side can be closer to the truth, so the smaller counts
    diff = math.inf if limits.uncapped(both) else -limits.worst(both, -cost)
    whole = math.inf if limits.uncapped(new) or limits.uncapped(old) else limits.worst(old, 0.0) - limits.worst(new, -cost)
    return max(min(diff, whole), 0.0)


def cash_check(con, settings: dict | None, book: dict | None, account: str, legs: list[dict], lots: int, skip: int | None = None,
               now: datetime | None = None, freed: list[dict] | None = None, index: bool = False) -> dict | None:
    """The cash behind the bare short puts of a new ticket (stocks/cash.behind), less what confirmed tickets already
    count on. A ticket still waiting for its confirm has not taken anything: it is checked again when he confirms it.
    `freed`: the held legs a roll lets go."""
    if not cash.need(legs, lots)[0]:
        return None
    return cash.behind(book, account, legs, lots, others(con, settings, account, (book or {}).get("as_of"), skip, False, now), now, freed, index)


def positions_problem(settings: dict | None, positions: dict | None, account: str, now: datetime | None = None) -> str | None:
    """Why the last IBKR positions read can't be trusted for the clash check now, or None. `index.check_live: false` turns
    the check off on the screens; it never lets a ticket be confirmed without it. `ibkr_errors` is not read here: those are
    about today's fills, not what is held."""
    if not positions or positions.get("legs") is None:
        return "IBKR positions haven't been read yet"
    if positions.get("source"):
        return "only the Risk book was checked, not live IBKR positions"
    accts = {str(a).upper() for a in positions.get("accounts") or []}
    if not accts:
        return "the last IBKR positions read doesn't say which accounts it covers"
    if account not in accts:
        return f"IBKR's last read has no {account} account"
    at = positions.get("captured_at")
    if not at:
        return "the last IBKR positions read has no time on it"
    try:
        t, got = clock.now_et(now), datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        age = (t - got).total_seconds() / 60
    except (TypeError, ValueError):      # unreadable, or no time zone
        return "the time on the last IBKR positions read can't be understood"
    if age < -1:
        return "the last IBKR positions read is dated in the future: check this PC's clock"
    limit = float(((settings or {}).get("positions") or {}).get("max_snapshot_age_min") or 10)
    if calendar.is_rth(t, index_options=True):
        return f"the last IBKR positions read is {age:.0f} min old" if age > limit else None
    last = calendar.session_close(calendar.last_completed_session(t))
    return "the last IBKR positions read is from before the last close" if last and got < last else None


def price_problem(settings: dict | None, prices: dict | None, now: datetime | None = None) -> str | None:
    """Why a NEW trade can't go at these prices, or None. `prices` is what the hub's own saved chains say about the legs
    (ticket_prices.look_up), never what the request claims. A close is never held up by this: it is warned about instead."""
    if prices is None:          # not looked up; the routes always do
        return None
    if prices["source"] not in LIVE_SOURCES:
        return f"{prices['text']}: not staged"
    t = clock.now_et(now)
    old = clock.chain_age(prices.get("ts"), t)
    if old["stale"]:
        return f"these prices are old ({old['why']}): fetch the chain again, then send it"
    age = (t - datetime.fromisoformat(prices["ts"])).total_seconds() / 60
    limit = min(ttl_min(settings)[0], prices.get("max_min") or math.inf)
    if calendar.is_rth(t, index_options=True) and age > limit:
        return f"these prices are {age:.0f} minutes old: fetch the chain again, then send it"
    return None


def clash_check(settings: dict | None, account: str, symbol: str, combos: list[dict], positions: dict | None,
                closing: bool = False, lots: int = 1, must: bool = False, others: list[dict] | None = None) -> dict:
    """A13 on the server: the ticket's legs against the account's IBKR positions and the avoid list.
    Raises TicketError on a blocking clash (opposite side, avoid list, or same side with `index.skip_same_side`).
    `must` (confirm) reads the positions even with `index.check_live: false`. A close of something on the avoid list is
    flagged, not refused: the list is there to keep new trades off a contract, and a close can only shrink what you hold."""
    chk = clash.position_check(positions, settings, account, symbol, must)
    if closing:
        told = closing_check(chk, account, symbol, combos, lots, others, positions) if chk.status == "live" else []
        avoided = clash.find_conflicts([lg for c in combos for lg in c["legs"]], replace(chk, held=[]))
        return {"status": chk.status, "scope": chk.scope, "summary": chk.summary, "flags": [*told, *(c.text for c in avoided if c.kind == "avoid")], "waiting": told, "closing": True}
    found = clash.find_conflicts([lg for c in combos for lg in c["legs"]], chk,
                                 bool(clash.cfg(settings).get("skip_same_side", False)))
    blocking = [c for c in found if c.blocking]
    if blocking:
        raise TicketError("leg clash, not staged: " + "; ".join(c.text for c in blocking[:3]))
    return {"status": chk.status, "scope": chk.scope, "summary": chk.summary, "flags": [c.text for c in found]}


def share_room(con, settings: dict | None, account: str, symbol: str, positions: dict | None, skip: int | None = None, now: datetime | None = None) -> dict | None:
    """What stands in the way of selling shares the account holds (BUG-165): {has, sold: already being sold by the tickets `by`, calls: short calls that lean
    on the rest}. None without a read of the positions."""
    chk = clash.position_check(positions, settings, account, symbol, True)
    if chk.status != "live":
        return None
    sent = others(con, settings, account, (positions or {}).get("captured_at"), skip, False, now)
    sold, by = _selling(sent, symbol)
    return {"has": _shares(positions, account, symbol), "sold": sold, "by": by, "calls": max(_bare(net, "C") for net in _outcomes(chk.held, sent, symbol))}


def hedge_check(con, settings: dict | None, book: dict | None, account: str, symbol: str, combos: list[dict], qty: int, positions: dict | None,
                skip: int | None = None, now: datetime | None = None) -> str | None:
    """Why a futures or share hedge can't go in the SMSF, or None. It is a cash account at IBKR: nothing sold that it doesn't hold, no
    futures from here, and what it buys has to be paid from cash that is there. Elsewhere margin decides, and the page warns."""
    if not smsf.is_smsf(account):
        return None
    if hedge_ticket.PLAIN[symbol].sec == "FUT":
        return "the SMSF is a cash account: the hub stages no futures there. Use a bought put or SH"
    lg, limit = combos[0]["legs"][0], combos[0].get("limit")
    if lg["qty"] < 0:
        r = share_room(con, settings, account, symbol, positions, skip, now)
        if r is None:
            return "the SMSF may not sell shares short, and what it holds has not been read: refresh positions first"
        if qty <= max(r["has"] - r["sold"] - 100 * r["calls"], 0.0):
            return None
        taken = [f"{r['sold']:g} are already being sold by {ticket_claims.names(r['by'])}"] if r["sold"] else []
        taken += [f"{100 * r['calls']:g} stand behind its {r['calls']:g} short call{'s' if r['calls'] > 1 else ''}"] if r["calls"] else []
        return f"the SMSF may not sell shares short: it holds {r['has']:g} {symbol}" + (f", of which {' and '.join(taken)}" if taken else "")
    if limit is None:
        return None
    sent = others(con, settings, account, (book or {}).get("as_of"), skip, False, now)
    return cash.short_of(book, account, qty * float(limit), sent, now)


def smsf_check(settings: dict | None, account: str, symbol: str, combos: list[dict], check: dict, now: datetime | None) -> None:
    """The SMSF's structure rules, for what it opens. A close already matched to live holdings only takes risk off, and its
    flipped legs can look like a spread the SMSF may not open, so it is let through."""
    if check.get("closing") and check["status"] == "live":
        return
    try:
        smsf.guard(account, symbol, [lg for c in combos for lg in c["legs"]], settings, today=clock.us_date(now))
    except ValueError as e:
        raise TicketError(str(e)) from e


def create(con, settings: dict, body: dict, now: datetime | None = None, positions: dict | None = None,
           warning: dict | None = None, prices: dict | None = None, priced: str | None = None, book: dict | None = None,
           spot: float | None = None) -> dict:
    """A new ticket from Index or Stocks. Checks the SMSF rules for the account (core/smsf.guard) and the A13 leg clash against
    that account's IBKR positions (`positions` = the C1 cycle) up front. A clash is refused (422), whatever the UI showed.
    `warning` (snapshot.entry_warning) is kept on the ticket and shown there; it never refuses one. `prices`
    (ticket_prices.look_up) does refuse a new trade whose legs the hub has no fresh quote for. `priced`: when the limits
    were first set, for a ticket sent again. `book` (risk.inputs.current): the funds behind a bare short put. `rolling`: one order that closes held legs and opens the ones that
    replace them (roll_check); it is no new trade, so it carries no verdict. `standing`, with `closing`: a target order that stands in TWS until it fills or is
    cancelled; `spot` is what `standing_problem` needs."""
    if body.get("source") not in SOURCES:
        raise TicketError("only Index, Stocks or a hedge can go to Stage")
    source = body["source"]
    symbol = str(body.get("symbol") or "").strip().upper()
    check_symbol(source, symbol)
    if str(body.get("price_source") or "").upper() in ("MODELLED", "MODEL"):
        raise TicketError("MODELLED prices: not staged. Connect TWS and load the live chain first "
                          "(synthetic strikes may not exist on the live chain).")
    qty = body.get("quantity")
    most = hedge_ticket.PLAIN[symbol].most if source == "hedge" else MAX_LOTS
    if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= most:
        raise TicketError(f"{'the size' if source == 'hedge' else 'lots'} must be a whole number from 1 to {most}")
    account = account_alias(settings, body.get("account"))
    closing, rolling = body.get("closing") is True, body.get("rolling") is True
    standing = body.get("standing") is True
    if source == "hedge" and closing:
        raise TicketError("a hedge without options is sent as a buy or a sell, never as a close")
    if rolling and source == "hedge":
        raise TicketError("a hedge without options is not rolled as one order")
    if rolling and closing:
        raise TicketError("a ticket either rolls a trade or closes it")
    if standing and not closing:
        raise TicketError("only an order that closes a trade can stand until cancelled")
    combos = [_combo(c, symbol, classes_for(source, symbol), source) for c in body.get("combos") or []]
    if not combos:
        raise TicketError("a ticket needs at least one combo")
    if source == "hedge" and len(combos) != 1:
        raise TicketError("a hedge without options is one order")
    if standing and (why := standing_problem(combos, spot)):
        raise TicketError(f"no standing order: {why}")
    if not closing and (why := price_problem(settings, prices, now)):
        raise TicketError(why)
    if rolling:
        combos = mark_roll(settings, account, symbol, combos, positions)
    name = str(body.get("name") or f"{source.title()} candidate")[:120]
    twin = None if priced else _twin(con, source, account, symbol, name, qty, combos, closing, now, standing)
    already = others(con, settings, account, (positions or {}).get("captured_at"), twin and twin["id"], now=now) if closing or rolling else None
    check = roll_check(settings, account, symbol, combos, qty, positions, already) if rolling else clash_check(
        settings, account, symbol, combos, positions, closing, qty, others=already)
    opened, freed = roll_cash(combos) if rolling else (cash.legs_of(combos), None)
    smsf_check(settings, account, symbol, [{"legs": opened}] if rolling else combos, check, now)
    if bare_rules(source, account) and not closing and (why := cash.problem(account, cash_check(con, settings, book, account, opened, qty, now=now, freed=freed, index=source == "index"))):
        raise TicketError(why)
    if closing and (why := close_problem(con, settings, book, account, symbol, combos, qty, positions, already, now=now, index=source == "index")):
        raise TicketError(why)
    if bare_rules(source, account) and not (closing or rolling):
        _covered(con, settings, account, symbol, combos, qty, positions, None, now)
    if source == "hedge" and (why := hedge_check(con, settings, book, account, symbol, combos, qty, positions, None, now)):
        raise TicketError(f"not staged: {why}")
    if warning and not (closing or rolling):
        check["warning"] = warning
    # `max_min` is the limit for sending. Once made, a ticket lives by its own `ticket_ttl_min`: a confirm in the last
    # minutes before the close must not fail because the quotes turned 31 minutes old while it waited.
    kept = {k: v for k, v in (prices or {}).items() if k != "max_min"}
    if twin is not None:
        return {**twin, "clash_check": check, "duplicate": True}
    cur = con.execute(
        "INSERT INTO stage_tickets (created, source, strategy, account, symbol, name, quantity, combos, note, closing, checks, priced, prices, tif) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (clock.now_et(now).isoformat(timespec="seconds"), body["source"], body.get("strategy"), account, symbol,
         name, qty, json.dumps(combos), body.get("note"), int(closing), json.dumps(check), priced, json.dumps(kept) if kept else None, "GTC" if standing else "DAY"))
    con.commit()
    return {**get(con, cur.lastrowid), "clash_check": check}


def bare_rules(source: str, account: str) -> bool:
    """Whether bare short options are checked: on every stock ticket, and on an index one in the SMSF, which has only its cash (BUG-160)."""
    return source == "stocks" or smsf.is_smsf(account)


def _covered(con, settings, account, symbol, combos, lots, positions, skip, now) -> None:
    bare = bare_calls(settings, account, symbol, combos, lots, positions, others(con, settings, account, (positions or {}).get("captured_at"), skip, False, now))
    if bare and bare[0] == "stop":
        raise TicketError(f"not staged: {bare[1]}")


def _twin(con, source, account, symbol, name, qty, combos, closing, now, standing=False) -> dict | None:
    """The same ticket, still unconfirmed, sent moments ago (a double click or a retried request)."""
    r = con.execute("SELECT * FROM stage_tickets WHERE status='new' AND source=? AND account=? AND symbol=? AND name=? "
                    "AND quantity=? AND combos=? AND closing=? AND tif=? ORDER BY id DESC LIMIT 1",
                    (source, account, symbol, name, qty, json.dumps(combos), int(closing), "GTC" if standing else "DAY")).fetchone()
    if r is None or (clock.now_et(now) - datetime.fromisoformat(r["created"])).total_seconds() > SAME_TICKET_S:
        return None
    return _row(r)


def expire(con, settings: dict | None, now: datetime | None = None) -> int:
    """Tickets left too long become `expired`: the limit came from old prices, so it can't be confirmed or staged."""
    new, confirmed, _ = ttl_min(settings)
    t, n = clock.now_et(now), 0
    for status, col, mins, why in (("new", "COALESCE(priced, created)", new, "not confirmed"),
                                   ("confirmed", "confirmed", confirmed, "not picked up by the staging process")):
        for r in con.execute(f"SELECT id, {col} AS at FROM stage_tickets WHERE status=?", (status,)).fetchall():
            if t - datetime.fromisoformat(r["at"]) > timedelta(minutes=mins):
                msg = {"status": "expired", "messages": [f"{why} within {mins:g} minutes, so its limit is out of date: send it again"]}
                n += con.execute("UPDATE stage_tickets SET status='expired', result=? WHERE id=? AND status=?",
                                 (json.dumps(msg), r["id"], status)).rowcount
    con.commit()
    return n


def _row(r) -> dict:
    d = dict(r)
    d["combos"] = json.loads(d["combos"])
    d["result"] = json.loads(d["result"]) if d.get("result") else None
    d["checks"] = json.loads(d["checks"]) if d.get("checks") else None
    d["prices"] = json.loads(d["prices"]) if d.get("prices") else None
    d.pop("account_id", None)     # an account ID never leaves this module by the normal way out (frozen_account)
    d["closing"], d["standing"] = bool(d.get("closing")), d.pop("tif", "DAY") == "GTC"
    d["hedge"] = hedge_ticket.is_hedge(d)      # what the Stage tab goes by, so it and the checks agree
    d["rolling"] = not d["closing"] and any(lg.get("off") for c in d["combos"] for lg in c["legs"])   # marked by `mark_roll`
    return d


def get(con, tid: int) -> dict:
    r = con.execute("SELECT * FROM stage_tickets WHERE id=?", (tid,)).fetchone()
    if r is None:
        raise KeyError(tid)
    return _row(r)


def frozen_account(con, tid: int) -> str | None:
    """The IBKR account ID this ticket was confirmed for. For the staging process only."""
    r = con.execute("SELECT account_id FROM stage_tickets WHERE id=?", (tid,)).fetchone()
    return r["account_id"] if r else None


def listing(con, limit: int = 50) -> list[dict]:
    """The newest tickets, and every older one whose target order may still stand in TWS."""
    out = [_row(r) for r in con.execute("SELECT * FROM stage_tickets ORDER BY id DESC LIMIT ?", (limit,))]
    older = con.execute("SELECT * FROM stage_tickets WHERE tif='GTC' AND status='staged' AND id < ? ORDER BY id DESC", (out[-1]["id"] if out else 0,)).fetchall()
    return out + [t for t in map(_row, older) if not all(o in ("filled", *ticket_claims.GONE) for o in (t["result"] or {}).get("orders") or [None])]


def confirm(con, settings: dict, tid: int, typed: str, ticked: bool, now: datetime | None = None,
            positions: dict | None = None, warning: dict | None = None, book: dict | None = None, spot: float | None = None) -> dict:
    """new → confirmed, only with staging on, the box ticked and the symbol typed exactly. The leg clash (or, for a
    close, that you still hold it and no other ticket is closing it) and the cash behind a bare short put are checked again
    here, and only a live IBKR positions read counts."""
    expire(con, settings, now)
    t = get(con, tid)
    if not enabled(settings):
        raise TicketError("staging is switched off (staging.enabled: false)")
    if t["status"] == "expired":
        raise TicketError(t["result"]["messages"][0])
    if t["status"] != "new":
        raise TicketError(f"ticket is {t['status']}, not new")
    if not ticked:
        raise TicketError("tick the box to confirm")
    if (typed or "").strip().upper() != t["symbol"]:
        raise TicketError(f"type {t['symbol']} to confirm")
    account_alias(settings, t["account"])
    acct = account_id(settings, t["account"])
    if not acct:
        raise TicketError(f"no IBKR account ID for {t['account']} in settings.local.yaml (accounts)")
    if not t["closing"] and (why := price_problem(settings, t["prices"], now)):
        raise TicketError(why)
    if t["standing"] and (why := standing_problem(t["combos"], spot)):
        raise TicketError(f"no standing order: {why}")
    why = positions_problem(settings, positions, t["account"], now)
    if why:
        raise TicketError(f"leg clash not checked: {why}. Refresh positions, then confirm")
    rolling = t["rolling"]
    if rolling and mark_roll(settings, t["account"], t["symbol"], t["combos"], positions) != t["combos"]:
        raise TicketError("what you hold has changed since this roll was made: make it again")
    already = others(con, settings, t["account"], positions.get("captured_at"), tid, False, now) if t["closing"] or rolling else None
    check = roll_check(settings, t["account"], t["symbol"], t["combos"], t["quantity"], positions, already) if rolling else clash_check(
        settings, t["account"], t["symbol"], t["combos"], positions, t["closing"], t["quantity"], must=True, others=already)
    opened, freed = roll_cash(t["combos"]) if rolling else (cash.legs_of(t["combos"]), None)
    smsf_check(settings, t["account"], t["symbol"], [{"legs": opened}] if rolling else t["combos"], check, now)   # the rules may have changed since it was made
    if bare_rules(t["source"], t["account"]) and not t["closing"] and (why := cash.problem(t["account"], cash_check(
            con, settings, book, t["account"], opened, t["quantity"], tid, now, freed, t["source"] == "index"))):
        raise TicketError(why)
    if t["closing"] and (why := close_problem(con, settings, book, t["account"], t["symbol"], t["combos"], t["quantity"], positions, already, tid, now, t["source"] == "index")):
        raise TicketError(why)
    if bare_rules(t["source"], t["account"]) and not (t["closing"] or rolling):
        _covered(con, settings, t["account"], t["symbol"], t["combos"], t["quantity"], positions, tid, now)
    if t["source"] == "hedge" and (why := hedge_check(con, settings, book, t["account"], t["symbol"], t["combos"], t["quantity"], positions, tid, now)):
        raise TicketError(why)
    if warning and not (t["closing"] or rolling):
        check["warning"] = warning   # the verdict as it stood when this was confirmed
    con.execute("UPDATE stage_tickets SET status='confirmed', confirmed=?, checks=?, account_id=? WHERE id=? AND status='new'",
                (clock.now_et(now).isoformat(timespec="seconds"), json.dumps(check), acct, tid))
    con.commit()
    return get(con, tid)


def require_process(con, settings: dict, now: datetime | None = None) -> None:
    """Confirming needs the staging process up and connected: otherwise the ticket would sit and go stale."""
    p = status(con, settings, now)["process"]
    if not p["alive"]:
        raise TicketError("the staging process isn't running: click the Trading Hub button on your desktop, wait a minute, then confirm")
    if not p["connected"]:
        raise TicketError(f"the staging process isn't connected to TWS: {p['detail'] or 'check TWS'}")


def retry(con, settings: dict, tid: int, now: datetime | None = None, positions: dict | None = None,
          warning: dict | None = None, book: dict | None = None, spot: float | None = None) -> dict:
    """A new ticket holding only the combos of a failed one that never reached TWS. It needs its own confirm, and it keeps
    the time its limits were set: sending it again doesn't make old prices new."""
    t = get(con, tid)
    res = t["result"] or {}
    if t["status"] != "failed" or res.get("staged") is None:
        raise TicketError("only a failed ticket whose placed combos are known can be sent again: check TWS")
    if res.get("retried_as"):
        raise TicketError(f"already sent again as ticket #{res['retried_as']}")
    left = t["combos"][int(res["staged"]):]
    if not left:
        raise TicketError("every combo of this ticket reached TWS")
    priced = t["priced"] or t["created"]
    age, limit = (clock.now_et(now) - datetime.fromisoformat(priced)).total_seconds() / 60, ttl_min(settings)[0]
    if age > limit:
        raise TicketError(f"its limits were set at {priced[11:16]} ET on {priced[:10]}, more than {limit:g} minutes ago: "
                          "make the ticket again at today's prices")
    out = create(con, settings, {**{k: t[k] for k in ("source", "symbol", "account", "strategy", "name", "quantity", "closing", "rolling", "standing")},
                                 "combos": left, "note": f"the rest of ticket #{tid}"}, now, positions, warning, t["prices"], priced, book, spot)
    con.execute("UPDATE stage_tickets SET result=? WHERE id=?", (json.dumps({**res, "retried_as": out["id"]}), tid))
    con.commit()
    return out


def cancel(con, tid: int) -> dict:
    t = get(con, tid)
    if t["status"] not in ("new", "confirmed"):
        raise TicketError(f"ticket is {t['status']}: cancel staged orders in TWS")
    cur = con.execute("UPDATE stage_tickets SET status='cancelled' WHERE id=? AND status IN ('new','confirmed')", (tid,))
    con.commit()
    if cur.rowcount == 0:  # the staging process claimed it between the read and the update
        raise TicketError("ticket is being staged now: cancel it in TWS if needed")
    return get(con, tid)


def not_in_tws(con, tid: int, now: datetime | None = None) -> dict:
    """He looked, and the order isn't in TWS (he deleted it there: TWS never tells the hub about an order it holds with
    transmit off). It stops counting, so the trade can be closed or sent again. Only for orders TWS hasn't reported."""
    t = get(con, tid)
    res = t["result"] or {}
    os = res.get("orders") or []
    if t["status"] not in ("staged", "failed") or not any(o in UNSEEN for o in os):
        raise TicketError("TWS has reported this order, or it was never sent: nothing to clear")
    res["orders"] = ["dropped" if o in UNSEEN else o for o in os]
    res.setdefault("messages", []).append(f"{clock.now_et(now):%H:%M} ET: you said it isn't in TWS. The hub no longer counts it")
    con.execute("UPDATE stage_tickets SET result=? WHERE id=?", (json.dumps(res), tid))
    con.commit()
    return get(con, tid)


def status(con, settings: dict, now: datetime | None = None) -> dict:
    """Staging on/off, paper/live from the port, and whether the staging process is alive."""
    tws = (settings or {}).get("tws") or {}
    hb = con.execute("SELECT * FROM stage_heartbeat WHERE id=1").fetchone()
    alive = False
    if hb is not None:
        age = (clock.now_et(now) - datetime.fromisoformat(hb["ts"])).total_seconds()
        alive = age <= 3 * HEARTBEAT_S
    # the port the staging process is really on wins over the one in settings (they differ until it restarts)
    port = hb["port"] if alive and hb["port"] else tws.get("port")
    if tws.get("places"):     # TWS on two computers: the one staging is on, else the one the hub is on (it follows within seconds)
        hub = where(con, settings, now)
        at = next((p for p in places(settings) if alive and p.name == hb["place"]), None) or hub
        port, mode, off = (at.port if at else None), (at.mode if at else "unknown"), bool(alive and hb["place"] and hub and hub.name != hb["place"])
    else:
        at, mode, off = None, port_mode(port), bool(alive and hb["port"] and tws.get("port") and int(hb["port"]) != int(tws["port"]))
    return {"enabled": enabled(settings), "port": port, "mode": mode, "place": at.name if at else None, "port_mismatch": off,
            "client_id": tws.get("staging_client_id", 77), "settings_problem": ttl_min(settings)[2] or None,
            "waits_for_github": role.holding() and not role.may_send(), "process": {
                "alive": alive, "connected": bool(hb["connected"]) if hb is not None and alive else False,
                "last_seen": hb["ts"] if hb is not None else None, "detail": hb["detail"] if hb is not None else None}}
