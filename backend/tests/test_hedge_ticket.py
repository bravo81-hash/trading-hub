"""C27: a hedge from the Hedge finder or Exposure & hedge on Stage. Futures and shares are one plain order, transmit off; the SMSF stays a cash account."""
import asyncio
from datetime import date, datetime
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient
from test_cash_behind_puts import book
from test_stage import FLAT, NOW as SNOW, ON, FakeIB, con, fixed_clock  # noqa: F401  the fixtures

from trading_hub import hedge_ticket, state, ticket_checks, ticket_prices, tickets
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.review import signals
from trading_hub.risk import exposure, inputs, stress
from trading_hub.staging import orders, runner

client = TestClient(app, base_url="http://localhost:8800")
H = {"X-Hub-Token": security.TOKEN}
MONTH = "202612"        # on 2 Dec 2026 the front future has more than a week left


def body(sym="MES", side=-1, limit=6700.25, n=3, account="MGN", **kw):
    lg = hedge_ticket.leg(sym, side, SNOW.date())
    return {"source": "hedge", "symbol": sym, "account": account, "name": f"Hedge: {sym}", "strategy": "hedge", "quantity": n,
            "combos": [{"name": sym, "legs": [lg], "limit": side * limit}], **kw}


def cash_book(usd):
    return {**book(smsf=usd, cur="USD", rate=1.0), "as_of": SNOW.isoformat()}


class HedgeIB(FakeIB):
    """TWS answering for a future or shares. `month`: the one it says the contract has."""
    month = "20261218"

    async def qualifyContractsAsync(self, c):
        if c.secType == "OPT":
            return await super().qualifyContractsAsync(c)
        c.conId = 555
        c.lastTradeDateOrContractMonth = self.month if c.secType == "FUT" else ""
        return [c]


def staged(con, b, ib=None):  # noqa: F811
    t = tickets.create(con, ON, b, SNOW, FLAT)
    tickets.confirm(con, ON, t["id"], b["symbol"], True, SNOW, FLAT)
    ib = ib or HedgeIB()
    ib.connected = True
    asyncio.run(runner.tick(ib, con, ON))
    return tickets.get(con, t["id"]), ib


@pytest.mark.parametrize("sym,side,px,n,sec,where", [("MES", -1, 6700.25, 3, "FUT", "CME"), ("ES", 1, 6700.5, 1, "FUT", "CME"), ("SPY", -1, 670.12, 150, "STK", "SMART"), ("SH", 1, 36.4, 275, "STK", "SMART")])
def test_futures_and_shares_go_to_tws_as_one_plain_order_untransmitted(con, sym, side, px, n, sec, where):  # noqa: F811
    done, ib = staged(con, body(sym, side, px, n))
    assert done["status"] == "staged", done["result"]
    (c, o), = ib.placed
    assert (c.secType, c.exchange, c.symbol, c.conId) == (sec, where, sym, 555)
    assert o.transmit is False and o.account == "DU1234567" and o.orderType == "LMT"
    assert (o.action, float(o.totalQuantity), float(o.lmtPrice)) == ("BUY" if side > 0 else "SELL", n, px)
    assert "not transmitted" in done["result"]["messages"][0]


def test_another_month_than_the_one_confirmed_is_never_ordered(con):  # noqa: F811
    ib = HedgeIB()
    ib.month = "20270319"
    done, ib = staged(con, body(), ib)
    assert done["status"] == "failed" and not ib.placed


@pytest.mark.parametrize("change,why", [
    ({"symbol": "NQ"}, "only"), ({"symbol": "AAPL"}, "only"), ({"quantity": 51}, "from 1 to 50"), ({"quantity": 0}, "from 1"), ({"closing": True}, "never as a close"),
    ({"limit": 6700.25}, "minus price to sell"), ({"limit": -6700.1}, "steps of 0.25"), ({"limit": 0}, "one order"), ({"expiry": "202703"}, "open the hedge again"),
    ({"sec": "STK"}, "open the hedge again"), ({"sec": None}, "open the hedge again"), ({"qty": -2}, "open the hedge again"), ({"two": True}, "one order")])
def test_what_is_not_one_plain_hedge_is_refused(con, change, why):  # noqa: F811
    b = body()
    c = b["combos"][0]
    for k, v in change.items():
        if k == "limit":
            c["limit"] = v
        elif k in c["legs"][0]:
            c["legs"][0][k] = v
        elif k == "two":
            b["combos"] = [c, {**c, "name": "again"}]
        else:
            b[k] = v
    with pytest.raises(tickets.TicketError, match=why):
        tickets.create(con, ON, b, SNOW, FLAT)


