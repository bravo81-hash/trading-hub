"""C10 Stage (J1): tickets from Index, the typed-symbol confirm, and the staging process placing combos untransmitted."""
import asyncio
import json
import sqlite3
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from ib_async import OrderStatus, Trade, TradeLogEntry

from trading_hub import tickets
from trading_hub.core import clock, db
from trading_hub.staging import orders, runner

NOW = datetime(2026, 12, 2, 15, 0, tzinfo=clock.ET)
ON = {"staging": {"enabled": True}, "tws": {"port": 7497, "staging_client_id": 77}, "accounts": {"MGN": "DU1234567", "SMSF": "DU2222222"}}
OFF = {"staging": {"enabled": False}}
FLAT = {"legs": [], "accounts": ["MGN", "SMSF", "BORG"], "captured_at": "2026-12-02T14:58:00-05:00"}   # a live IBKR positions read with nothing held


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    """The runner reads the clock itself: keep it on NOW, or tickets made at NOW would have expired."""
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or NOW))
    monkeypatch.setattr(runner, "POLL_S", 0.0)
    monkeypatch.setattr(runner, "SETTLE_S", 0.0)
    monkeypatch.setattr(runner, "ACK_S", 0.2)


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
        tickets.confirm(con, OFF, t["id"], "SPX", True, NOW, FLAT)
    with pytest.raises(tickets.TicketError, match="tick"):
        tickets.confirm(con, ON, t["id"], "SPX", False, NOW, FLAT)
    with pytest.raises(tickets.TicketError, match="type SPX"):
        tickets.confirm(con, ON, t["id"], "spy", True, NOW, FLAT)
    assert tickets.confirm(con, ON, t["id"], " spx ", True, NOW, FLAT)["status"] == "confirmed"
    with pytest.raises(tickets.TicketError):
        tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)  # only once
    assert tickets.cancel(con, t["id"])["status"] == "cancelled"


class FakeIB:
    answer = ("PreSubmitted", ())   # what TWS says about each order: (status, log entries)

    def __init__(self, missing=()):
        self.book, self.done = [], []
        self.placed, self.missing, self.connected, self.ids = [], set(missing), False, {}

    def isConnected(self):
        return self.connected

    async def connectAsync(self, host, port, clientId, timeout):
        assert clientId == 77
        self.connected = True

    async def qualifyContractsAsync(self, c):
        key = (c.tradingClass, c.lastTradeDateOrContractMonth, c.strike, c.right)
        if key in self.missing or c.lastTradeDateOrContractMonth.endswith("15"):  # AM monthly listed on the Thursday
            return []
        c.conId = self.ids.setdefault(key, 1001 + len(self.ids))       # like TWS: one contract, one id
        return [c]

    def managedAccounts(self):
        return ["DU1234567", "DU7654321"]

    def openTrades(self):
        return [t for t in self.book if t.orderStatus.status not in ("Cancelled", "Inactive")]

    def placeOrder(self, bag, order):
        self.placed.append((bag, order))
        order.orderId = len(self.placed)
        t = Trade(bag, order, OrderStatus(orderId=order.orderId, status=self.answer[0]), [], list(self.answer[1]))
        self.book.append(t)
        return t

    def trades(self):
        return self.book

    def fills(self):
        return self.done

    async def reqCurrentTimeAsync(self):
        return NOW

    async def reqOpenOrdersAsync(self):
        return self.openTrades()


def test_runner_stages_confirmed_tickets_untransmitted(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)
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
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)
    ib = FakeIB(missing={("SPX", "20270114", 6725.0, "P")})
    ib.connected = True
    asyncio.run(runner.tick(ib, con, ON))
    r = tickets.get(con, t["id"])
    assert r["status"] == "failed" and "could not find" in r["result"]["messages"][0] and not ib.placed
    t2 = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t2["id"], "SPX", True, NOW, FLAT)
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
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)
    ib = FakeIB()
    ib.connected = True
    asyncio.run(runner.tick(ib, con, ON))
    assert ib.placed and all(o.account == "DU1234567" for _, o in ib.placed)
    no_id = {**ON, "accounts": {"MGN": "U0000000"}}
    t2 = tickets.create(con, no_id, fly_body(), NOW)
    with pytest.raises(tickets.TicketError, match="no IBKR account ID"):     # said at confirm, not only at staging
        tickets.confirm(con, no_id, t2["id"], "SPX", True, NOW, FLAT)
    tickets.confirm(con, ON, t2["id"], "SPX", True, NOW, FLAT)
    ib2 = FakeIB()
    asyncio.run(runner.tick(ib2, con, no_id))
    r = tickets.get(con, t2["id"])
    assert r["status"] == "failed" and "no IBKR account ID" in r["result"]["messages"][0] and not ib2.placed


def test_a_ticket_left_mid_staging_is_never_placed_again(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)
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
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)
    ib = FailSecondIB()
    ib.connected = True
    asyncio.run(runner.tick(ib, con, ON))
    done = tickets.get(con, t["id"])
    msgs = done["result"]["messages"]
    assert done["status"] == "failed" and len(ib.placed) == 1
    assert "STAGED (not transmitted) Put fly" in msgs[0]
    assert any("FAILED Call diagonal" in m for m in msgs)
    assert any("1 of 2 combo(s) above went to TWS" in m for m in msgs)
    assert done["result"]["staged"] == 1


def test_switching_staging_off_refuses_tickets_in_a_running_process(con):
    # settings are read again every pass: off after start-up still refuses, and the connection stays open
    # (closing it would delete staged, untransmitted orders in TWS)
    seen = iter([ON, OFF])
    ib = FakeIB()
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)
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
    tickets.confirm(con, ON, t["id"], "avgo", True, NOW, FLAT)
    ib = FakeIB()
    ib.connected = True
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
    tickets.confirm(con, ON, t["id"], "AVGO", True, NOW, FLAT)
    ib = FakeIB()
    ib.connected = True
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


# 22 Dec 2026: Meta Muse's review of the staging path.
def staged(con, ib, body=None, settings=ON):
    t = tickets.create(con, settings, body or fly_body(), NOW, FLAT)
    tickets.confirm(con, settings, t["id"], t["symbol"], True, NOW, FLAT)
    ib.connected = True
    asyncio.run(runner.tick(ib, con, settings))
    return tickets.get(con, t["id"])


