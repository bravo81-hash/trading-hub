"""Target orders that stand in TWS until cancelled (J13), and SPX/RUT changes sent as one order (J11). Every order stays untransmitted."""
import asyncio
from datetime import timedelta

import pytest

from test_stage import FLAT, NOW, ON, Quiet, _fill, _held, _ok, _shut, con, fixed_clock, on_the_day  # noqa: F401  the fixtures
from trading_hub import ticket_checks, tickets
from trading_hub.api import modeler
from trading_hub.risk import exits
from trading_hub.staging import orders, runner

HELD = _held((6725, 1), (6575, -1))
SPOT = 6900.0


def _target(limit=-20.0, **kw):
    return {**_shut((6725, -1), (6575, 1), limit=limit, name="Target fly"), "standing": True, **kw}


def _sent(con, ib=None):  # noqa: F811
    """A target order he confirmed, now in TWS with transmit off."""
    ib = ib or Quiet()
    ib.connected = True
    t = tickets.create(con, ON, _target(), NOW, HELD, spot=SPOT)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW, HELD, spot=SPOT)
    asyncio.run(runner.tick(ib, con, ON))
    return ib, t["id"]


def _state(con, tid):  # noqa: F811
    return tickets.get(con, tid)["result"]["orders"]


def _call(k=7000, qty=-1):
    return {"account": "MGN", "tradingClass": "SPX", "underlying": "SPX", "right": "C", "strike": k, "expiry": "20270114", "qty": qty}


def _tws(*legs, price=5.0, trigger=None, kind="LMT", units=1, **kw):
    """TWS's own list with one order typed by hand."""
    o = {"ref": None, "account": "MGN", "symbol": "SPX", "side": "SELL", "type": kind, "price": price, "trigger": trigger, "units": units, "filled": 0, "tif": "GTC", "working": True, "when": [],
         "legs": [{"qty": q, "right": "P", "strike": k, "expiry": "20270114", "root": "SPX"} for k, q in legs], **kw}
    return {"status": "ok", "orders": [o]}


# ---------------------------------------------------------------- the order itself
def test_a_target_order_reaches_tws_until_cancelled_and_untransmitted(con, on_the_day):  # noqa: F811
    ib, tid = _sent(con)
    (_, order), = ib.placed
    assert order.tif == "GTC" and order.transmit is False and order.lmtPrice == -20.0
    t = tickets.get(con, tid)
    assert t["standing"] and t["closing"] and "tif" not in t and "stands until cancelled" in " ".join(t["result"]["messages"])


def test_every_other_order_is_for_the_day(con, on_the_day):  # noqa: F811
    ib = Quiet()
    ib.connected = True
    t = tickets.create(con, ON, _shut((6725, -1)), NOW, HELD)
    _ok(con, t, HELD)
    asyncio.run(runner.tick(ib, con, ON))
    assert not t["standing"] and ib.placed[0][1].tif == "DAY"
    with pytest.raises(ValueError, match="stands until cancelled"):
        orders.spec_for({"name": "x", "limit": 1, "legs": [{"qty": 1, "right": "P", "strike": 5, "expiry": "20270115", "tradingClass": "SPX"}]}, "SPX", 1,
                        {("SPX", "20270115", 5.0, "P"): 1}, "DU1", tif="IOC").validate()


# ---------------------------------------------------------------- which trades get one
def test_a_short_call_in_the_money_is_left_out_when_made_and_when_confirmed(con):  # noqa: F811
    held = {**HELD, "legs": [_call()]}
    body = {**_target(limit=5.0), "combos": [{"name": "Target", "limit": 5.0, "legs": [{**_call(qty=1), "expiry": "20270115"}]}]}
    with pytest.raises(tickets.TicketError, match="short 7000 call is in the money"):
        tickets.create(con, ON, body, NOW, held, spot=7001.0)
    with pytest.raises(tickets.TicketError, match="no price for the stock or index"):
        tickets.create(con, ON, body, NOW, held)
    t = tickets.create(con, ON, body, NOW, held, spot=6990.0)
    with pytest.raises(tickets.TicketError, match="in the money"):       # it moved in before he confirmed
        tickets.confirm(con, ON, t["id"], "SPX", True, NOW, held, spot=7010.0)
    assert tickets.confirm(con, ON, t["id"], "SPX", True, NOW, held, spot=6990.0)["status"] == "confirmed"


