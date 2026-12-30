"""The staging process: one persistent connection on client 77 that stages confirmed Stage tickets.

Loop: heartbeat → pick up `confirmed` tickets → qualify each leg (CBOE for SPX/RUT, SMART for stocks) → place each combo untransmitted →
write `staged` (with TWS order ids) or `failed` (with the reason) → note what became of each staged order. Off unless `staging.enabled` is true.
from: FLY staging_session.py (persistent session) and orders.py.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Callable

from trading_hub import config, ticket_claims, tickets
from trading_hub.core import clock, db
from trading_hub.core.tws import Place, let_go, places, port_mode, where
from trading_hub.twin import role

from . import orders

log = logging.getLogger("trading_hub.staging")
POLL_S = 2.0
RETRY_S = 10.0
ACK_S = 6.0        # how long to wait for TWS to report an order back
SETTLE_S = 1.0     # an accepted order can still be refused a moment later
GONE_S = 60.0      # between the two answers from TWS that must both leave out a standing order before it counts as gone
PING_S = 4.0       # how long TWS may take to answer after an order it said nothing about
SENT = "STAGED (not transmitted)"
UNSEEN = "SENT to TWS (not transmitted). Press Transmit there; if it isn't listed, don't send it again before you have checked."
AM_CLASSES = ("SPX", "RUT")   # AM monthlies: TWS lists them on the Thursday before the settlement date


def _ib_factory() -> Any:
    from ib_async import IB
    return IB()


async def qualify(ib, symbol: str, legs: list[dict]) -> tuple[dict, list[str]]:
    """{(class, expiry, strike, right): conId} for every leg, and the legs TWS could not find.

    The ticket's expiry is the settlement date; an AM monthly is listed by TWS on the Thursday before, so a
    SPX/RUT-class leg that doesn't qualify on its date is tried once on the day before. SPXW, RUTW and stock options
    are listed on their expiry date and are never tried a day early (that is a different, real Thursday expiry).
    conIds saved on a ticket are ignored: every leg is looked up from the fields you confirmed."""
    from ib_async import Option
    if legs and legs[0].get("sec"):
        return await _plain(ib, symbol, legs)
    route, sym = orders.route_for(symbol), orders.ib_symbol(symbol)
    out, missing = {}, []
    for lg in legs:
        key = (lg["tradingClass"], lg["expiry"], float(lg["strike"]), lg["right"])
        if key in out:
            continue
        found = None
        day_before = (datetime.strptime(lg["expiry"], "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
        for exp in ((lg["expiry"], day_before) if lg["tradingClass"] in AM_CLASSES and route == "CBOE" else (lg["expiry"],)):
            c = Option(sym, exp, float(lg["strike"]), lg["right"], route, tradingClass=orders.ib_symbol(lg["tradingClass"]),
                       **({"multiplier": "100", "currency": "USD"} if route == "SMART" else {}))
            q = await ib.qualifyContractsAsync(c)
            if (q and getattr(q[0], "conId", 0) and float(q[0].strike) == key[2] and str(q[0].right)[:1] == key[3]):
                found = q[0].conId
                break
        if found:
            out[key] = found
        else:
            missing.append(f"{lg['tradingClass']} {lg['expiry']} {lg['strike']:g}{lg['right']}")
    return out, missing


async def _plain(ib, symbol: str, legs: list[dict]) -> tuple[dict, list[str]]:
    """The future or share of a hedge. TWS has to answer with that very product, in the month you confirmed."""
    from ib_async import Future, Stock
    out, missing = {}, []
    for lg in legs:
        route = orders.route_for(symbol, lg["sec"])
        c = Future(symbol, lg["expiry"], route, currency="USD") if lg["sec"] == "FUT" else Stock(symbol, route, "USD")
        q = await ib.qualifyContractsAsync(c)
        got = q[0] if q else None
        if (got is not None and getattr(got, "conId", 0) and got.symbol == symbol and got.secType == lg["sec"]
                and str(got.lastTradeDateOrContractMonth or "").startswith(lg["expiry"])):
            out[(lg["tradingClass"], lg["expiry"], float(lg["strike"]), lg["right"])] = got.conId
        else:
            missing.append(f"{symbol} {lg['sec']} {lg['expiry']}".strip())
    return out, missing


def wrong_login(acct: str, port: int | None, mode: str | None = None) -> str | None:
    """IBKR's paper accounts start with D (DU, DF), live ones never do. The Stage tab says LIVE or PAPER from the port, so
    an account of the other kind means that label is wrong: stop. None when they agree or the port isn't a standard one."""
    mode, paper = mode or port_mode(port), acct.upper().startswith("D")
    if mode == "unknown" or paper == (mode == "paper"):
        return None
    return f"port {port} is TWS's {mode} port, but this account is a {'paper' if paper else 'live'} one: check TWS and settings.local.yaml"