def test_the_real_entry_point_reads_settings_again_every_pass(con, hub_root, monkeypatch):
    # __main__ used to pass settings in, which switched the re-read off: staging.enabled: false did nothing
    from trading_hub.staging import __main__ as entry
    local = hub_root / "settings.local.yaml"
    local.write_text("staging:\n  enabled: true\naccounts:\n  MGN: DU1234567\ntws:\n  port: 7497\n")
    t = tickets.create(con, ON, fly_body(), NOW)
    ib, passes = FakeIB(), []

    async def fake_run(*a, **k):
        assert not a and not k          # the production call passes nothing
        return await runner.run(con=con, ib_factory=lambda: ib, max_loops=4)
    real_tick = runner.tick

    async def tick(ib_, con_, settings, *a):
        passes.append((tickets.enabled(settings), con.execute("SELECT detail FROM stage_heartbeat").fetchone()[0]))
        n = await real_tick(ib_, con_, settings, *a)
        if len(passes) == 1:
            local.write_text("staging:\n  enabled: false\n")
            tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)
        elif len(passes) == 2:
            local.write_text("staging: [broken\n")
        elif len(passes) == 3:
            local.write_text("staging:\n  enabled: true\n")
        return n
    monkeypatch.setattr(runner, "tick", tick)
    monkeypatch.setattr(entry, "run", fake_run)
    assert entry.main() == 0
    assert [p[0] for p in passes] == [True, False, False, True]      # a broken file keeps the last good copy (off)
    assert "switched off" in passes[1][1] and "unreadable" in passes[2][1] and "off" not in passes[3][1]
    assert tickets.get(con, t["id"])["status"] == "failed" and not ib.placed


def test_a_conid_from_the_request_is_never_used(con):
    b = fly_body()
    for lg in b["combos"][0]["legs"] + b["combos"][1]["legs"]:
        lg["conId"] = 999
    ib = FakeIB()
    done = staged(con, ib, b)
    assert done["status"] == "staged" and "conId" not in done["combos"][0]["legs"][0]
    assert all(lg.conId > 1000 for bag, _ in ib.placed for lg in bag.comboLegs)
    with pytest.raises(ValueError, match="conId"):
        orders.spec_for({"name": "x", "limit": 1.0, "legs": [{"qty": 1, "right": "P", "strike": 1, "expiry": "20270115",
                                                               "tradingClass": "SPX", "conId": 5}]}, "SPX", 1, {}, "DU1")


def test_a_weekly_that_does_not_exist_is_never_swapped_for_the_day_before():
    leg = [{"qty": 1, "right": "P", "strike": 6725.0, "expiry": "20270115", "tradingClass": "SPXW"}]  # FakeIB has no "...15"
    ids, missing = asyncio.run(runner.qualify(FakeIB(), "SPX", leg))
    assert not ids and missing == ["SPXW 20270115 6725P"]


def test_a_rejected_order_is_failed_with_the_reason(con):
    class Reject(FakeIB):
        answer = ("Cancelled", (TradeLogEntry(NOW, "Cancelled", "Error 201, reqId 1: Order rejected - margin", 201),))
    ib = Reject()
    done = staged(con, ib)
    assert done["status"] == "failed" and "Order rejected - margin" in done["result"]["messages"][0]
    assert len(ib.placed) == 1 and done["result"]["staged"] == 0      # the second combo was not sent


class Quiet(FakeIB):
    """TWS as it is: it says nothing about an order it holds untransmitted."""
    answer = ("PendingSubmit", ())


def test_silence_about_an_untransmitted_order_is_normal_but_a_tws_that_stops_answering_is_not(con, monkeypatch):
    # 22 Dec 2026: every ticket said "TWS did not confirm it", though all six orders were there and filled
    done = staged(con, Quiet())
    assert done["status"] == "staged" and not done["result"]["unconfirmed"]
    # third review: an answer on the connection doesn't show that the order landed, so nothing may say it did
    assert done["result"]["orders"] == ["sent_unseen", "sent_unseen"]
    assert all(m.startswith("SENT to TWS (not transmitted)") and "don't send it again before you have checked" in m for m in done["result"]["messages"])

    asked = []

    class Hangs(Quiet):
        async def reqCurrentTimeAsync(self):
            asked.append(1)
            await asyncio.sleep(60)
    monkeypatch.setattr(runner, "PING_S", 0.05)
    done = staged(con, Hangs())
    assert done["status"] == "staged" and done["result"]["unconfirmed"]
    assert all("did not confirm" in m for m in done["result"]["messages"]) and len(done["result"]["messages"]) == 2
    assert len(asked) == 1          # one question a ticket, not one a combo


def test_a_warning_is_not_a_rejection():
    warn = TradeLogEntry(NOW, "ValidationError", "Warning 399: held until the open", 399)
    t = Trade(orderStatus=OrderStatus(status="ValidationError", permId=7), log=[warn])
    assert orders.outcome(t) == ("accepted", "Warning 399: held until the open")


def test_a_drop_between_combos_and_sending_only_the_rest(con):
    class Drops(FakeIB):
        def placeOrder(self, bag, order):
            t = super().placeOrder(bag, order)
            self.connected = False
            return t
    ib = Drops()
    done = staged(con, ib)
    assert done["status"] == "failed" and done["result"]["staged"] == 1 and len(ib.placed) == 1
    again = tickets.retry(con, ON, done["id"], NOW, FLAT)
    assert [c["name"] for c in again["combos"]] == ["Call diagonal"] and again["status"] == "new"
    with pytest.raises(tickets.TicketError, match="already sent again"):
        tickets.retry(con, ON, done["id"], NOW, FLAT)


def test_an_order_already_in_tws_is_not_placed_twice(con):
    ib = FakeIB()
    done = staged(con, ib)
    assert [o.orderRef for _, o in ib.placed] == [f"hub-{done['id']}-1", f"hub-{done['id']}-2"]
    con.execute("UPDATE stage_tickets SET status='confirmed' WHERE id=?", (done["id"],))
    asyncio.run(runner.tick(ib, con, ON))
    assert len(ib.placed) == 2 and "not placed again" in tickets.get(con, done["id"])["result"]["messages"][0]


def test_an_account_this_login_does_not_have_is_refused(con):
    s = {**ON, "accounts": {"MGN": "U9999999", "Borg": "DU7654321"}}
    ib = FakeIB()
    done = staged(con, ib, settings=s)
    assert done["status"] == "failed" and "check the login" in done["result"]["messages"][0] and not ib.placed
    ok = staged(con, ib, fly_body(account="Borg"), s)       # the alias match ignores case
    assert ok["status"] == "staged" and ib.placed[0][1].account == "DU7654321"


