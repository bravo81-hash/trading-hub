"""C10 Stage (J1): tickets from Index, the typed-symbol confirm, and the staging process placing combos untransmitted."""
import asyncio
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from ib_async import OrderStatus, Trade, TradeLogEntry

from trading_hub import tickets
from trading_hub.core import clock, db
from trading_hub.staging import orders, runner

NOW = datetime(2026, 12, 2, 15, 0, tzinfo=clock.ET)
ON = {"staging": {"enabled": True}, "tws": {"port": 7497, "staging_client_id": 77}, "accounts": {"MGN": "DU1234567"}}
OFF = {"staging": {"enabled": False}}
FLAT = {"legs": [], "captured_at": "2026-12-02T14:58:00-05:00"}   # a live IBKR positions read with nothing held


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
        self.trades = []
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

    def managedAccounts(self):
        return ["DU1234567", "DU7654321"]

    def openTrades(self):
        return [t for t in self.trades if t.orderStatus.status not in ("Cancelled", "Inactive")]

    def placeOrder(self, bag, order):
        self.placed.append((bag, order))
        order.orderId = len(self.placed)
        t = Trade(bag, order, OrderStatus(orderId=order.orderId, status=self.answer[0]), [], list(self.answer[1]))
        self.trades.append(t)
        return t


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
    tickets.confirm(con, no_id, t2["id"], "SPX", True, NOW, FLAT)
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
    assert any("1 of 2 combo(s) above ARE staged in TWS" in m for m in msgs)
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

    async def tick(ib_, con_, settings):
        passes.append((tickets.enabled(settings), con.execute("SELECT detail FROM stage_heartbeat").fetchone()[0]))
        n = await real_tick(ib_, con_, settings)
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


def test_silence_from_tws_is_said_plainly_and_a_warning_is_not_a_rejection(con):
    class Quiet(FakeIB):
        answer = ("PendingSubmit", ())
    done = staged(con, Quiet())
    assert done["status"] == "staged" and done["result"]["unconfirmed"] and "did not confirm" in done["result"]["messages"][0]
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
                     ({"legs": [], "captured_at": (NOW - timedelta(minutes=30)).isoformat()}, "30 min old"),
                     ({"legs": [held]}, "leg clash")):            # held under TWS's Thursday date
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
    assert "no time" in tickets.positions_problem(ON, {"legs": []}, "MGN", NOW)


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