async def stage_ticket(ib, t: dict, settings: dict | None = None, port: int | None = None, mode: str | None = None) -> dict:
    """Stage one ticket's combos in the account it was confirmed for (`t["account_id"]`, saved at confirm). When settings
    now give that alias another account, nothing is sent: only you can say which one was meant.
    Returns {"status": staged | failed, "messages": [...]}."""
    acct, now_acct = t.get("account_id"), tickets.account_id(settings, t["account"])
    if not now_acct:
        return {"status": "failed", "staged": 0, "messages": [f"no IBKR account ID for {t['account']} in settings.local.yaml (accounts)"]}
    if acct != now_acct:
        return {"status": "failed", "staged": 0, "messages": [
            f"{t['account']}'s IBKR account in settings.local.yaml is not the one this ticket was confirmed for, so nothing was sent: "
            "check settings, restart the hub, then send it again"]}
    mine = [a for a in getattr(ib, "managedAccounts", list)() if a]
    if not mine:
        return {"status": "failed", "staged": 0, "messages": [
            "TWS hasn't said which accounts this login has, so nothing was sent: check TWS, then send it again"]}
    if acct not in mine:
        return {"status": "failed", "staged": 0, "messages": [
            f"the TWS you are logged in to doesn't have {t['account']}'s account: check the login (paper or live) and accounts in settings.local.yaml"]}
    if why := wrong_login(acct, port if port is not None else ((settings or {}).get("tws") or {}).get("port"), mode):
        return {"status": "failed", "staged": 0, "messages": [f"nothing was sent: {why}"]}
    legs = [lg for c in t["combos"] for lg in c["legs"]]
    con_ids, missing = await qualify(ib, t["symbol"], legs)
    if missing:
        return {"status": "failed", "staged": 0, "messages": ["TWS could not find: " + "; ".join(missing)]}
    specs = [orders.spec_for(c, t["symbol"], int(t["quantity"]), con_ids, acct, ref=f"hub-{t['id']}-{k + 1}",
                             tif="GTC" if t.get("standing") else "DAY")
             for k, c in enumerate(t["combos"])]
    msgs: list[str] = []
    ids: list[int] = []
    # one entry per combo that went out: what became of it, and which contracts it was (`follow` checks them). The result is
    # shown on the Stage tab, so the account ID stays out of it
    out: dict = {"messages": msgs, "order_ids": ids, "orders": [], "con_ids": []}
    quiet: list[int] = []      # the messages about orders TWS said nothing about
    for k, s in enumerate(specs):
        sent, went = [lg.conId for lg in s.legs], False
        nothing = [0.0] * len(s.legs)
        try:
            if (there := orders.already_open(ib, s)) is not None:
                went = True      # it is in TWS, whatever breaks below
                msgs.append(f"{s.name}: already in TWS as {s.ref}, not placed again")
                out["orders"].append(orders.progress(there, nothing, int(t["quantity"]), t["combos"][k]))
                out["con_ids"].append(sent)
                continue
            if not ib.isConnected():
                raise ConnectionError("TWS disconnected before this combo was sent")
            trade = orders.place(ib, s)
            went = True
            oid = getattr(trade.order, "orderId", None)
            ids.append(oid)
            state, said = await _acknowledged(trade)
            if state == "rejected":
                went = False
                raise RuntimeError(f"TWS rejected it: {said}")
            head = SENT
            if state == "waiting":
                quiet.append(len(msgs))
                head = UNSEEN
            msgs.append(f"{head} {s.summary()} | TWS orderId {oid} | ref {s.ref}" + (f" | TWS says: {said}" if said else ""))
            out["orders"].append(orders.progress(trade, nothing, int(t["quantity"]), t["combos"][k]))
            out["con_ids"].append(sent)
        except Exception as e:  # noqa: BLE001  report what is already in TWS, never only the error
            left = ", ".join(x.name for x in specs[k + 1:])
            msgs.append(f"FAILED {s.name}: {type(e).__name__}: {e}")
            if left:
                msgs.append(f"not sent: {left}")
            n = k + int(went)      # an order that went out counts, whatever broke while its answer was read
            out["orders"], out["con_ids"] = (out["orders"] + [None])[:n], (out["con_ids"] + [sent])[:n]
            if n:
                msgs.append(f"{n} of {len(specs)} combo(s) above went to TWS (not transmitted): check TWS before sending again")
            return {"status": "failed", "staged": n, "unconfirmed": await _unsure(ib, msgs, quiet), **out}
    return {"status": "staged", "staged": len(specs), "unconfirmed": await _unsure(ib, msgs, quiet), **out}