def test_unknown_accounts_are_refused_and_smsf_cannot_be_dodged(con):
    for a in ("SMSF1", "", "ALL", "MGNN"):
        with pytest.raises(tickets.TicketError):
            tickets.create(con, ON, fly_body(account=a), NOW)
    for a in ("SMSF ", "smsf"):          # normalised, so the SMSF call-diagonal rule fires
        with pytest.raises(tickets.TicketError, match="SMSF"):
            tickets.create(con, ON, fly_body(account=a), NOW)


def test_old_tickets_expire(con):
    later = NOW + timedelta(minutes=61)
    t = tickets.create(con, ON, fly_body(), NOW)
    with pytest.raises(tickets.TicketError, match="out of date"):
        tickets.confirm(con, ON, t["id"], "SPX", True, later, FLAT)
    assert tickets.get(con, t["id"])["status"] == "expired"
    t2 = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t2["id"], "SPX", True, NOW, FLAT)
    tickets.expire(con, ON, NOW + timedelta(minutes=11))      # nobody picked it up: it must not wait for tomorrow
    assert tickets.get(con, t2["id"])["status"] == "expired"


def test_a_double_click_makes_one_ticket(con):
    a, b = (tickets.create(con, ON, fly_body(), NOW) for _ in range(2))
    assert a["id"] == b["id"] and b["duplicate"]
    c = tickets.create(con, ON, fly_body(quantity=3), NOW)
    d = tickets.create(con, ON, fly_body(), NOW + timedelta(minutes=5))
    assert len({a["id"], c["id"], d["id"]}) == 3


