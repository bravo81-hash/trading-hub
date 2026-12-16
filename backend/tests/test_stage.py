"""C10 Stage (J1): tickets from Index, the typed-symbol confirm, and the staging process placing combos untransmitted."""
import asyncio
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from trading_hub import tickets
from trading_hub.core import clock, db
from trading_hub.staging import orders, runner

NOW = datetime(2026, 12, 2, 15, 0, tzinfo=clock.ET)
ON = {"staging": {"enabled": True}, "tws": {"port": 7497, "staging_client_id": 77}, "accounts": {"MGN": "DU1234567"}}
OFF = {"staging": {"enabled": False}}


def fly_body(**kw):
    legs = [{"qty": 1, "right": "P", "strike": 6725, "expiry": "20270115", "tradingClass": "SPX"},
            {"qty": -2, "right": "P", "strike": 6575, "expiry": "20270115", "tradingClass": "SPX"},
            {"qty": 1, "right": "P", "strike": 6375, "expiry": "20270115", "tradingClass": "SPX"}]
    hedge = [{"qty": -1, "right": "C", "strike": 7125, "expiry": "20270115", "tradingClass": "SPX"},
             {"qty": 1, "right": "C", "strike": 7200, "expiry": "20270219", "tradingClass": "SPX"}]
    b = {"source": "index", "symbol": "SPX", "account": "MGN", "name": "58/79 BWB", "strategy": "fly", "quantity": 2,
         "combos": [{"name": "Put fly", "legs": legs, "limit": 5.2}, {"name": "Call diagonal", "legs": hedge, "limit": 18.3}]}
    b.update(kw)
    return b


@pytest.fixture
def con():
    c = db.open_db(":memory:")
    yield c
    c.close()