async def _unsure(ib, msgs: list[str], quiet: list[int]) -> bool:
    """TWS says nothing about an untransmitted order it accepts. One plain question after the last of them, once a ticket:
    TWS reads requests in order, so an answer means it has read them all, and it sent no error. Without an answer the
    messages say so; the ticket is not failed, because sending it again could put a second copy in TWS."""
    if not quiet or await _answers(ib):
        return False
    for i in quiet:
        msgs[i] = msgs[i].replace(UNSEEN, "SENT, but TWS did not confirm it: look for it in TWS before sending again.", 1)
    return True


async def _acknowledged(trade) -> tuple[str, str]:
    """Wait for TWS's answer to one order: rejected at once, accepted after it holds for SETTLE_S, waiting at ACK_S."""
    waited, seen = 0.0, None
    while True:
        state, said = orders.outcome(trade)
        if state == "rejected" or waited >= ACK_S:
            return state, said
        if state == "accepted":
            seen = waited if seen is None else seen
            if waited - seen >= SETTLE_S:
                return state, said
        await asyncio.sleep(0.1)
        waited += 0.1


async def _answers(ib) -> bool:
    """TWS answers a plain question on the same connection."""
    try:
        return bool(await asyncio.wait_for(ib.reqCurrentTimeAsync(), PING_S)) and ib.isConnected()
    except Exception:  # noqa: BLE001  no answer in time, or the connection went
        return False


def _claim(con, tid: int) -> bool:
    """confirmed → staging, atomically: a ticket cancelled meanwhile is left alone, and a crash after placing
    leaves it in `staging` (never re-placed) instead of `confirmed`."""
    cur = con.execute("UPDATE stage_tickets SET status='staging' WHERE id=? AND status='confirmed'", (tid,))
    con.commit()
    return cur.rowcount == 1


def recover(con) -> int:
    """At start-up, or after a pass broke off: tickets left in `staging` may or may not be in TWS. Mark them failed, never
    re-place. Every combo counts as sent until something says otherwise (`follow`, a new connection, or he looks in TWS and
    says it isn't there), so the hub can't let the same contract be closed twice or the same cash be used twice (BUG-55).
    The time on it is the confirm's, not the restart's: an order is for its day, so yesterday's must not hold today's close."""
    rows = con.execute("SELECT id, combos, confirmed FROM stage_tickets WHERE status='staging'").fetchall()
    for r in rows:
        res = {"status": "failed", "orders": [None] * len(json.loads(r["combos"])), "messages": [
            "the staging process stopped while placing this ticket: check TWS before sending it again"]}
        con.execute("UPDATE stage_tickets SET status='failed', staged=?, result=? WHERE id=? AND status='staging'",
                    (r["confirmed"] or clock.now_et().isoformat(timespec="seconds"), json.dumps(res), r["id"]))
    con.commit()
    return len(rows)