def test_staging_itself_knows_only_these_four_and_never_in_a_combo():
    assert orders.route_for("MES", "FUT") == "CME" and orders.route_for("SH", "STK") == "SMART"
    for sym, sec in (("NQ", "FUT"), ("AAPL", "STK"), ("SPY", "FUT"), ("MES", "STK"), ("SPX", "FUT")):
        with pytest.raises(ValueError, match="can't send"):
            orders.route_for(sym, sec)
    assert {k: (p.sec, p.exchange) for k, p in hedge_ticket.PLAIN.items()} == orders.PLAIN      # staging keeps its own list: they must not drift apart
    legs = [hedge_ticket.leg("SPY", 1, SNOW.date()), {"qty": 1, "right": "P", "strike": 600.0, "expiry": "20270115", "tradingClass": "SPY"}]
    ids = {(lg["tradingClass"], lg["expiry"], float(lg["strike"]), lg["right"]): i + 1 for i, lg in enumerate(legs)}
    with pytest.raises(ValueError, match="on its own"):
        orders.spec_for({"name": "x", "limit": 5.0, "legs": legs}, "SPY", 1, ids, "DU1").validate()


def test_the_smsf_buys_from_cash_that_is_there_and_nothing_else(con):  # noqa: F811
    def why(b, bk, held=FLAT):
        try:
            tickets.create(con, ON, b, SNOW, held, book=bk)
        except tickets.TicketError as e:
            return str(e)
    assert "no futures" in why(body(account="SMSF"), cash_book(1e6))
    assert "short" in why(body("SPY", -1, 670.0, 5, "SMSF"), cash_book(1e6))
    assert "not checked" in why(body("SH", 1, 36.0, 100, "SMSF"), None)
    assert "$3,600" in why(body("SH", 1, 36.0, 100, "SMSF"), cash_book(3000))
    assert why(body("SH", 1, 36.0, 100, "SMSF"), cash_book(4000)) is None
    tid = con.execute("SELECT max(id) FROM stage_tickets").fetchone()[0]
    tickets.confirm(con, ON, tid, "SH", True, SNOW, FLAT, book=cash_book(4000))
    assert "$3,600 for tickets on their way" in why(body("SH", 1, 36.0, 50, "SMSF"), cash_book(4000))      # the same cash is not there twice
    owned = {**FLAT, "legs": [{"account": "SMSF", "underlying": "SPY", "secType": "STK", "qty": 5}]}
    assert why(body("SPY", -1, 670.0, 5, "SMSF"), cash_book(0), owned) is None


def test_the_month_is_the_front_one_until_its_last_week():
    assert [hedge_ticket.quarter(date(*d)) for d in ((2026, 12, 2), (2026, 12, 10), (2026, 12, 11), (2026, 12, 28), (2027, 3, 11), (2027, 3, 12))] == ["202612", "202612", "202703", "202703", "202703", "202706"]


def test_legs_move_to_what_is_listed_or_say_why_not():
    listed = {"2026-12-18": {"cls": "SPY", "strikes": [630.0, 640.0]}, "2027-01-15": {"cls": "SPY", "strikes": [600.0]}}
    leg = lambda k, e="2026-12-18", q=1: {"qty": q, "strike": k, "right": "P", "expiry": e}  # noqa: E731
    legs, moved = hedge_ticket.nearest(listed, [leg(632, "2026-12-17")], SNOW.date())
    assert legs[0]["expiry"] == "2026-12-18" and legs[0]["tradingClass"] == "SPY" and "2026-12-18 used" in moved[0]
    legs, moved = hedge_ticket.on_strikes(listed, legs, 670.0)
    assert legs[0]["strike"] == 630.0 and moved == ["strike 632 is not listed: 630 used"]
    assert hedge_ticket.on_strikes(listed, [leg(640)], 670.0)[1] == []
    for bad, why in (([leg(560)], "no strike near"), ([leg(631), leg(633, q=-1)], "same strike")):
        with pytest.raises(LookupError, match=why):
            hedge_ticket.on_strikes(listed, bad, 670.0)
    with pytest.raises(LookupError, match="within a week"):
        hedge_ticket.nearest(listed, [leg(600, "2027-02-19")], SNOW.date())


@pytest.fixture
def quoted(monkeypatch):
    """A live MES and SH price, as hedge_ticket.read leaves them."""
    st = state.get()
    q = lambda bid, ask, e: {"bid": bid, "ask": ask, "mid": (bid + ask) / 2, "mdt": 1, "source": "tws", "ts": SNOW.isoformat(), "expiry": e}  # noqa: E731
    monkeypatch.setitem(st.extras, "hedge_quotes", {"MES": q(6700.0, 6700.5, MONTH), "SH": q(35.99, 36.01, "")})
    monkeypatch.setattr(ticket_checks, "read_positions", lambda *_: FLAT, raising=False)
    monkeypatch.setattr(inputs, "current", lambda _: {**inputs.validate({"trades": [], "spx": 6700.0, "margins": {a: {"nav": 100_000.0, "rate": 1.0, "currency": "USD", "excess": 50_000.0, "available": 50_000.0} for a in ("MGN", "SMSF")},
                                                                       "held": [{"id": "held:MGN:SPY:STK", "name": "SPY shares", "account": "MGN", "underlying": "SPY", "kind": "STK", "qty": 100, "px": 670.0, "usd": 67_000.0}]}), "as_of": SNOW.isoformat()})
    return st