def test_confirm_needs_a_live_positions_read_and_checks_the_clash_again(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    held = {"account": "MGN", "tradingClass": "SPX", "underlying": "SPX", "right": "P", "strike": 6725, "expiry": "20270114", "qty": -1}
    for pos, why in ((None, "haven't been read"), ({"legs": [], "source": "Risk book (demo)"}, "Risk book"),
                     ({"legs": [], "accounts": ["SMSF"]}, "no MGN account"),
                     ({"legs": [], "accounts": []}, "which accounts it covers"),
                     ({**FLAT, "captured_at": (NOW - timedelta(minutes=30)).isoformat()}, "30 min old"),
                     ({**FLAT, "captured_at": (NOW + timedelta(minutes=30)).isoformat()}, "in the future"),
                     ({**FLAT, "captured_at": "yesterday"}, "can't be understood"),
                     ({**FLAT, "captured_at": "2026-12-02T14:58:00"}, "can't be understood"),
                     ({**FLAT, "legs": [held]}, "leg clash")):            # held under TWS's Thursday date
        with pytest.raises(tickets.TicketError, match=why):
            tickets.confirm(con, ON, t["id"], "SPX", True, NOW, pos)
    fresh = {"legs": [], "accounts": ["MGN"], "captured_at": (NOW - timedelta(minutes=1)).isoformat()}
    assert tickets.confirm(con, ON, t["id"], "SPX", True, NOW, fresh)["checks"]["status"] == "live"


def test_a_close_is_allowed_only_for_what_you_hold(con):
    held = {**FLAT, "legs": [{"account": "MGN", "tradingClass": "SPX", "underlying": "SPX", "right": "P", "strike": k, "expiry": "20270114", "qty": q}
                     for k, q in ((6725, 2), (6575, -4), (6375, 2))]}
    legs = [{"qty": -q, "right": "P", "strike": k, "expiry": "20270115", "tradingClass": "SPX"} for k, q in ((6725, 1), (6575, -2), (6375, 1))]
    b = fly_body(closing=True, combos=[{"name": "Close", "legs": legs, "limit": -4.0}])
    t = tickets.create(con, ON, b, NOW, held)                     # 2 lots: exactly what is held
    assert t["closing"] and tickets.confirm(con, ON, t["id"], "SPX", True, NOW, held)["status"] == "confirmed"
    with pytest.raises(tickets.TicketError, match="not a close"):
        tickets.create(con, ON, {**b, "quantity": 3}, NOW, held)
    with pytest.raises(tickets.TicketError, match="not a close"):  # the closing flag alone buys nothing
        tickets.create(con, ON, fly_body(closing=True), NOW, held)


def test_modelled_prices_and_non_numbers_are_refused_on_every_route(con):
    with pytest.raises(tickets.TicketError, match="MODELLED"):
        tickets.create(con, ON, fly_body(price_source="MODELLED"), NOW)
    b = fly_body()
    b["combos"][0]["limit"] = float("inf")
    with pytest.raises(tickets.TicketError, match="limit"):
        tickets.create(con, ON, b, NOW)


def test_confirm_route_needs_the_staging_process(con):
    with pytest.raises(tickets.TicketError, match="isn't running"):
        tickets.require_process(con, ON, NOW)
    runner.heartbeat(con, False, 7497, "connect failed")
    with pytest.raises(tickets.TicketError, match="isn't connected"):
        tickets.require_process(con, ON, NOW)
    runner.heartbeat(con, True, 7497, "client 77")
    tickets.require_process(con, ON, NOW)
    s = tickets.status(con, {**ON, "tws": {"port": 7496}}, NOW)
    assert s["mode"] == "paper" and s["port_mismatch"]      # what the process is really on, not what settings say


def test_a_dropped_connection_is_noted_on_staged_tickets_and_a_db_error_does_not_end_the_process(con, monkeypatch):
    ib = FakeIB()
    done = staged(con, ib)
    real, calls = runner.tick, []

    async def tick(*a):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        await real(*a)
        ib.connected = len(calls) != 2
    monkeypatch.setattr(runner, "tick", tick)
    monkeypatch.setattr(runner, "RETRY_S", 0.0)
    assert asyncio.run(runner.run(ON, con, lambda: ib, max_loops=3)) == "stopped" and len(calls) == 3
    assert any("connection dropped" in m for m in tickets.get(con, done["id"])["result"]["messages"])


def test_a_zero_limit_on_one_leg_is_refused(con):
    """22 Dec 2026 (Gemini, PR 122): SELL at 0.00 passed, and a limit that rounds to 0.00 is the same order."""
    for lim in (0, 0.0, -0.004):
        b = fly_body(combos=[{"name": "Short put", "legs": [{"qty": -1, "right": "P", "strike": 6000, "expiry": "20270115",
                                                             "tradingClass": "SPX"}], "limit": lim}])
        with pytest.raises(tickets.TicketError, match="never zero"):
            tickets.create(con, ON, b, NOW, FLAT)


def test_positions_without_a_time_are_not_trusted():
    assert "no time" in tickets.positions_problem(ON, {"legs": [], "accounts": ["MGN"]}, "MGN", NOW)


def test_the_smsf_rules_do_not_block_a_close_of_what_it_holds(con):
    """Closing flips the legs: this one would be a call time spread, which the SMSF may not open on a cash index."""
    legs = [("20270219", 1), ("20270319", -1)]
    held = {**FLAT, "legs": [{"account": "SMSF", "tradingClass": "SPXW", "underlying": "SPX", "right": "C", "strike": 7000,
                              "expiry": e, "qty": q} for e, q in legs]}
    b = fly_body(account="SMSF", combos=[{"name": "Close", "limit": 3.0, "legs": [
        {"qty": -q, "right": "C", "strike": 7000, "expiry": e, "tradingClass": "SPXW"} for e, q in legs]}], quantity=1)
    with pytest.raises(tickets.TicketError, match="SMSF"):
        tickets.create(con, ON, b, NOW, FLAT)                              # opening it stays blocked
    with pytest.raises(tickets.TicketError, match="not a close"):
        tickets.create(con, ON, {**b, "closing": True}, NOW, FLAT)         # and the closing flag alone is no way round
    with pytest.raises(tickets.TicketError, match="SMSF"):
        tickets.create(con, ON, {**b, "closing": True}, NOW, None)         # holdings unknown: the rules still apply
    t = tickets.create(con, ON, {**b, "closing": True}, NOW, held)
    assert tickets.confirm(con, ON, t["id"], "SPX", True, NOW, held)["status"] == "confirmed"


def test_nothing_is_sent_when_tws_lists_no_accounts(con):
    ib = FakeIB()
    ib.managedAccounts = lambda: []
    done = staged(con, ib)
    assert done["status"] == "failed" and not ib.placed and "which accounts" in done["result"]["messages"][0]


def test_a_flapping_connection_leaves_one_note(con, monkeypatch):
    done = staged(con, FakeIB())
    monkeypatch.setattr(runner.clock, "now_et", lambda now=None: datetime.fromisoformat(tickets.get(con, done["id"])["staged"]))
    for _ in range(3):
        runner.note_drop(con)
    assert sum("connection dropped" in m for m in tickets.get(con, done["id"])["result"]["messages"]) == 1


# ------------------------------------------------------------------ 23 Dec 2026: second review, briefs 1 and 2
def _prices(**kw):
    return {"source": "tws", "ts": NOW.isoformat(), "text": "TWS chain", **kw}


def test_sending_the_rest_again_does_not_make_old_limits_new(con):
    ib = FakeIB()
    ib.managedAccounts = lambda: []
    done = staged(con, ib)
    assert done["status"] == "failed"
    with pytest.raises(tickets.TicketError, match="more than 60 minutes ago"):
        tickets.retry(con, ON, done["id"], NOW + timedelta(hours=20), FLAT)
    again = tickets.retry(con, ON, done["id"], NOW + timedelta(minutes=50), FLAT)
    assert again["priced"] == done["created"] != again["created"]
    with pytest.raises(tickets.TicketError, match="out of date"):       # 65 minutes after the limits, 15 after the retry
        tickets.confirm(con, ON, again["id"], "SPX", True, NOW + timedelta(minutes=65), FLAT)


def test_a_close_in_one_combo_does_not_hide_an_opening_in_the_next(con):
    leg = {"right": "P", "strike": 6725, "expiry": "20270115", "tradingClass": "SPX"}
    held = {**FLAT, "legs": [{"account": "MGN", "tradingClass": "SPX", "underlying": "SPX", "right": "P", "strike": 6725, "expiry": "20270114", "qty": 1}]}
    shut, reopen = ({"name": n, "legs": [{**leg, "qty": q}], "limit": lim} for n, q, lim in (("A", -1, -5.0), ("B", 1, 5.0)))
    with pytest.raises(tickets.TicketError, match="not a close"):
        tickets.create(con, ON, fly_body(closing=True, quantity=1, combos=[shut, reopen]), NOW, held)
    with pytest.raises(tickets.TicketError, match="not a close"):       # the same contract closed twice
        tickets.create(con, ON, fly_body(closing=True, quantity=1, combos=[shut, {**shut, "name": "B"}]), NOW, held)
    avoid = {**ON, "index": {"avoid": ["SPX 20270115 P 6725"]}}
    ok = tickets.create(con, avoid, fly_body(closing=True, quantity=1, combos=[shut]), NOW, held)
    assert ok["checks"]["flags"] and "avoid" in ok["checks"]["flags"][0]      # said, but a close is never held up by it


def test_confirm_reads_live_positions_even_with_the_check_switched_off(con):
    off = {**ON, "index": {"check_live": False}}
    t = tickets.create(con, off, fly_body(), NOW)
    with pytest.raises(tickets.TicketError, match="haven't been read"):
        tickets.confirm(con, off, t["id"], "SPX", True, NOW, None)
    held = {"account": "MGN", "tradingClass": "SPX", "underlying": "SPX", "right": "P", "strike": 6725, "expiry": "20270114", "qty": -1}
    with pytest.raises(tickets.TicketError, match="leg clash"):
        tickets.confirm(con, off, t["id"], "SPX", True, NOW, {**FLAT, "legs": [held]})


def test_a_ticket_only_goes_to_the_account_it_was_confirmed_for(con):
    t = tickets.create(con, ON, fly_body(), NOW)
    done = tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)
    assert "DU1234567" not in str(done) + str(tickets.listing(con)) and tickets.frozen_account(con, t["id"]) == "DU1234567"
    ib = FakeIB()
    ib.connected = True
    asyncio.run(runner.tick(ib, con, {**ON, "accounts": {"MGN": "DU7654321"}}))     # swapped after the confirm
    r = tickets.get(con, t["id"])
    assert r["status"] == "failed" and "not the one this ticket was confirmed for" in r["result"]["messages"][0] and not ib.placed


def test_a_paper_account_on_the_live_port_is_refused(con):
    ib = FakeIB()
    done = staged(con, ib, settings={**ON, "tws": {"port": 7496}})
    assert done["status"] == "failed" and "live port" in done["result"]["messages"][0] and not ib.placed
    assert runner.wrong_login("U1", 7496) is None and runner.wrong_login("DU1", 7497) is None and runner.wrong_login("U1", 9999) is None
    assert "paper port" in runner.wrong_login("U1", 7497)