def _finish(con, tid: int, res: dict) -> None:
    con.execute("UPDATE stage_tickets SET status=?, staged=?, result=? WHERE id=? AND status='staging'",
                (res["status"], clock.now_et().isoformat(timespec="seconds"), json.dumps(res), tid))
    con.commit()


def _todays(con) -> list:
    """Tickets with an order in TWS: staged ones, and failed ones whose first combos went out. A day order's only today; one that
    stands until cancelled (GTC) until it filled or was cancelled, whatever day it was sent."""
    day = clock.now_et().date().isoformat()
    rows = con.execute("SELECT id, status, quantity, combos, result, account_id, tif, staged FROM stage_tickets WHERE status IN ('staged', 'failed') "
                       "AND (staged >= ? OR tif='GTC')", (day,)).fetchall()
    return [r for r in rows if r["staged"] >= day or not ticket_claims.over(json.loads(r["result"] or "{}"))]


def _sent(r, res: dict, trades: dict) -> int:
    """How many of a ticket's combos went to TWS. When a pass broke off while placing it, the connection's own orders say."""
    n = len(json.loads(r["combos"]))
    if r["status"] == "staged":
        return n
    if res.get("staged") is not None:
        return int(res["staged"])
    return max(len(res.get("orders") or []), next((k for k in range(n) if f"hub-{r['id']}-{k + 1}" not in trades), n))


def note_drop(con) -> None:
    """After a dropped connection: TWS has deleted this client's untransmitted orders, so say so on today's tickets. An
    order the hub knows nothing about counts as one of them: `follow` puts it right if TWS says it is working or filled."""
    for r in _todays(con):
        res = json.loads(r["result"] or "{}")
        n = _sent(r, res, {})
        if res.get("dropped") or not n:
            continue   # already told: the first drop removed them, a flapping connection adds nothing
        os = res.get("orders") or [None] * n
        lost = tickets.UNSEEN if r["tif"] == "GTC" else (*tickets.UNSEEN, "waiting")
        if r["tif"] == "GTC" and not any(o in lost for o in os):
            continue   # TWS has named it: it stands through a dropped connection, and through the night, until `_gone` says otherwise
        res["dropped"] = True
        res["orders"] = ["dropped" if o in lost else o for o in os]
        res.setdefault("messages", []).append(f"{clock.now_et():%H:%M} ET: the TWS connection dropped. Orders you had not "
                                              "transmitted were removed by TWS: check there before sending again")
        con.execute("UPDATE stage_tickets SET result=? WHERE id=?", (json.dumps(res), r["id"]))
    con.commit()


def _stray(ref: str) -> None:
    if ref not in _told:       # once, not every two seconds
        _told.add(ref)
        log.warning("TWS has an order or a fill called %s that is not that ticket's (other account or contracts): ignored", ref)


_told: set[str] = set()
_missed: dict[str, float] = {}      # standing order → when TWS first left it out of an answer, on this connection
_asked: list[float] = []            # when TWS was last asked


def _unlisted(ib, con) -> set[str]:
    """Standing orders the ticket says can still fill and this connection knows nothing about."""
    known = {getattr(t.order, "orderRef", "") for t in ib.trades()}
    return {ref for r in _todays(con) if r["tif"] == "GTC" for k, o in enumerate(json.loads(r["result"] or "{}").get("orders") or [])
            if o in ("working", "waiting", "part") and (ref := f"hub-{r['id']}-{k + 1}") not in known}


