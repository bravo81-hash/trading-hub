"""A roll sent to Stage as one order (J11): it may only take off what is held, and its cash and caps count the difference."""
import asyncio
import threading
from datetime import timedelta

import pytest

from test_stage import FLAT, NOW, ON, FakeIB, con, fixed_clock  # noqa: F401  the fixtures
from trading_hub import ticket_claims, tickets
from trading_hub.risk import inputs
from trading_hub.staging import runner
from trading_hub.stocks import cash

NEAR, FAR, LONG = "20261204", "20270108", "20270618"


def L(qty, strike, expiry=NEAR, right="C"):  # noqa: N802
    return {"qty": qty, "right": right, "strike": strike, "expiry": expiry, "tradingClass": "XYZ"}


def held(*legs, account="MGN"):
    return {**FLAT, "legs": [{"account": account, "tradingClass": "XYZ", "underlying": "XYZ", **x} for x in legs]}


def body(*legs, lots=1, limit=-1.5, **kw):
    return {"source": "stocks", "symbol": "XYZ", "account": "MGN", "name": "Roll XYZ", "strategy": "diagonal", "quantity": lots, "rolling": True,
            "combos": [{"name": "Roll", "legs": list(legs), "limit": limit}], **kw}


DIAG = held(L(2, 85, LONG), L(-2, 102))
ROLL = body(L(1, 102), L(-1, 105, FAR), lots=2)


def test_a_roll_is_one_order_and_the_hub_marks_what_it_closes(con):  # noqa: F811
    t = tickets.create(con, ON, ROLL, NOW, DIAG)
    assert t["rolling"] and not t["closing"] and [bool(x.get("off")) for x in t["combos"][0]["legs"]] == [True, False]
    tickets.confirm(con, ON, t["id"], "XYZ", True, NOW, DIAG)
    ib = FakeIB()
    asyncio.run(runner.run(ON, con, lambda: ib, max_loops=1))
    assert tickets.get(con, t["id"])["status"] == "staged" and len(ib.placed) == 1
    bag, order = ib.placed[0]
    assert order.transmit is False and order.totalQuantity == 2 and [x.action for x in bag.comboLegs] == ["BUY", "SELL"]


@pytest.mark.parametrize("legs,lots,why", [
    ((L(1, 101), L(-1, 105, FAR)), 1, "not a roll"),                                  # he isn't short that strike
    ((L(1, 102), L(-1, 105, FAR)), 3, "not a close|you hold"),                        # more than he holds
    ((L(1, 102), L(-2, 105, FAR)), 1, "sells 2 calls and buys back 1"),
    ((L(1, 102), L(-1, 85, LONG)), 1, "not a roll"),                                  # it only closes: nothing replaces it
    ((L(1, 102), L(-1, 105, "20270716")), 1, "no long call behind it"),               # the new short outlives the long call
])
def test_what_is_not_a_roll_is_refused(con, legs, lots, why):  # noqa: F811
    with pytest.raises(tickets.TicketError, match=why):
        tickets.create(con, ON, body(*legs, lots=lots), NOW, DIAG)


def test_the_request_cannot_claim_what_it_closes(con):  # noqa: F811
    with pytest.raises(tickets.TicketError, match="live IBKR positions"):
        tickets.create(con, ON, ROLL, NOW, None)
    lie = body({**L(1, 102), "off": True}, L(-1, 105, FAR))
    with pytest.raises(tickets.TicketError, match="not a roll"):
        tickets.create(con, ON, lie, NOW, FLAT)
    for bad in ({"source": "index", "symbol": "SPX"}, {"closing": True}):
        with pytest.raises(tickets.TicketError):
            tickets.create(con, ON, {**ROLL, **bad}, NOW, DIAG)


def test_a_position_that_changed_stops_the_confirm(con):  # noqa: F811
    t = tickets.create(con, ON, ROLL, NOW, DIAG)
    with pytest.raises(tickets.TicketError, match="has changed since this roll was made"):
        tickets.confirm(con, ON, t["id"], "XYZ", True, NOW, held(L(2, 85, LONG)))
    assert tickets.confirm(con, ON, t["id"], "XYZ", True, NOW, DIAG)["status"] == "confirmed"


def test_the_same_short_is_not_rolled_twice_nor_rolled_and_closed(con):  # noqa: F811
    first = tickets.create(con, ON, ROLL, NOW, DIAG)
    with pytest.raises(tickets.TicketError, match=f"already being closed by ticket #{first['id']}"):
        tickets.create(con, ON, body(L(1, 102), L(-1, 107, FAR), lots=1, name="again"), NOW, DIAG)
    shut = {**body(L(1, 102), lots=2, limit=.6, name="Close XYZ"), "rolling": False, "closing": True}
    with pytest.raises(tickets.TicketError, match="already being closed"):
        tickets.create(con, ON, shut, NOW, DIAG)
    tickets.cancel(con, first["id"])
    assert tickets.create(con, ON, shut, NOW, DIAG)["closing"]