def test_it_has_to_be_one_order_that_closes(con):  # noqa: F811
    two = _target()
    two["combos"] = [{"name": n, "limit": x, "legs": [lg]} for n, x, lg in zip("ab", (-30.0, 10.0), two["combos"][0]["legs"])]
    with pytest.raises(tickets.TicketError, match="more than one order"):
        tickets.create(con, ON, two, NOW, HELD, spot=SPOT)
    with pytest.raises(tickets.TicketError):
        tickets.create(con, ON, {**_target(), "closing": False}, NOW, HELD, spot=SPOT)


# ---------------------------------------------------------------- after the day it was sent
def _next_day(monkeypatch, days=1):
    later = NOW + timedelta(days=days)
    monkeypatch.setattr(runner.clock, "now_et", lambda now=None: now or later)
    return later


def test_a_transmitted_target_order_stands_through_the_night_and_holds_its_contracts(con, on_the_day, monkeypatch):  # noqa: F811
    ib, tid = _sent(con)
    ib.book[0].orderStatus.status, ib.book[0].orderStatus.permId = "Submitted", 9
    runner.follow(ib, con)
    runner.note_drop(con)
    assert _state(con, tid) == ["working"] and not tickets.get(con, tid)["result"].get("dropped")
    later = _next_day(monkeypatch)
    held = {**HELD, "captured_at": later.isoformat()}
    with pytest.raises(tickets.TicketError, match="your target order is in the way"):
        tickets.create(con, ON, _shut((6725, -1), (6575, 1), limit=-30.0), later, held)
    ref, ids = ib.placed[0][1].orderRef, tickets.get(con, tid)["result"]["con_ids"][0]
    ib.done = [_fill(ref, "OPT", i, 1) for i in ids]
    runner.follow(ib, con)
    assert _state(con, tid) == ["filled"]


def test_one_he_never_transmitted_goes_with_the_connection(con, on_the_day):  # noqa: F811
    ib, tid = _sent(con)
    runner.note_drop(con)
    assert _state(con, tid) == ["dropped"]
    assert tickets.create(con, ON, _target(limit=-21.0), NOW, HELD, spot=SPOT)["status"] == "new"


def _look(ib, con, monkeypatch, wait=0.0):
    """One pass of the staging process, `wait` between two questions to TWS."""
    monkeypatch.setattr(runner, "GONE_S", wait)
    asyncio.run(runner._look(ib, con))


@pytest.fixture(autouse=True)
def new_connection():
    runner._missed.clear()
    runner._asked.clear()


@pytest.mark.parametrize("state", ["working", "waiting"])
def test_one_missed_read_never_frees_the_contracts(con, on_the_day, monkeypatch, state):  # noqa: F811
    """Gemini, 27 Dec 2026: a reconnect whose list of open orders didn't arrive made the ticket "ended" at once."""
    ib, tid = _sent(con)
    ib.book[0].orderStatus.status, ib.book[0].orderStatus.permId = ("Submitted" if state == "working" else "Inactive"), 9
    runner.follow(ib, con)
    assert _state(con, tid) == [state]
    order, ib.book = ib.book, []
    runner.note_drop(con)                           # a new connection
    runner.follow(ib, con)
    _look(ib, con, monkeypatch, 60)                 # TWS answered once without it
    _look(ib, con, monkeypatch, 60)                 # too soon to ask again
    assert _state(con, tid) == [state]
    with pytest.raises(tickets.TicketError, match="already being closed|in the way"):
        tickets.create(con, ON, _shut((6725, -1), (6575, 1), limit=-30.0), NOW, HELD)

    async def silent():
        raise TimeoutError
    monkeypatch.setattr(ib, "reqOpenOrdersAsync", silent)
    for _ in range(3):
        _look(ib, con, monkeypatch)                 # no answer is not a no
    assert _state(con, tid) == [state]

    async def late():
        ib.book = order
    monkeypatch.setattr(ib, "reqOpenOrdersAsync", late)
    _look(ib, con, monkeypatch)                     # the second answer has it
    assert _state(con, tid) == [state] and not runner._missed