async def _gone(ib, con) -> set[str]:
    """Standing orders TWS says it no longer has: filled or cancelled while nobody looked. Letting one go frees its contracts for another
    close, so its absence alone proves nothing: a connection goes on when TWS didn't answer for the open orders at the start, and right after
    its login TWS may not have them yet. It takes two answers `GONE_S` apart, both without the order. No answer: it still stands."""
    if not (missing := _unlisted(ib, con)):
        _missed.clear()
        return set()
    now = asyncio.get_running_loop().time()
    if _asked and now - _asked[0] < GONE_S:
        return set()
    _asked[:] = [now]
    await asyncio.wait_for(ib.reqOpenOrdersAsync(), PING_S)
    missing &= _unlisted(ib, con)       # the answer adds what TWS does have to `ib.trades()`
    gone = {ref for ref in missing if ref in _missed}
    seen = {ref: _missed.get(ref, now) for ref in missing - gone}
    _missed.clear()
    _missed.update(seen)
    return gone


def follow(ib, con, gone: set[str] | frozenset[str] = frozenset()) -> int:
    """Write on today's tickets what TWS says became of each combo (`orders.progress`), and how much of each leg filled, so
    Stage can say filled, working or still unseen. An order or a fill counts only when its account and contracts are the
    ticket's own. Reads the connection's own orders and fills; places and changes nothing. A combo this connection knows
    nothing about keeps what was last written, unless it is one of `gone` (`_gone`). Returns how many tickets changed."""
    n, rows = 0, _todays(con)
    if not rows:
        return 0
    trades = {t.order.orderRef: t for t in ib.trades() if getattr(t.order, "orderRef", "")}
    fills: dict[str, list] = {}
    for f in ib.fills():
        fills.setdefault(f.execution.orderRef, []).append(f)
    for r in rows:
        res = json.loads(r["result"] or "{}")
        combos, lots = json.loads(r["combos"])[:_sent(r, res, trades)], int(r["quantity"])
        if not combos:
            continue
        none = [None] * len(combos)
        was, had, ids = res.get("orders") or none, (res.get("fills") or {}).get("legs") or none, res.get("con_ids") or none
        now, legs, sizes, had_sizes = [], [], [], res.get("lots") or none
        for k, c in enumerate(combos):
            ref = f"hub-{r['id']}-{k + 1}"
            t, every = trades.get(ref), fills.get(ref, [])
            mine = [f for f in every if orders.is_ours(f.contract, getattr(f.execution, "acctNumber", ""), r["account_id"], ids[k])]
            if t is not None and not orders.is_ours(t.contract, getattr(t.order, "account", ""), r["account_id"], ids[k]):
                t = None
            if (ref in trades and t is None) or len(mine) < len(every):
                _stray(ref)
            size = orders.real_lots(t, mine, had_sizes[k] or lots, c, ids[k])
            sizes.append(size)
            done = orders.filled_legs(mine, size, c, ids[k])
            if had[k] and sum(had[k]) > sum(done):     # a new connection may not list the first fills again
                done = had[k]
            state = orders.progress(t, done, size, c) or was[k]
            if ref in gone and ref not in trades and state in ("working", "waiting", "part"):
                state = "ended"     # it filled or was cancelled while we weren't looking
            now.append(state)
            legs.append([float(abs(int(lg["qty"])) * size) for lg in c["legs"]] if now[k] == "filled" else done)
        resized = sizes != [x or float(lots) for x in had_sizes]
        if now == was and legs == had and not resized:
            continue
        res["orders"] = now
        if resized:
            res["lots"] = sizes
            res.setdefault("messages", []).append(f"{clock.now_et():%H:%M} ET: the size was changed in TWS. " + ", ".join(
                f"{c['name']}: {s:g} lot{'' if s == 1 else 's'}" for c, s in zip(combos, sizes, strict=True)) + f". This ticket was for {lots}")
        if legs != had and any(any(x) for x in legs):
            res["fills"] = {"at": clock.now_et().isoformat(timespec="seconds"), "legs": legs}
        elif now == was and not resized:
            continue
        if all(o in ("filled", "part", "part_off", "working", "cancelled", "ended") for o in now):
            res["unconfirmed"] = False   # TWS has now said something about every one of them
        con.execute("UPDATE stage_tickets SET result=? WHERE id=?", (json.dumps(res), r["id"]))
        n += 1
    con.commit()
    return n