def test_a_new_short_that_clashes_with_another_trade_is_refused(con):  # noqa: F811
    other = held(L(2, 85, LONG), L(-2, 102), L(2, 105, FAR))
    with pytest.raises(tickets.TicketError, match="leg clash|not a roll"):
        tickets.create(con, ON, ROLL, NOW, other)


def _book(usd):
    return {"margins": {"SMSF": {"available": usd, "currency": "USD"}}, "as_of": (NOW - timedelta(minutes=2)).isoformat()}


def test_a_put_rolled_in_the_smsf_needs_cash_only_for_the_difference(con):  # noqa: F811
    pos = held(L(-1, 100, right="P"), account="SMSF")
    down, up = (body(L(1, 100, right="P"), L(-1, k, FAR, "P"), account="SMSF", limit=-.5) for k in (95, 110))
    assert tickets.create(con, ON, down, NOW, pos, book=_book(0))["rolling"]                     # less cash than now: nothing to find
    tickets.cancel(con, 1)
    with pytest.raises(tickets.TicketError, match=r"\$1,000 more buys the shares"):
        tickets.create(con, ON, up, NOW, pos, book=_book(900))
    assert tickets.create(con, ON, up, NOW, pos, book=_book(1000))["status"] == "new"
    leg = {"qty": -1, "right": "P", "strike": 100.0, "expiry": FAR}
    assert cash.behind(_book(0), "SMSF", [leg], 1, now=NOW, freed=[{**leg, "expiry": NEAR}]) is None


def test_the_caps_see_the_new_legs_and_what_the_roll_lets_go(con):  # noqa: F811
    t = tickets.create(con, ON, ROLL, NOW, DIAG)
    rows = ticket_claims.on_the_way(con, "MGN", now=NOW)
    assert [(r["id"], r["closing"], r["rolling"]) for r in rows] == [(t["id"], True, True), (t["id"], False, True)]
    assert [x["strike"] for x in rows[0]["legs"]] == [102] and [x["strike"] for x in rows[1]["legs"]] == [105] and rows[1]["freed"][0]["qty"] < 0


def test_a_check_before_sending_says_what_it_rolls(con, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    from trading_hub import state
    from trading_hub.app import app
    from trading_hub.core import security
    st = state.get()
    st.settings.update(ON)
    st.extras["positions"] = DIAG
    monkeypatch.setattr(inputs, "current", lambda st: None)
    r = TestClient(app, base_url="http://localhost:8800").post("/api/stage/check", json=ROLL, headers={"X-Hub-Token": security.TOKEN})
    lines = {x["id"]: x for x in r.json()["lines"]}
    assert r.status_code == 200 and lines["clash"]["label"] == "You hold it" and r.json()["room"] == []


def test_a_roll_says_what_it_did_not_check(con, monkeypatch):  # noqa: F811
    """Muse's review of PR 185: a sold put rolled in the SMSF with no free cash read as "covered as before"."""
    from types import SimpleNamespace

    from trading_hub import ticket_checks
    down = body(L(1, 100, right="P"), L(-1, 95, FAR, "P"), account="SMSF", limit=-.5)
    st = SimpleNamespace(settings=ON, con=con, lock=threading.RLock(), extras={"positions": held(L(-1, 100, right="P"), account="SMSF")})
    prices = {"source": "tws", "ts": NOW.isoformat(), "text": "", "weak": [], "max_min": 30}
    look = lambda b, book: (setattr(st, "book", book), {x["id"]: x for x in ticket_checks.rows(st, b, prices, None, None)})[1]  # noqa: E731
    monkeypatch.setattr(inputs, "current", lambda s: s.book)
    got = look(down, _book(0))
    assert got["cash"]["state"] == "info" and "$9,500 if assigned" in got["cash"]["text"] and "Not checked again" in got["cash"]["text"] and " 0 USD free" in got["cash"]["text"]
    assert "covered" not in got["clash"]["text"].replace("uncovered", "")
    assert "has not been read" in look(down, None)["cash"]["text"]
    st.extras["positions"] = held(L(-1, 102))
    bare = body(L(1, 102), L(-1, 105, FAR))
    assert look(bare, None)["clash"]["state"] == "warn" and "nothing caps the loss" in look(bare, None)["clash"]["text"] and "cash" not in look(bare, None)
    shares = {"account": "MGN", "underlying": "XYZ", "secType": "STK", "qty": 100}
    st.extras["positions"] = {**held(L(-1, 102)), "legs": [*held(L(-1, 102))["legs"], shares]}
    assert look(bare, None)["clash"]["state"] in ("ok", "warn") and "nothing caps" not in look(bare, None)["clash"]["text"]