def test_ticket_rules(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    assert t["status"] == "new" and t["account"] == "MGN" and len(t["combos"]) == 2
    for bad in ({"source": "desk"}, {"symbol": "NDX"}, {"quantity": 0}, {"quantity": 2.5}, {"account": "All"}):
        with pytest.raises(tickets.TicketError):
            tickets.create(con, ON, fly_body(**bad), NOW)
    nolimit = fly_body()
    nolimit["combos"][0]["limit"] = None
    with pytest.raises(tickets.TicketError, match="limit"):
        tickets.create(con, ON, nolimit, NOW)
    wrong_cls = fly_body()
    wrong_cls["combos"][0]["legs"][0]["tradingClass"] = "RUTW"
    with pytest.raises(tickets.TicketError):
        tickets.create(con, ON, wrong_cls, NOW)


def test_smsf_cannot_take_a_call_diagonal_on_spx(con):
    with pytest.raises(tickets.TicketError):
        tickets.create(con, ON, fly_body(account="SMSF"), NOW)
    b = fly_body(account="SMSF")
    b["combos"] = b["combos"][:1]
    assert tickets.create(con, ON, b, NOW)["account"] == "SMSF"


def test_confirm_needs_staging_on_the_box_and_the_symbol(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    with pytest.raises(tickets.TicketError, match="switched off"):
        tickets.confirm(con, OFF, t["id"], "SPX", True, NOW)
    with pytest.raises(tickets.TicketError, match="tick"):
        tickets.confirm(con, ON, t["id"], "SPX", False, NOW)
    with pytest.raises(tickets.TicketError, match="type SPX"):
        tickets.confirm(con, ON, t["id"], "spy", True, NOW)
    assert tickets.confirm(con, ON, t["id"], " spx ", True, NOW)["status"] == "confirmed"
    with pytest.raises(tickets.TicketError):
        tickets.confirm(con, ON, t["id"], "SPX", True, NOW)  # only once
    assert tickets.cancel(con, t["id"])["status"] == "cancelled"


class FakeIB:
    def __init__(self, missing=()):
        self.placed, self.missing, self.connected, self.n = [], set(missing), False, 0

    def isConnected(self):
        return self.connected

    async def connectAsync(self, host, port, clientId, timeout):
        assert clientId == 77
        self.connected = True

    async def qualifyContractsAsync(self, c):
        key = (c.tradingClass, c.lastTradeDateOrContractMonth, c.strike, c.right)
        if key in self.missing or c.lastTradeDateOrContractMonth.endswith("15"):  # AM monthly listed on the Thursday
            return []
        self.n += 1
        c.conId = 1000 + self.n
        return [c]

    def placeOrder(self, bag, order):
        self.placed.append((bag, order))

        class T:
            pass
        t = T()
        t.order = order
        order.orderId = len(self.placed)
        return t


def test_runner_stages_confirmed_tickets_untransmitted(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW)
    ib = FakeIB()
    assert asyncio.run(runner.run(ON, con, lambda: ib, max_loops=1)) == "stopped"
    done = tickets.get(con, t["id"])
    assert done["status"] == "staged", done["result"]
    assert len(ib.placed) == 2 and all(o.transmit is False for _, o in ib.placed)
    fly_bag, fly_order = ib.placed[0]
    assert fly_bag.secType == "BAG" and fly_bag.exchange == "CBOE"
    assert [lg.ratio for lg in fly_bag.comboLegs] == [1, 2, 1] and [lg.action for lg in fly_bag.comboLegs] == ["BUY", "SELL", "BUY"]
    assert fly_order.action == "BUY" and float(fly_order.totalQuantity) == 2 and float(fly_order.lmtPrice) == 5.2  # ib_async 3 uses Decimal
    assert "not transmitted" in done["result"]["messages"][0]
    assert tickets.status(con, ON)["process"]["alive"]


def test_runner_reports_missing_contracts_and_refuses_when_switched_off(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW)
    ib = FakeIB(missing={("SPX", "20270114", 6725.0, "P")})
    asyncio.run(runner.tick(ib, con, ON))
    r = tickets.get(con, t["id"])
    assert r["status"] == "failed" and "could not find" in r["result"]["messages"][0] and not ib.placed
    t2 = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t2["id"], "SPX", True, NOW)
    asyncio.run(runner.tick(FakeIB(), con, OFF))
    assert tickets.get(con, t2["id"])["status"] == "failed"
    assert "switched off" in asyncio.run(runner.run(OFF, con, FakeIB))


def test_spec_reduces_ratios_and_refuses_unqualified_legs():
    combo = {"name": "BWB", "limit": 4.0, "legs": [{"qty": 2, "right": "P", "strike": 100, "expiry": "20270115", "tradingClass": "SPXW"},
                                                    {"qty": -4, "right": "P", "strike": 90, "expiry": "20270115", "tradingClass": "SPXW"}]}
    s = orders.spec_for(combo, "SPX", 3, {("SPXW", "20270115", 100.0, "P"): 1, ("SPXW", "20270115", 90.0, "P"): 2}, "DU1")
    assert [lg.ratio for lg in s.legs] == [1, 2] and s.quantity == 6 and s.limit_price == 2.0
    with pytest.raises(ValueError):
        orders.spec_for(combo, "SPX", 1, {}, "DU1")


def test_routes_need_the_token():
    from trading_hub.app import app
    c = TestClient(app, base_url="http://localhost:8800")
    assert c.post("/api/stage/tickets", json=fly_body()).status_code == 403
    assert c.get("/api/stage/tickets").status_code == 200


def test_orders_go_to_the_tickets_account_and_a_missing_id_fails(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW)
    ib = FakeIB()
    asyncio.run(runner.tick(ib, con, ON))
    assert ib.placed and all(o.account == "DU1234567" for _, o in ib.placed)
    no_id = {**ON, "accounts": {"MGN": "U0000000"}}
    t2 = tickets.create(con, no_id, fly_body(), NOW)
    tickets.confirm(con, no_id, t2["id"], "SPX", True, NOW)
    ib2 = FakeIB()
    asyncio.run(runner.tick(ib2, con, no_id))
    r = tickets.get(con, t2["id"])
    assert r["status"] == "failed" and "no IBKR account ID" in r["result"]["messages"][0] and not ib2.placed


def test_a_ticket_left_mid_staging_is_never_placed_again(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW)
    assert runner._claim(con, t["id"]) and not runner._claim(con, t["id"])
    with pytest.raises(tickets.TicketError):
        tickets.cancel(con, t["id"])
    ib = FakeIB()
    asyncio.run(runner.run(ON, con, lambda: ib, max_loops=1))
    r = tickets.get(con, t["id"])
    assert r["status"] == "failed" and "check TWS" in r["result"]["messages"][0] and not ib.placed


class FailSecondIB(FakeIB):
    """TWS takes the first combo and rejects the second."""
    def placeOrder(self, bag, order):
        if len(self.placed) == 1:
            raise RuntimeError("TWS rejected the order")
        return super().placeOrder(bag, order)


def test_a_partial_placement_says_which_combos_are_already_in_tws(con):
    # Grok's 6 Dec audit: combo 2 failing after combo 1 was placed must not hide combo 1
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW)
    ib = FailSecondIB()
    asyncio.run(runner.tick(ib, con, ON))
    done = tickets.get(con, t["id"])
    msgs = done["result"]["messages"]
    assert done["status"] == "failed" and len(ib.placed) == 1
    assert "STAGED (not transmitted) Put fly" in msgs[0]
    assert any("FAILED Call diagonal" in m for m in msgs)
    assert any("1 of 2 combo(s) above ARE staged in TWS" in m for m in msgs)
    assert done["result"]["staged"] == 1


def test_switching_staging_off_refuses_tickets_in_a_running_process(con):
    # settings are read again every pass: off after start-up still refuses, and the connection stays open
    # (closing it would delete staged, untransmitted orders in TWS)
    seen = iter([ON, OFF])
    ib = FakeIB()
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW)
    con.execute("UPDATE stage_tickets SET status='new' WHERE id=?", (t["id"],))  # held back until pass 2
    con.commit()

    def reload():
        s = next(seen)
        if s is OFF:
            con.execute("UPDATE stage_tickets SET status='confirmed' WHERE id=?", (t["id"],))
            con.commit()
        return s
    assert asyncio.run(runner.run(ON, con, lambda: ib, max_loops=2, reload=reload)) == "stopped"
    done = tickets.get(con, t["id"])
    assert done["status"] == "failed" and "switched off" in done["result"]["messages"][0]
    assert ib.placed == [] and ib.connected
    assert "switched off" in con.execute("SELECT detail FROM stage_heartbeat WHERE id=1").fetchone()[0]