def heartbeat(con, connected: bool, port: int | None, detail: str = "", place: str | None = None) -> None:
    con.execute("INSERT INTO stage_heartbeat (id, ts, connected, port, detail, place) VALUES (1,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET ts=excluded.ts, connected=excluded.connected, port=excluded.port, detail=excluded.detail, "
                "place=excluded.place",
                (clock.now_et().isoformat(timespec="seconds"), int(connected), port, detail, place))
    con.commit()


async def tick(ib, con, settings: dict, port: int | None = None, reload: Callable[[], dict] | None = None,
               mode: str | None = None, sure: Callable[[], bool] = lambda: True) -> int:
    """One pass over confirmed tickets. Placing one can take seconds, so the settings and the time limit are read again
    before each: switching staging off, or a ticket running out of time, stops the next one of the same pass.
    With TWS on two computers `sure` is asked before each too: the hub still reads from this one. If not, the rest wait.
    Returns how many tickets were handled."""
    tickets.expire(con, settings)
    ids = [r["id"] for r in con.execute("SELECT id FROM stage_tickets WHERE status='confirmed' ORDER BY id")]
    for n, tid in enumerate(ids):
        if n:
            if reload is not None:
                with contextlib.suppress(Exception):   # half-written file: `run` reports it on the next pass
                    settings = reload()
            tickets.expire(con, settings)
        if not sure() or not role.may_send():      # the tickets wait, and nothing standing in TWS is touched (BUG-200)
            return n
        if not _claim(con, tid):
            continue
        if not tickets.enabled(settings):
            _finish(con, tid, {"status": "failed", "messages": ["staging was switched off before this ticket was staged"]})
            continue
        try:
            t = {**tickets.get(con, tid), "account_id": tickets.frozen_account(con, tid)}
            res = await stage_ticket(ib, t, settings, port, mode)
        except Exception as e:  # noqa: BLE001  the ticket shows why; the loop keeps the session alive
            res = {"status": "failed", "messages": [f"{type(e).__name__}: {e}"]}
        _finish(con, tid, res)
    return len(ids)


async def run(settings: dict | None = None, con=None, ib_factory: Callable[[], Any] = _ib_factory,
              max_loops: int | None = None, reload: Callable[[], dict] | None = None) -> str:
    """Run until stopped (or ``max_loops`` passes, for tests). Returns why it stopped.

    Settings are read again every pass (``reload``, default: the settings files when none were passed in), so
    switching ``staging.enabled`` off refuses every ticket from the next pass on. The connection stays open while
    it is off: closing it would make TWS delete orders already staged and not yet transmitted."""
    if reload is None and settings is None:
        reload = config.load_settings
    settings = settings or config.load_settings()
    if not tickets.enabled(settings):
        return "staging is switched off (staging.enabled: false)"
    tws = settings.get("tws") or {}
    cid = int(tws.get("staging_client_id", 77))
    all_places = places(settings)
    many, place = len(all_places) > 1, all_places[0] if len(all_places) == 1 else None
    con = con or db.open_db(db.db_path(settings))
    if recover(con):
        log.warning("tickets left mid-staging by a previous run were marked failed: check TWS")
    ib = ib_factory()
    loops, bad_settings, broke = 0, "", ""
    while max_loops is None or loops < max_loops:
        loops += 1
        if not role.holding():      # N21: the other computer has the hub, and its staging process sends his orders now
            if ib.isConnected():
                await let_go(ib)
            return "the hub moved to the other computer"
        if reload is not None:
            try:
                settings, bad_settings = reload(), ""
            except Exception as e:  # noqa: BLE001  a half-written settings file: keep the last good copy
                bad_settings = f" · settings file unreadable ({type(e).__name__}): using the last good copy"
                log.warning("could not re-read settings, keeping the last copy: %s", e)
        ttl = tickets.ttl_min(settings)[2]
        try:
            if many:
                place = await follow_hub(ib, con, all_places, place)
            await _pass(ib, con, settings, place, many, cid, tws, bad_settings + (f" · {ttl}" if ttl else "") + broke, reload)
            broke = ""
        except Exception as e:  # noqa: BLE001  nothing may end the process (a busy database, a bad setting): TWS would delete the staged orders
            log.exception("staging: this pass failed, retrying")
            broke = f" · the last pass failed ({type(e).__name__}), retrying"
            with contextlib.suppress(sqlite3.Error):
                con.rollback()
                recover(con)   # passes run one at a time, so a ticket still in `staging` here was interrupted
        await asyncio.sleep(POLL_S if ib.isConnected() else RETRY_S)
    return "stopped"