def test_a_limit_under_a_cent_a_unit_is_refused(con):
    legs = [{"qty": -3, "right": "P", "strike": 6000, "expiry": "20270115", "tradingClass": "SPX"}]
    with pytest.raises(tickets.TicketError, match="under a cent"):
        tickets.create(con, ON, fly_body(combos=[{"name": "Short puts", "legs": legs, "limit": -0.01}]), NOW, FLAT)
    ids = {("SPX", "20270115", 6000.0, "P"): 1}
    with pytest.raises(ValueError, match="under a cent"):
        orders.spec_for({"name": "x", "limit": -0.01, "legs": legs}, "SPX", 1, ids, "DU1")
    with pytest.raises(ValueError, match="never zero"):
        orders.spec_for({"name": "x", "limit": 0.0, "legs": legs}, "SPX", 1, ids, "DU1")
    assert orders.spec_for({"name": "x", "limit": -0.03, "legs": legs}, "SPX", 1, ids, "DU1").limit_price == -0.01


def test_switching_staging_off_stops_the_next_ticket_of_the_same_pass(con):
    ids = []
    for n in ("one", "two"):
        t = tickets.create(con, ON, fly_body(name=n), NOW)
        ids.append(tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)["id"])
    ib = FakeIB()
    ib.connected = True
    asyncio.run(runner.tick(ib, con, ON, 7497, lambda: OFF if ib.placed else ON))
    a, b = (tickets.get(con, i) for i in ids)
    assert a["status"] == "staged" and b["status"] == "failed" and "switched off" in b["result"]["messages"][0] and len(ib.placed) == 2


@pytest.mark.parametrize("bad", ["soon", 0, -5, True, float("nan"), None])
def test_a_bad_time_limit_is_said_and_never_stops_the_process(con, bad):
    s = {**ON, "staging": {"enabled": True, "ticket_ttl_min": bad}}
    assert tickets.ttl_min(s)[0] == 60
    ib = FakeIB()
    assert asyncio.run(runner.run(s, con, lambda: ib, max_loops=2)) == "stopped"
    st = tickets.status(con, s)
    assert st["process"]["alive"] and "ticket_ttl_min" in st["process"]["detail"] and "using 60" in st["settings_problem"]


def test_an_unexpected_error_does_not_end_the_process(con, monkeypatch):
    calls = []

    async def tick(*a):
        calls.append(1)
        if len(calls) == 1:
            raise KeyError("oops")
    monkeypatch.setattr(runner, "tick", tick)
    ib = FakeIB()
    assert asyncio.run(runner.run(ON, con, lambda: ib, max_loops=2)) == "stopped" and len(calls) == 2
    assert "last pass failed (KeyError)" in tickets.status(con, ON)["process"]["detail"]


@pytest.mark.parametrize("prices, why", [
    ({"source": "none", "text": "no TWS chain has these legs"}, "no TWS chain"),
    ({"source": "demo", "text": "demo prices"}, "demo prices"),
    ({"source": "tws", "ts": (NOW - timedelta(days=1)).isoformat()}, "these prices are old"),
    ({"source": "tws", "ts": (NOW - timedelta(minutes=75)).isoformat()}, "75 minutes old"),
])
def test_a_new_trade_needs_fresh_quotes_and_a_close_does_not(con, prices, why):
    with pytest.raises(tickets.TicketError, match=why):
        tickets.create(con, ON, fly_body(), NOW, FLAT, prices=prices)
    held = {**FLAT, "legs": [{"account": "MGN", "tradingClass": "SPX", "underlying": "SPX", "right": "P", "strike": 6725, "expiry": "20270114", "qty": 1}]}
    shut = fly_body(closing=True, quantity=1, combos=[{"name": "Close", "limit": -5.0, "legs": [
        {"qty": -1, "right": "P", "strike": 6725, "expiry": "20270115", "tradingClass": "SPX"}]}])
    t = tickets.create(con, ON, shut, NOW, held, prices=prices)
    assert t["prices"] == prices and tickets.confirm(con, ON, t["id"], "SPX", True, NOW, held)["status"] == "confirmed"


def test_prices_that_aged_since_the_ticket_was_made_stop_the_confirm(con):
    t = tickets.create(con, ON, fly_body(), NOW, FLAT, prices=_prices(ts=(NOW - timedelta(minutes=50)).isoformat()))
    later = NOW + timedelta(minutes=15)
    with pytest.raises(tickets.TicketError, match="65 minutes old"):
        tickets.confirm(con, ON, t["id"], "SPX", True, later, {**FLAT, "captured_at": later.isoformat()})


# ------------------------------------------------------------------ 23 Dec 2026: what became of a staged order (BUG-44)
def _fill(ref, sec, con_id, cum, acct="DU1234567"):
    return SimpleNamespace(contract=SimpleNamespace(secType=sec, conId=con_id), execution=SimpleNamespace(orderRef=ref, cumQty=cum, acctNumber=acct))


def _orders(con, ib, tid):
    runner.follow(ib, con)
    return tickets.get(con, tid)["result"].get("orders")


@pytest.fixture
def on_the_day(monkeypatch):
    """`staged` is written with the fixed clock, so the runner's "today" is that day."""
    monkeypatch.setattr(runner.clock, "now_et", lambda now=None: now or NOW)


def test_a_staged_ticket_follows_its_orders_from_waiting_to_filled(con, on_the_day):
    ib = Quiet()
    done = staged(con, ib)          # 2 lots: a 1/-2/1 put fly and a call diagonal
    tid, (a, b) = done["id"], [o.orderRef for _, o in ib.placed]
    short, long = done["result"]["con_ids"][1]
    assert _orders(con, ib, tid) == ["sent_unseen", "sent_unseen"]
    ib.book[0].orderStatus.permId = 9                                                 # TWS names it, but it isn't working
    assert _orders(con, ib, tid) == ["waiting", "sent_unseen"]
    ib.book[0].orderStatus.status, ib.book[0].orderStatus.permId = "Submitted", 9     # he pressed Transmit on the first
    assert _orders(con, ib, tid) == ["working", "sent_unseen"]
    ib.done = [_fill(a, "BAG", 0, 1)]
    assert _orders(con, ib, tid) == ["part", "sent_unseen"]
    ib.done += [_fill(a, "BAG", 0, 2), _fill(b, "OPT", short, 2)]                        # the diagonal: one leg reported so far
    assert _orders(con, ib, tid) == ["filled", "part"]
    ib.done += [_fill(b, "OPT", long, 2)]
    assert _orders(con, ib, tid) == ["filled", "filled"]
    assert not runner.follow(ib, con)                                                 # nothing new: nothing written
    assert len(ib.placed) == 2                                                        # it only read