# 16 Dec 2026: Stocks > Ideas sends single-stock / ETF option structures to Stage (SMART, same confirm and process).
def stock_body(**kw):
    legs = [{"qty": 1, "right": "C", "strike": 400, "expiry": "2027-02-19"}, {"qty": -1, "right": "C", "strike": 430, "expiry": "2027-02-19"}]
    b = {"source": "stocks", "symbol": "AVGO", "account": "MGN", "name": "Bull call debit spread AVGO", "strategy": "bull_call",
         "quantity": 1, "combos": [{"name": "Bull Call Debit Spread", "legs": legs, "limit": 7.78}]}
    b.update(kw)
    return b


def test_stock_ticket_rules(con):
    t = tickets.create(con, ON, stock_body(), NOW)
    assert t["source"] == "stocks" and t["combos"][0]["legs"][0]["tradingClass"] == "AVGO" and t["combos"][0]["legs"][0]["expiry"] == "20270219"
    for bad in ({"symbol": "SPX"}, {"symbol": "NDX"}, {"symbol": "AV GO"}, {"symbol": ""}):
        with pytest.raises(tickets.TicketError):
            tickets.create(con, ON, stock_body(**bad), NOW)
    with pytest.raises(tickets.TicketError):  # Index can't send a stock
        tickets.create(con, ON, stock_body(source="index"), NOW)
    wrong = stock_body()
    wrong["combos"][0]["legs"][0]["tradingClass"] = "SPXW"
    with pytest.raises(tickets.TicketError):
        tickets.create(con, ON, wrong, NOW)
    one = stock_body(combos=[{"name": "Short put", "legs": [{"qty": -1, "right": "P", "strike": 300, "expiry": "20270219"}], "limit": 4.1}])
    with pytest.raises(tickets.TicketError, match="credit"):  # a sold option at a debit limit
        tickets.create(con, ON, one, NOW)


def test_stock_spread_stages_on_smart_untransmitted(con):
    t = tickets.create(con, ON, stock_body(quantity=2), NOW)
    tickets.confirm(con, ON, t["id"], "avgo", True, NOW)
    ib = FakeIB()
    asyncio.run(runner.tick(ib, con, ON))
    done = tickets.get(con, t["id"])
    assert done["status"] == "staged", done["result"]
    bag, order = ib.placed[0]
    assert bag.secType == "BAG" and bag.exchange == "SMART" and bag.symbol == "AVGO"
    assert [lg.exchange for lg in bag.comboLegs] == ["SMART", "SMART"] and [lg.action for lg in bag.comboLegs] == ["BUY", "SELL"]
    assert order.transmit is False and order.action == "BUY" and float(order.totalQuantity) == 2 and float(order.lmtPrice) == 7.78
    assert order.account == "DU1234567"


def test_a_one_leg_stock_ticket_is_a_plain_option_order(con):
    b = stock_body(quantity=3, combos=[{"name": "Short put", "legs": [{"qty": -1, "right": "P", "strike": 300, "expiry": "20270219"}], "limit": -4.1}])
    t = tickets.create(con, ON, b, NOW)
    tickets.confirm(con, ON, t["id"], "AVGO", True, NOW)
    ib = FakeIB()
    asyncio.run(runner.tick(ib, con, ON))
    assert tickets.get(con, t["id"])["status"] == "staged"
    opt, order = ib.placed[0]
    assert opt.secType == "OPT" and opt.exchange == "SMART" and opt.conId
    assert order.transmit is False and order.action == "SELL" and float(order.totalQuantity) == 3 and float(order.lmtPrice) == 4.1


def test_stock_legs_are_never_tried_a_day_early():
    ib = FakeIB()
    legs = [{"qty": 1, "right": "C", "strike": 400.0, "expiry": "20270115", "tradingClass": "AVGO"}]  # FakeIB has no "...15" dates
    ids, missing = asyncio.run(runner.qualify(ib, "AVGO", legs))
    assert not ids and missing == ["AVGO 20270115 400C"]


def test_spec_refuses_bad_routes():
    leg = {"qty": 1, "right": "C", "strike": 400, "expiry": "20270219", "tradingClass": "AVGO"}
    with pytest.raises(ValueError):
        orders.spec_for({"name": "x", "limit": 1.0, "legs": [leg]}, "VIX", 1, {("AVGO", "20270219", 400.0, "C"): 5}, "DU1")
    s = orders.spec_for({"name": "x", "limit": 1.0, "legs": [leg]}, "AVGO", 1, {("AVGO", "20270219", 400.0, "C"): 5}, "DU1")
    assert s.exchange == "SMART" and s.single and "not transmitted" in s.summary()
    with pytest.raises(ValueError):
        orders.BagOrderSpec(name="x", symbol="AVGO", legs=s.legs, quantity=1, limit_price=1.0, account="DU1", exchange="CBOE")