def check(b):
    return client.post("/api/stage/check", json=b, headers=H).json()


def test_the_check_has_the_live_price_and_no_word_on_entries(quoted):
    c = check(body())
    lines = {x["id"]: x for x in c["lines"]}
    assert c["prices"]["source"] == "tws" and c["prices"]["legs"][0]["mid"] == 6700.25 and not c["prices"]["weak"]
    assert "verdict" not in lines and c["warning"] is None and c["worst"] is None and not c["fits"] and not c["room"]
    assert "$100,504 of the S&P" in lines["size"]["text"] and "A rise of 5% costs about $5,025" in lines["size"]["text"] and "no target or stop" in lines["exit"]["text"]
    assert len(lines) == len(c["lines"])                     # each line once


def test_an_old_or_missing_price_is_said(quoted, monkeypatch):
    assert ticket_prices.look_up(state.get(), body("ES"))["source"] == "none"
    monkeypatch.setitem(quoted.extras["hedge_quotes"]["MES"], "expiry", "202703")       # another month's price is not this one's
    assert ticket_prices.look_up(state.get(), body())["source"] == "none"


def test_the_book_before_and_after_counts_one_future(quoted):
    d = check(body())["impact"]
    j = d["moves"].index(0)
    assert d["lot"]["slope"][j] == pytest.approx(-5 * 6700.25 / 100, abs=0.1) and d["margin"]["usd"] == exposure.MARGIN["MES"]
    sh = check(body("SH", 1, 36.0, 100))["impact"]
    assert sh["lot"]["slope"][j] == pytest.approx(-0.36) and not sh["lot"]["beta_guessed"] and sh["margin"]["usd"] == 36.0


def test_the_smsf_reads_its_own_rule_not_the_index_ones(quoted):
    ls = [x for x in check(body("SH", 1, 36.0, 100, "SMSF"))["lines"] if x["id"] == "smsf"]
    assert len(ls) == 1 and "index call" not in ls[0]["text"]
    assert check(body(account="SMSF"))["block"]


def test_making_a_hedge_ready(monkeypatch):
    assert client.post("/api/stage/hedge", json={}).status_code == 403
    monkeypatch.setattr(inputs, "current", lambda _: {"demo": True, "spx": 6700.0, "as_of": SNOW.isoformat()})
    got = client.post("/api/stage/hedge", json={"source": "hedge", "symbol": "mes", "side": -1}, headers=H).json()
    assert got["legs"] == [{**hedge_ticket.leg("MES", -1, SNOW.date()), "mid": 6700.0}] and got["most"] == 50 and got["moved"] == []
    assert client.post("/api/stage/hedge", json={"source": "hedge", "symbol": "NQ", "side": 1}, headers=H).status_code == 422
    assert client.post("/api/stage/hedge", json={"source": "stocks", "symbol": "SPY", "legs": []}, headers=H).status_code == 422
    assert client.get("/api/stage/tickets").json()["tickets"] == [] or all(t["strategy"] != "hedge" for t in client.get("/api/stage/tickets").json()["tickets"])      # nothing made


def test_no_price_anywhere_is_an_error_never_a_zero(monkeypatch):
    monkeypatch.setattr(hedge_ticket, "_yahoo", lambda *_: None)
    with pytest.raises(LookupError, match="No price for SH"):
        asyncio.run(hedge_ticket.read(NS(extras={}, tws=None, settings={}, lock=state.get().lock, con=state.get().con), "SH", datetime.now(clock.ET)))


def test_the_risk_graph_is_the_same_sum_as_the_stress_book():
    from test_exposure import NOW, data, leg, trade
    d = data(trade("puts", [leg(-2, 6600)]))
    b = stress.Book(d["trades"], NOW, {})
    r = exposure.build(d, NOW)
    assert r["items"][0]["pnl"] == [round(float(v), 0) for v in exposure.at_days(b, 0)[:, 0]]
    j = r["moves"].index(0)
    assert r["items"][0]["later"][j] > 100 and r["items"][0]["pnl"][j] == 0 and r["later_days"] == 30      # sold puts earn time


def test_a_hedge_is_no_signal_in_the_record():
    t = {"id": 1, "source": "index", "symbol": "SPX", "strategy": "hedge", "status": "staged", "created": SNOW.isoformat(), "combos": []}
    assert signals.log_tickets(None, [t, {**t, "source": "hedge", "strategy": "x"}], SNOW) == 0