def test_a_size_changed_in_tws_is_the_size_the_hub_counts(con, on_the_day):
    """BUG-70: a ticket for 1 lot filled at 2 on 23 Dec 2026, and the hub went on counting 1."""
    ib = Quiet()
    t = staged(con, ib)             # 2 lots of a 1/-2/1 put fly and a call diagonal
    tid, (a, b) = t["id"], [o.orderRef for _, o in ib.placed]
    read = lambda: tickets.get(con, tid)["result"]  # noqa: E731
    left = lambda: [lg["left"] for lg in next(r for r in tickets.others(con, ON, t["account"], None, None, True, NOW) if r["id"] == tid)["legs"]]  # noqa: E731
    cost = lambda: next(r for r in tickets.others(con, ON, t["account"], None, None, True, NOW) if r["id"] == tid)["cost"]  # noqa: E731
    runner.follow(ib, con)
    assert "lots" not in read() and left() == [2, 4, 2, 2, 2]
    was = cost()
    ib.placed[0][1].totalQuantity = ib.placed[1][1].totalQuantity = 5        # he raises both before he presses Transmit
    ib.book[0].orderStatus.status = ib.book[1].orderStatus.status = "Submitted"
    runner.follow(ib, con)
    assert read()["lots"] == [5.0, 5.0] and left() == [5, 10, 5, 5, 5] and cost() == pytest.approx(2.5 * was)
    assert "size was changed in TWS" in read()["messages"][-1] and "This ticket was for 2" in read()["messages"][-1]
    ib.done = [_fill(a, "BAG", 0, 2)]                                        # the ticket's own size is not all of it any more
    runner.follow(ib, con)
    assert read()["orders"] == ["part", "working"]
    ib.done = [_fill(a, "BAG", 0, 5)]
    runner.follow(ib, con)
    assert read()["orders"][0] == "filled" and read()["fills"]["legs"][0] == [5.0, 10.0, 5.0]
    n = len(read()["messages"])
    assert not runner.follow(ib, con) and len(read()["messages"]) == n


def test_more_filled_than_the_ticket_said_counts_even_without_the_order(con, on_the_day):
    ib = Quiet()
    t = staged(con, ib)
    a = ib.placed[0][1].orderRef
    ib.book, ib.done = [], [_fill(a, "BAG", 0, 4)]                           # a new connection lists the fills, not the filled order
    runner.follow(ib, con)
    res = tickets.get(con, t["id"])["result"]
    assert res["lots"] == [4.0, 2.0] and res["orders"][0] == "filled" and res["fills"]["legs"][0] == [4.0, 8.0, 4.0]


def test_after_a_restart_todays_fills_still_settle_a_ticket_and_the_rest_stays_as_last_known(con, on_the_day):
    ib = Quiet()
    done = staged(con, ib)
    refs = [o.orderRef for _, o in ib.placed]
    con.execute("UPDATE stage_tickets SET result=? WHERE id=?", (json.dumps({**done["result"], "unconfirmed": True}), done["id"]))
    new = Quiet()                   # a new connection: no trades, only the day's executions
    assert _orders(con, new, done["id"]) == ["sent_unseen", "sent_unseen"] and tickets.get(con, done["id"])["result"]["unconfirmed"]
    new.done = [_fill(r, "BAG", 0, 2) for r in refs]
    assert _orders(con, new, done["id"]) == ["filled", "filled"]
    assert tickets.get(con, done["id"])["result"]["unconfirmed"] is False


def test_an_order_deleted_in_tws_or_lost_with_the_connection_is_not_called_waiting(con, on_the_day):
    ib = Quiet()
    done = staged(con, ib)
    ib.book[0].orderStatus.status = "Cancelled"
    ib.done = [_fill(ib.placed[0][1].orderRef, "BAG", 0, 1)]
    assert _orders(con, ib, done["id"]) == ["part_off", "sent_unseen"]      # one lot filled before he cancelled the rest
    ib.done = []                                                            # a fill once seen is never forgotten
    assert _orders(con, ib, done["id"]) == ["part_off", "sent_unseen"]
    ib.book[1].orderStatus.status = "Cancelled"
    assert _orders(con, ib, done["id"]) == ["part_off", "cancelled"]


def test_a_connection_lost_before_the_first_follow_up_still_marks_the_orders_dropped(con, on_the_day):
    """Gemini, 23 Dec 2026: with nothing written about the orders yet, a drop left a green "staged"."""
    done = staged(con, Quiet())
    runner.note_drop(con)
    assert tickets.get(con, done["id"])["result"]["orders"] == ["dropped", "dropped"]
    bare = {k: v for k, v in done["result"].items() if k != "orders"}       # a ticket staged by the version before this one
    con.execute("UPDATE stage_tickets SET result=? WHERE id=?", (json.dumps(bare), done["id"]))
    runner.note_drop(con)
    assert tickets.get(con, done["id"])["result"]["orders"] == ["dropped", "dropped"]


def test_an_order_or_a_fill_with_our_reference_but_not_our_account_or_contracts_is_ignored(con, on_the_day, caplog):
    ib = Quiet()
    done = staged(con, ib)
    a, b = [o.orderRef for _, o in ib.placed]
    ib.done = [_fill(a, "BAG", 0, 2, acct="DU9999999"), _fill(b, "OPT", 555, 2)]
    ib.book[1].order.account, ib.book[1].orderStatus.status = "DU9999999", "Submitted"
    assert _orders(con, ib, done["id"]) == ["sent_unseen", "sent_unseen"]
    assert a in caplog.text and b in caplog.text and "DU9999999" not in caplog.text
    n = len(caplog.records)
    runner.follow(ib, con)
    assert len(caplog.records) == n             # said once, not every two seconds
    assert "DU" not in json.dumps(tickets.get(con, done["id"]))          # and no account ID on the ticket he sees


# ------------------------------------------------------------------ 23 Dec 2026: third review, one contract is closed once
def _held(*legs, at=None):
    return {**FLAT, "captured_at": at or FLAT["captured_at"], "legs": [
        {"account": "MGN", "tradingClass": "SPX", "underlying": "SPX", "right": "P", "strike": k, "expiry": "20270114", "qty": q} for k, q in legs]}