async def follow_hub(ib, con, all_places: list[Place], now: Place | None) -> Place | None:
    """With TWS on two computers: the TWS the hub reads from is the one that holds his login, so orders are staged there and
    nowhere else. The hub silent (a restart, or no TWS holds the login): stay where we are, and `_pass` places nothing. Moving ends the connection, and TWS then removes
    orders he had not transmitted: those sat in a TWS whose login has gone to the other computer, and `note_drop` says so."""
    want = where(con, {"tws": {"places": [vars(p) for p in all_places]}})
    if want is None or want == now:
        return now
    if ib.isConnected():
        log.warning("staging moves to TWS on %s", want.name)
        await let_go(ib)
    return want


async def _pass(ib, con, settings, place: Place | None, many: bool, cid, tws, bad_settings, reload=None) -> None:
    """Connect if needed, heartbeat, then stage what is confirmed."""
    if place is None:
        heartbeat(con, False, None, "waiting for the hub to find a TWS that is logged in" + bad_settings)
        return
    host, port, name = place.host, place.port, place.name if many else None

    def sure() -> bool:     # the hub reads from this TWS right now
        return not many or where(con, {"tws": {"places": [vars(place)]}}) == place
    on = f" on {name}" if name else ""
    if not ib.isConnected():
        try:
            await ib.connectAsync(host, port, clientId=cid, timeout=int(tws.get("connect_timeout_s", 8)))
            log.info("staging connected to %s:%s as client %s", host, port, cid)
            _missed.clear()
            _asked.clear()
            note_drop(con)   # any new connection, a restart of this process included, means the last one ended
            await _look(ib, con)   # before anything new is placed: an order he did transmit is working or filled, not dropped
        except Exception as e:  # noqa: BLE001  retried; the Stage tab shows the detail
            heartbeat(con, False, port, f"connect failed{on}: {type(e).__name__}: {e}{bad_settings}", name)
            return
    heartbeat(con, True, port, (f"client {cid}{on}" if tickets.enabled(settings) else
              f"client {cid}{on} · staging switched off: new tickets are refused, staged orders stay in TWS") + ("" if sure() else " · nothing new is sent until the hub sees this TWS logged in")
              + ("" if role.may_send() else " · nothing new is sent until GitHub says that this computer still has the hub")
              + bad_settings, name)
    await tick(ib, con, settings, port, reload, place.mode, sure)
    await _look(ib, con)


async def _look(ib, con) -> None:
    gone: set[str] = set()
    try:
        gone = await _gone(ib, con)
    except Exception as e:  # noqa: BLE001  no answer: every standing order still stands
        log.warning("TWS did not say which orders are open: %s: %s", type(e).__name__, e)
    try:
        follow(ib, con, gone)
    except Exception as e:  # noqa: BLE001  a report, not an order: it must never disturb the staging pass
        log.warning("could not read what became of the staged orders: %s: %s", type(e).__name__, e)