def test_one_tws_no_longer_lists_has_ended_and_frees_its_contracts(con, on_the_day, monkeypatch):  # noqa: F811
    ib, tid = _sent(con)
    ib.book[0].orderStatus.status = "Submitted"
    runner.follow(ib, con)
    order, ib.book = ib.book, []
    later = _next_day(monkeypatch, 3)
    _look(ib, con, monkeypatch)
    assert _state(con, tid) == ["working"]
    _look(ib, con, monkeypatch)                     # the second answer without it
    assert _state(con, tid) == ["ended"]
    held = {**HELD, "captured_at": later.isoformat()}
    free = tickets.create(con, ON, _shut((6725, -1), (6575, 1), limit=-30.0), later, held)
    tickets.cancel(con, free["id"])
    ib.book = order                              # it was there after all: the hub goes on looking
    runner.follow(ib, con)
    assert _state(con, tid) == ["working"]
    ib.book[0].orderStatus.status = "Cancelled"
    runner.follow(ib, con)
    assert _state(con, tid) == ["cancelled"] and tickets.create(con, ON, _shut((6725, -1), limit=-30.0), later, held)["status"] == "new"


# ---------------------------------------------------------------- orders already in TWS
def test_a_limit_order_in_tws_that_closes_the_same_contracts_stops_a_second_close(con):  # noqa: F811
    held = {**HELD, "orders": _tws((6725, -1), (6575, 1))}
    with pytest.raises(tickets.TicketError, match="TWS already has an order that closes"):
        tickets.create(con, ON, _shut((6725, -1)), NOW, held)
    for free in (_tws((6725, 1)), _tws((6725, -1), account="SMSF"), _tws((6725, -1), working=False), _tws((6400, -1))):
        assert tickets.cancel(con, tickets.create(con, ON, _shut((6725, -1)), NOW, {**HELD, "orders": free})["id"])


def test_a_stop_or_an_unread_list_only_warns(con):  # noqa: F811
    chk = lambda orders: tickets.clash_check(ON, "MGN", "SPX", tickets.legs_only(_shut((6725, -1)), "index", "SPX"), {**HELD, "orders": orders}, True)  # noqa: E731
    assert "cancel it once this fills" in _told(chk(_tws((6725, -1), price=None, trigger=9.0, kind="STP")))
    assert "can't see" in _told(chk({"status": "missing", "why": "TWS timed out"}))
    assert not chk({"status": "ok", "orders": []}).get("waiting")


def _told(chk):
    return " ".join(chk["waiting"])


# ---------------------------------------------------------------- one order for an index change
def _roll(*legs, account="MGN", limit=2.0):
    return {"source": "index", "symbol": "SPX", "account": account, "name": "Roll SPX", "strategy": "a14", "quantity": 1, "rolling": True,
            "combos": [{"name": "Change", "limit": limit, "legs": [{"tradingClass": "SPX", "right": "P", "expiry": "20270115", **x} for x in legs]}]}


def test_an_index_change_goes_to_tws_as_one_order(con, on_the_day):  # noqa: F811
    ib = Quiet()
    ib.connected = True
    t = tickets.create(con, ON, _roll({"qty": 1, "strike": 6575}, {"qty": -1, "strike": 6600, "opens": True}), NOW, HELD)
    assert t["rolling"] and [bool(x.get("off")) for x in t["combos"][0]["legs"]] == [True, False]
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW, HELD)
    asyncio.run(runner.tick(ib, con, ON))
    (bag, order), = ib.placed
    assert order.transmit is False and order.tif == "DAY" and len(bag.comboLegs) == 2


def test_a_new_leg_never_closes_another_trade_unseen(con):  # noqa: F811
    held = _held((6725, 1), (6575, -1), (6600, 1))
    with pytest.raises(tickets.TicketError, match="holds the other side of it in another trade"):
        tickets.create(con, ON, _roll({"qty": 1, "strike": 6575}, {"qty": -1, "strike": 6600, "opens": True}), NOW, held)