def _shut(*legs, lots=1, limit=-4.0, name="Close"):
    return fly_body(closing=True, quantity=lots, name=name, combos=[{"name": name, "limit": limit, "legs": [
        {"qty": q, "right": "P", "strike": k, "expiry": "20270115", "tradingClass": "SPX"} for k, q in legs]}])


def _ok(con, t, held, now=NOW):
    return tickets.confirm(con, ON, t["id"], "SPX", True, now, held)


def test_the_same_contract_is_never_closed_twice(con):
    held = _held((6725, 1))
    first = tickets.create(con, ON, _shut((6725, -1)), NOW, held)
    assert tickets.create(con, ON, _shut((6725, -1)), NOW, held)["duplicate"]               # a double click is still one ticket
    with pytest.raises(tickets.TicketError, match=rf"already being closed by ticket #{first['id']} \(not confirmed yet\)"):
        tickets.create(con, ON, _shut((6725, -1), limit=-3.9), NOW, held)
    sneaked = tickets.create(con, ON, _shut((6725, -1), limit=-3.8), NOW, None)             # made while positions weren't read
    _ok(con, first, held)
    with pytest.raises(tickets.TicketError, match="on its way to TWS"):
        _ok(con, sneaked, held)
    tickets.cancel(con, first["id"])
    assert _ok(con, sneaked, held)["status"] == "confirmed"                                 # let go: the contract is free again


def test_two_closes_that_fit_both_go_and_a_third_does_not(con):
    held = _held((6725, 2), (6575, -2))
    for name, k, q, limit in (("A", 6725, -1, -4.0), ("B", 6725, -1, -4.0), ("C", 6575, 1, 3.0)):
        _ok(con, tickets.create(con, ON, _shut((k, q), name=name, limit=limit), NOW, held), held)
    with pytest.raises(tickets.TicketError, match="already being closed"):
        tickets.create(con, ON, _shut((6725, -1), name="D"), NOW, held)
    assert tickets.create(con, ON, _shut((6575, 1), name="E", limit=3.0), NOW, held)["status"] == "new"    # counted by contract, not by ticket
    late = NOW + timedelta(minutes=11)                                                      # never picked up: it expires and lets go
    assert tickets.create(con, ON, _shut((6725, -1), name="F"), late, {**held, "captured_at": late.isoformat()})["status"] == "new"


def test_a_close_already_in_tws_holds_its_contracts_until_the_positions_say_so(con, on_the_day):
    held, ib = _held((6725, 3)), Quiet()
    ib.connected = True
    t = tickets.create(con, ON, _shut((6725, -1), lots=2), NOW, held)
    _ok(con, t, held)
    asyncio.run(runner.tick(ib, con, ON))
    again = lambda name, held, lots=2: tickets.create(con, ON, _shut((6725, -1), lots=lots, name=name), NOW, held)  # noqa: E731
    with pytest.raises(tickets.TicketError, match=r"\(sent to TWS\)"):
        again("B", held)
    ref, con_id = ib.placed[0][1].orderRef, tickets.get(con, t["id"])["result"]["con_ids"][0][0]
    ib.done = [_fill(ref, "OPT", con_id, 1)]
    runner.follow(ib, con)                                      # one of the two sold; TWS's positions were read before that
    with pytest.raises(tickets.TicketError):
        again("B", held)
    after = _held((6725, 2), at=(NOW + timedelta(seconds=30)).isoformat())                  # read after the fill: 2 left, 1 still for sale
    with pytest.raises(tickets.TicketError):
        again("B", after)
    assert tickets.cancel(con, again("C", after, 1)["id"])["status"] == "cancelled"
    ib.book[0].orderStatus.status = "Cancelled"                 # he cancels the rest: only what was not sold is free
    runner.follow(ib, con)
    assert tickets.get(con, t["id"])["result"]["orders"] == ["part_off"]
    with pytest.raises(tickets.TicketError):
        again("B", _held((6725, 3)), 3)                         # the old reading still says 3
    assert again("B", after)["status"] == "new"


def test_an_order_he_deleted_in_tws_can_be_let_go(con, on_the_day):
    """TWS never tells the hub about an order it holds with transmit off, so only he can say it's gone."""
    held, ib = _held((6725, 1)), Quiet()
    ib.connected = True
    t = tickets.create(con, ON, _shut((6725, -1)), NOW, held)
    with pytest.raises(tickets.TicketError, match="nothing to clear"):
        tickets.not_in_tws(con, t["id"], NOW)
    _ok(con, t, held)
    asyncio.run(runner.tick(ib, con, ON))
    with pytest.raises(tickets.TicketError, match="open that ticket and say so"):
        tickets.create(con, ON, _shut((6725, -1), limit=-3.0), NOW, held)
    assert tickets.not_in_tws(con, t["id"], NOW)["result"]["orders"] == ["dropped"]
    assert tickets.create(con, ON, _shut((6725, -1), limit=-3.0), NOW, held)["status"] == "new"


def test_the_part_of_a_failed_close_that_reached_tws_still_counts(con, on_the_day):
    held = _held((6725, 1), (6375, 1))
    ib = FailSecondIB()
    ib.connected = True
    two = _shut((6725, -1))
    two["combos"].append({**_shut((6375, -1))["combos"][0], "name": "Second"})
    t = tickets.create(con, ON, two, NOW, held)
    _ok(con, t, held)
    asyncio.run(runner.tick(ib, con, ON))
    assert tickets.get(con, t["id"])["status"] == "failed"
    with pytest.raises(tickets.TicketError, match="already being closed"):
        tickets.create(con, ON, _shut((6725, -1), name="x"), NOW, held)
    assert [c["name"] for c in tickets.retry(con, ON, t["id"], NOW, held)["combos"]] == ["Second"]


# ------------------------------------------------------------------ 23 Dec 2026: fourth review, a crash in the middle
def _crashed(con, held, ib=None, body=None):
    """A close that was being placed when the process stopped: with `ib`, the order had gone out and only the note was lost."""
    t = tickets.create(con, ON, body or _shut((6725, -1)), NOW, held)
    _ok(con, t, held)
    if ib is not None:
        ib.connected = True
        asyncio.run(runner.tick(ib, con, ON))
    con.execute("UPDATE stage_tickets SET status='staging', staged=NULL, result=NULL WHERE id=?", (t["id"],))
    assert runner.recover(con) == 1
    return t["id"]


def test_a_ticket_cut_off_while_being_placed_still_holds_its_contracts(con, on_the_day):
    """BUG-55 (Meta Muse): the hub said "check TWS", and let the same contract be closed again at the same time."""
    held, ib = _held((6725, 1)), Quiet()
    tid = _crashed(con, held, ib)
    assert tickets.get(con, tid)["status"] == "failed"
    with pytest.raises(tickets.TicketError, match="already being closed"):
        tickets.create(con, ON, _shut((6725, -1), limit=-3.0), NOW, held)
    with pytest.raises(tickets.TicketError, match="check TWS"):
        tickets.retry(con, ON, tid, NOW, held)
    assert _orders(con, ib, tid) == ["sent_unseen"]                         # the same connection still knows the order
    ib.book[0].orderStatus.status = "Submitted"
    assert _orders(con, ib, tid) == ["working"]
    with pytest.raises(tickets.TicketError, match="already being closed"):
        tickets.create(con, ON, _shut((6725, -1), limit=-3.0), NOW, held)


def test_yesterdays_crashed_ticket_does_not_hold_todays_close(con, on_the_day):
    """BUG-66: the restart stamped its own time on it, so an order that ended with its day blocked a close the next one."""
    held = _held((6725, 1))
    tid = _crashed(con, held)
    con.execute("UPDATE stage_tickets SET status='staging', confirmed=? WHERE id=?", ((NOW - timedelta(days=1)).isoformat(), tid))
    runner.recover(con)
    assert tickets.create(con, ON, _shut((6725, -1), limit=-3.0), NOW, held)["status"] == "new"


def test_after_a_crash_he_can_say_it_never_reached_tws(con, on_the_day):
    held = _held((6725, 1))
    tid = _crashed(con, held)
    assert _orders(con, Quiet(), tid) == [None]
    assert tickets.not_in_tws(con, tid, NOW)["result"]["orders"] == ["dropped"]
    assert tickets.create(con, ON, _shut((6725, -1), limit=-3.0), NOW, held)["status"] == "new"


@pytest.mark.parametrize("state, free", [("PendingSubmit", True), ("Submitted", False)])
def test_a_restart_lets_go_of_what_tws_dropped_and_keeps_what_he_transmitted(con, on_the_day, monkeypatch, state, free):
    """A new connection means TWS removed what was not transmitted. An order it still lists as working is no such order,
    and the hub reads that before it places anything new."""
    held, ib = _held((6725, 1)), Quiet()
    tid = _crashed(con, held, ib)
    ib.connected, ib.book[0].orderStatus.status = False, state
    if free:
        ib.book.clear()
    seen = []

    async def tick(*a):
        seen.append(tickets.get(con, tid)["result"]["orders"])
        return 0
    monkeypatch.setattr(runner, "tick", tick)
    asyncio.run(runner.run(ON, con, lambda: ib, max_loops=1))
    assert seen == [["dropped"] if free else ["working"]]
    if free:
        assert tickets.create(con, ON, _shut((6725, -1), limit=-3.0), NOW, held)["status"] == "new"
    else:
        with pytest.raises(tickets.TicketError, match="already being closed"):
            tickets.create(con, ON, _shut((6725, -1), limit=-3.0), NOW, held)


def test_an_order_that_went_out_counts_even_when_reading_the_answer_broke(con, on_the_day, monkeypatch):
    async def broken(trade):
        raise OSError("connection reset")
    monkeypatch.setattr(runner, "_acknowledged", broken)
    held, ib = _held((6725, 1), (6375, 1)), Quiet()
    two = _shut((6725, -1))
    two["combos"].append({**_shut((6375, -1))["combos"][0], "name": "Second"})
    t = tickets.create(con, ON, two, NOW, held)
    _ok(con, t, held)
    ib.connected = True
    asyncio.run(runner.tick(ib, con, ON))
    res = tickets.get(con, t["id"])["result"]
    assert (res["staged"], res["orders"], len(res["con_ids"]), len(ib.placed)) == (1, [None], 1, 1)
    with pytest.raises(tickets.TicketError, match="already being closed"):
        tickets.create(con, ON, _shut((6725, -1), name="x"), NOW, held)
    assert [c["name"] for c in tickets.retry(con, ON, t["id"], NOW, held)["combos"]] == ["Second"]


@pytest.mark.parametrize("change", ["account", "size", "leg", "side", "limit", "tif", "type"])
def test_another_order_under_the_same_name_is_not_taken_for_this_one(con, on_the_day, change):
    """BUG-56 (Meta Muse): ticket numbers start again with a new database, and the name alone was believed."""
    ib = FakeIB()
    done = staged(con, ib)
    old = ib.book[0]
    if change == "account":
        old.order.account = "DU7654321"
    elif change == "size":
        old.order.totalQuantity = 5
    elif change == "limit":
        old.order.lmtPrice = float(old.order.lmtPrice) + 0.5
    elif change == "tif":
        old.order.tif = "GTC"
    elif change == "type":
        old.order.orderType = "MKT"
    elif change == "leg":
        old.contract.comboLegs[0].conId = 42
    else:
        old.contract.comboLegs[0].action = "SELL"
    con.execute("UPDATE stage_tickets SET status='confirmed', confirmed=? WHERE id=?", (NOW.isoformat(), done["id"]))
    asyncio.run(runner.tick(ib, con, ON))
    res = tickets.get(con, done["id"])
    assert res["status"] == "failed" and res["result"]["staged"] == 0 and len(ib.placed) == 2
    assert "a different order called hub-" in res["result"]["messages"][0] and "DU" not in json.dumps(res["result"])


def test_an_order_already_in_tws_keeps_the_state_tws_gives_it(con, on_the_day):
    ib = Quiet()
    done = staged(con, ib)
    ib.book[1].orderStatus.status = "Submitted"
    con.execute("UPDATE stage_tickets SET status='confirmed', confirmed=? WHERE id=?", (NOW.isoformat(), done["id"]))
    asyncio.run(runner.tick(ib, con, ON))
    assert tickets.get(con, done["id"])["result"]["orders"] == ["sent_unseen", "working"] and len(ib.placed) == 2


def test_a_report_that_fails_never_disturbs_staging(con):
    class Broken(FakeIB):
        def fills(self):
            raise RuntimeError("no")
    t = tickets.create(con, ON, fly_body(), NOW)
    tickets.confirm(con, ON, t["id"], "SPX", True, NOW, FLAT)
    ib = Broken()
    assert asyncio.run(runner.run(ON, con, lambda: ib, max_loops=2)) == "stopped"
    assert tickets.get(con, t["id"])["status"] == "staged" and len(ib.placed) == 2