def test_the_smsf_index_roll_may_not_lean_on_a_later_call(con):  # noqa: F811
    held = {**FLAT, "legs": [{**_call(7000), "account": "SMSF"}, {**_call(7100, 1), "account": "SMSF"}]}
    ok = _roll({"qty": 1, "strike": 7000, "right": "C"}, {"qty": -1, "strike": 7050, "right": "C"}, account="SMSF")
    assert tickets.create(con, ON, ok, NOW, held)["rolling"]
    early = _roll({"qty": 1, "strike": 7000, "right": "C"}, {"qty": -1, "strike": 7050, "right": "C", "expiry": "20261231", "tradingClass": "SPXW"}, account="SMSF")
    with pytest.raises(tickets.TicketError):
        tickets.create(con, ON, early, NOW, held)


def _mode(held, *legs, ticker="SPX"):
    x = lambda q, k, r="P": {"qty": q, "strike": k, "right": r, "expiry": "2027-01-15"}  # noqa: E731
    return modeler._order({"ticker": ticker, "quotes": {}}, [x(*i) for i in legs], [x(*i) for i in held])["mode"]


def test_the_modeler_says_one_order_or_two():
    fly = [(1, 6725), (-2, 6575), (1, 6375)]
    assert _mode(fly, (2, 6575), (-2, 6550)) == "roll"
    assert _mode(fly, (1, 6575), (-2, 6550)) == "two"                                          # sells more than it buys back
    assert _mode(fly, (-1, 6725), (2, 6575), (-1, 6375), (1, 6700), (-2, 6550)) == "two"        # five legs
    assert _mode(fly, (-1, 6725), (2, 6575), (-1, 6375)) == "close"


# ---------------------------------------------------------------- what the page offers
def _trade(**kw):
    return {"pnl_now": 40.0, "one_pnl": None, "spot": 100.0, "legs": [{"qty": -2.0, "strike": 95.0, "right": "P", "expiry": "2027-01-15", "root": "XYZ", "open_price": 1.5, "mid": 1.2}], **kw}


def test_the_target_order_is_the_whole_position_turned_round():
    s = exits.standing(_trade(), {"side": "Buy", "px": 0.75, "units": 2}, 150.0)
    assert s["limit"] == 1.5 and [x["qty"] for x in s["legs"]] == [2.0] and s["why"] is None and s["usd"] == pytest.approx(150 - 2 * 2 * exits.COMM_SIDE, abs=6)
    assert exits.standing(_trade(), {"side": "Sell", "px": 0.75, "units": 2}, 150.0)["limit"] == -1.5
    assert exits.standing(_trade(), None, 150.0) is None


@pytest.mark.parametrize("over,px,why", [
    ({"pnl_now": 160.0}, 0.75, "at its target now"), ({}, 0.0, "leaves nothing to pay"),
    ({"legs": [{"qty": -1.0, "strike": 95.0, "right": "C", "expiry": "2027-01-15", "root": "XYZ", "open_price": 6.0, "mid": 5.8}]}, 0.75, "in the money")])
def test_a_trade_left_out_says_why(over, px, why):
    assert why in exits.standing(_trade(**over), {"side": "Buy", "px": px, "units": 1}, 150.0)["why"]


def test_the_check_says_how_long_it_stands():
    assert "until it fills or you cancel it" in ticket_checks.STANDS


def test_a_standing_order_stays_on_the_list_however_many_tickets_follow(con, on_the_day):  # noqa: F811
    ib, tid = _sent(con)
    for i in range(3):
        tickets.cancel(con, tickets.create(con, ON, _shut((6725, -1), name=f"T{i}"), NOW, None)["id"])
    assert tid in [t["id"] for t in tickets.listing(con, 2)] and len(tickets.listing(con, 2)) == 3
    con.execute("UPDATE stage_tickets SET result=NULL WHERE id=?", (tid,))
    assert tid in [t["id"] for t in tickets.listing(con, 2)]            # nothing written about it: it may still stand
    con.rollback()
    ib.book[0].orderStatus.status = "Cancelled"
    runner.follow(ib, con)
    assert tid not in [t["id"] for t in tickets.listing(con, 2)]
