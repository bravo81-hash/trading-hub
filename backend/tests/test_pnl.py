"""C2 part 2: today's P&L (OD method + IBKR check), NAV history, weekly/monthly grid, seeding, Flex."""
import asyncio
import json
import sqlite3
import threading
from datetime import UTC, date, datetime
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import clock, db, security
from trading_hub.pnl import flex, history, today
from trading_hub.positions.service import Aliases

ACCTS = {"MGN": "U1111111", "SMSF": "U2222222"}
alias = Aliases(ACCTS, ["U1111111", "U2222222"])
THU_2PM = datetime(2026, 8, 20, 18, 0, tzinfo=UTC)   # Thu 20 Aug 2026, 14:00 ET (session open)
SAT = datetime(2026, 8, 22, 15, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def no_waits(monkeypatch):
    monkeypatch.setattr(today, "PNL_WAIT_S", 0)
    monkeypatch.setattr(today, "VALUE_WAIT_S", 0)


@pytest.fixture
def st(tmp_path):
    con = db.open_db(tmp_path / "t.db")
    yield history.Store(con, threading.RLock())
    con.close()


def opt(con_id, sym="SPX", cur="USD"):
    return NS(conId=con_id, secType="OPT", symbol=sym, currency=cur, multiplier="100")


def av(acct, tag, value, cur="AUD"):
    return NS(account=acct, tag=tag, value=str(value), currency=cur, modelCode="")


class StubIB:
    """Read calls only. No order method exists on it."""

    def __init__(self, positions, values, singles, fills=(), acct_pnl=None):
        self._pos, self._values, self._singles, self._fills = positions, values, singles, list(fills)
        self._acct = acct_pnl or {}
        self.lines = 0

    def managedAccounts(self):
        return ["U1111111"]

    async def reqPositionsAsync(self):
        return self._pos

    def accountValues(self):
        return self._values

    def reqPnL(self, a, m):
        self.lines += 1
        return self._acct.get(a, NS(dailyPnL=None, unrealizedPnL=None, realizedPnL=None))

    def cancelPnL(self, a, m):
        self.lines -= 1

    def reqPnLSingle(self, a, m, con):
        self.lines += 1
        return self._singles.get((a, con), NS(value=None, dailyPnL=None))

    def cancelPnLSingle(self, a, m, con):
        self.lines -= 1

    async def reqExecutionsAsync(self):
        return []

    def fills(self):
        return self._fills


def fill(con_id, side, shares, price, when, comm=1.0, exec_id="e1"):
    # ib_async gives execution shares as Decimal: the P&L maths must take it (it crashed on a float * Decimal)
    from decimal import Decimal
    return NS(contract=opt(con_id), execution=NS(acctNumber="U1111111", time=when, side=side, shares=Decimal(str(shares)), price=price),
              commissionReport=NS(execId=exec_id, commission=comm))


def seed_close(st, d="2026-08-19"):
    st.w("INSERT INTO contract_values VALUES (?,?,?,?,?,?,?)", [
        (d, "U1111111", 1, "SPX", -5000.0, "USD", "2026-08-19T20:15:00+00:00"),
        (d, "U1111111", 3, "SPX", -200.0, "USD", "2026-08-19T20:15:00+00:00"),   # expires today, no fill
    ], many=True)
    st.w("INSERT INTO account_daily VALUES (?,?,?,?,?,?,?)", (d, "U1111111", 100000.0, 300.0, "AUD", "trading-hub", "x"))


def book():
    positions = [NS(account="U1111111", contract=opt(1), position=-2.0)]
    values = [av("U1111111", "NetLiquidation", 101000), av("U1111111", "$LEDGER-ExchangeRate", 1.5, "USD")]
    singles = {("U1111111", 1): NS(value=-4600.0, dailyPnL=420.0), ("U1111111", 2): NS(value=None, dailyPnL=-30.0),
               ("U1111111", 3): NS(value=None, dailyPnL=200.0)}
    fills = [fill(2, "BOT", 1, 3.0, datetime(2026, 8, 20, 15, 0, tzinfo=UTC), exec_id="a"),   # opened then closed today
             fill(2, "SLD", 1, 2.8, datetime(2026, 8, 20, 16, 0, tzinfo=UTC), exec_id="b")]
    return StubIB(positions, values, singles, fills, {"U1111111": NS(dailyPnL=650.0, unrealizedPnL=1.0, realizedPnL=2.0)})


def test_session_date_rules():
    assert today.session_date(THU_2PM) == "2026-08-20"
    assert today.session_date(SAT) == "2026-08-21"
    assert today.session_date(datetime(2026, 8, 24, 12, 0, tzinfo=UTC)) == "2026-08-21"   # Mon 08:00 ET, pre-open
    assert today.session_date(datetime(2026, 9, 7, 18, 0, tzinfo=UTC)) == "2026-09-04"    # Labor Day


def test_today_by_ticker_od_method_with_ibkr_check(st):
    seed_close(st)
    ib = book()
    res = asyncio.run(today.collect(ib, st, alias, THU_2PM))
    assert ib.lines == 0
    spx = res["accounts"]["MGN"]["by_ticker"]["SPX"]
    # held: (-4600 - -5000) = +400; round trip: -300 + 280 - 2 commission = -22; expired: 0 - (-200) = +200; all x 1.5
    assert spx["daily"] == pytest.approx((400 - 22 + 200) * 1.5)
    assert spx["ibkr"] == pytest.approx(420 - 30 + 200)
    assert spx["open"] == 1 and spx["closed"] == 2
    a = res["accounts"]["MGN"]
    assert a["ibkr_daily"] == 650.0 and a["nav_change"] == pytest.approx(1000.0) and a["prior_date"] == "2026-08-19"
    assert "U1111111" not in json.dumps(res)
    row = st.q("SELECT * FROM account_daily WHERE date='2026-08-20'")[0]
    assert row["nav"] == 101000 and row["ibkr_daily"] == 650.0 and row["source"] == "trading-hub"


def test_no_value_at_last_close_is_missing_not_profit(st):
    seed_close(st)
    ib = book()
    ib._pos.append(NS(account="U1111111", contract=opt(9, "AAPL"), position=1.0))  # held, never valued before
    ib._singles[("U1111111", 9)] = NS(value=800.0, dailyPnL=5.0)
    res = asyncio.run(today.collect(ib, st, alias, THU_2PM))
    aapl = res["accounts"]["MGN"]["by_ticker"]["AAPL"]
    assert aapl["daily"] is None and aapl["missing"] == 1
    assert res["accounts"]["MGN"]["pnl_by_ticker_total"] is None


def test_no_exchange_rate_is_missing_not_one(st):
    seed_close(st)
    ib = book()
    ib._values = [v for v in ib._values if "ExchangeRate" not in v.tag]
    res = asyncio.run(today.collect(ib, st, alias, THU_2PM))
    assert res["accounts"]["MGN"]["by_ticker"]["SPX"]["daily"] is None


def test_weekend_refresh_updates_nav_only(st):
    st.w("INSERT INTO account_daily VALUES (?,?,?,?,?,?,?)", ("2026-08-21", "U1111111", 100500.0, 400.0, "AUD", "trading-hub", "x"))
    ib = book()
    asyncio.run(today.collect(ib, st, alias, SAT))
    row = st.q("SELECT * FROM account_daily WHERE date='2026-08-21'")[0]
    assert row["nav"] == 101000 and row["ibkr_daily"] == 400.0  # IBKR's figure resets overnight: kept
    assert not st.q("SELECT * FROM account_daily WHERE date='2026-08-22'")


def nav_rows(st, rows):
    st.w("INSERT OR REPLACE INTO account_daily VALUES (?,?,?,?,?,?,?)",
         [(d, "U1111111", n, i, "AUD", "trading-hub", "x") for d, n, i in rows], many=True)


def test_weekly_grid_is_nav_change_less_flows(st):
    nav_rows(st, [("2026-08-14", 100000, 10), ("2026-08-17", 101000, 20), ("2026-08-18", 106500, 30),
                  ("2026-08-20", 107000, 40)])  # Wed 19th not captured
    st.w("INSERT INTO cash_flows VALUES ('d1','2026-08-18','U1111111',5000,'deposit')")
    g = history.grid(st, alias, today=date(2026, 8, 24))
    wk = next(w for w in g["weeks"] if w["key"] == "2026-08-17")["acct"]["MGN"]
    assert wk["pnl"] == pytest.approx(1000 + 500 + 500)
    assert wk["flows"] == 5000 and wk["ibkr"] == 90
    assert wk["daily"][2]["since"] == "2026-08-18"
    assert wk["pct"] == pytest.approx(2000 / 100000 * 100)
    notes = next(w for w in g["weeks"] if w["key"] == "2026-08-17")["notes"]
    assert any("Wed 19 Aug not captured" in n for n in notes)
    first = next(w for w in g["weeks"] if w["key"] == "2026-08-10")["acct"]["MGN"]
    assert first["pnl"] is None  # only a first capture
    assert g["months"][0]["key"] == "2026-08" and g["months"][0]["acct"]["MGN"]["pnl"] == pytest.approx(7000 - 5000)
    assert [p["v"] for p in g["nav"]["MGN"]] == [100000, 101000, 106500, 107000]


def test_missing_ibkr_day_makes_check_missing(st):
    nav_rows(st, [("2026-08-17", 100000, 10), ("2026-08-18", 100500, None)])
    g = history.grid(st, alias, today=date(2026, 8, 24))
    assert g["weeks"][0]["acct"]["MGN"]["ibkr"] is None


def test_config_flow_ignored_inside_flex_coverage(st):
    nav_rows(st, [("2026-08-17", 100000, 0), ("2026-08-18", 102000, 0)])
    st.set_meta("flex_last", {"from": "2026-08-01", "to": "2026-08-31"})
    g = history.grid(st, alias, [{"date": "2026-08-18", "account": "U1111111", "amount": 2000}], today=date(2026, 8, 24))
    assert g["weeks"][0]["acct"]["MGN"]["pnl"] == 2000  # Flex covers the date: config flow not applied


def test_seed_tm_then_od_wins(st, tmp_path):
    tm = tmp_path / "nav_history.json"
    tm.write_text(json.dumps([
        {"date": "2026-08-14", "accounts": {"U1111111": 99000}, "currency": "AUD"},
        {"date": "2026-08-16", "accounts": {"U1111111": 99500}, "currency": "AUD"},   # Sunday -> Friday
        {"date": "2026-08-17", "accounts": {"U1111111": 100000}, "daily_pnl_by_account": {"U1111111": 500}},
    ]))
    od = tmp_path / "desk.db"
    c = sqlite3.connect(od)
    c.execute("CREATE TABLE account_daily (date TEXT, account TEXT, nav REAL, daily_pnl REAL, currency TEXT, source TEXT, updated TEXT)")
    c.execute("CREATE TABLE flex_flows (id TEXT PRIMARY KEY, date TEXT, account TEXT, amount REAL, kind TEXT)")
    c.execute("INSERT INTO account_daily VALUES ('2026-08-17','U1111111',100100,480,'AUD','IBKR Flex','x')")
    c.execute("INSERT INTO flex_flows VALUES ('t1','2026-08-17','U1111111',100,'deposit')")
    c.commit()
    c.close()
    assert st.seed_tm(tm) == 2
    assert st.seed_od(od) == 1
    assert st.seed_tm(tm) == 0  # once only
    rows = {r["date"]: r for r in st.q("SELECT * FROM account_daily")}
    assert rows["2026-08-14"]["nav"] == 99500  # weekend capture replaced Friday's
    assert rows["2026-08-17"]["nav"] == 100100 and rows["2026-08-17"]["source"] == "IBKR Flex"
    assert st.q("SELECT amount FROM cash_flows")[0]["amount"] == 100


FLEX_XML = b"""<FlexQueryResponse><FlexStatements><FlexStatement accountId="U1111111" fromDate="20260801" toDate="20260819">
<EquitySummaryInBase><EquitySummaryByReportDateInBase accountId="U1111111" reportDate="20260819" total="100250.5" currency="AUD"/>
<EquitySummaryByReportDateInBase accountId="F9999999" reportDate="20260819" total="1" currency="AUD"/></EquitySummaryInBase>
<CashTransactions><CashTransaction accountId="U1111111" type="Deposits/Withdrawals" amount="1000" fxRateToBase="1" reportDate="20260818" transactionID="77"/></CashTransactions>
<Transfers/></FlexStatement></FlexStatements></FlexQueryResponse>"""


def fake_call(responses):
    import xml.etree.ElementTree as ET
    it = iter(responses)
    return lambda path, token, q: ET.fromstring(next(it))


def test_flex_statement_replaces_capture_and_keeps_it(st):
    nav_rows(st, [("2026-08-19", 100000, 5)])
    settings = {"pnl": {"flex": {"token": "SECRET123456789", "query_id": "42"}}}
    call = fake_call([b"<FlexStatementResponse><Status>Success</Status><ReferenceCode>9</ReferenceCode></FlexStatementResponse>",
                      b"<FlexStatementResponse><ErrorCode>1019</ErrorCode></FlexStatementResponse>", FLEX_XML])
    res = flex.run(st, settings, call, sleep=lambda s: None)
    assert res["ok"]
    row = st.q("SELECT * FROM account_daily WHERE date='2026-08-19'")[0]
    assert row["nav"] == 100250.5 and row["source"] == "IBKR Flex"
    assert st.q("SELECT nav FROM nav_captures")[0]["nav"] == 100000
    assert st.last_close_nav("2026-08-20")["U1111111"]["nav"] == 100000  # today compares capture with capture
    assert st.q("SELECT amount FROM cash_flows")[0]["amount"] == 1000
    assert flex.skip_reason(st, settings, THU_2PM, "2026-08-19").startswith("statements current")


def test_flex_error_never_carries_the_token(st):
    settings = {"pnl": {"flex": {"token": "SECRET123456789", "query_id": "42"}}}

    def boom(path, token, q):
        raise flex.FlexError(f"bad thing with {token}")
    res = flex.run(st, settings, boom)
    assert "SECRET" not in res["error"] and "(token)" in res["error"]
    assert "SECRET" not in json.dumps(flex.info(st, settings))
    assert flex.run(st, {})["error"].startswith("IBKR Flex isn't set up")


def test_api_get_and_token_gates():
    with TestClient(app, base_url="http://localhost:8800") as c:
        body = c.get("/api/pnl").json()
        assert body["today"] is None or isinstance(body["today"], dict)
        assert "weeks" in body["history"] and body["flex"]["configured"] in (True, False)
        assert c.post("/api/pnl/check").status_code in (401, 403)
        assert c.post("/api/pnl/flex").status_code in (401, 403)
        assert c.post("/api/pnl/check", headers={"X-Hub-Token": security.TOKEN}).status_code == 503


def test_closed_contract_is_retired_not_counted_twice(st):
    seed_close(st)
    ib = book()
    ib._pos = []  # everything closed or expired today, nothing open to store
    ib._fills = []
    ib._singles[("U1111111", 1)] = NS(value=None, dailyPnL=100.0)
    first = asyncio.run(today.collect(ib, st, alias, THU_2PM))
    assert first["accounts"]["MGN"]["by_ticker"]["SPX"]["daily"] == pytest.approx((5000 + 200) * 1.5)
    nxt = asyncio.run(today.collect(ib, st, alias, datetime(2026, 8, 21, 18, 0, tzinfo=UTC)))
    assert nxt["marks_since"] == "2026-08-20"
    assert nxt["accounts"]["MGN"]["by_ticker"] == {}


def test_config_flow_with_yaml_date(st, monkeypatch):
    from trading_hub.api import pnl as pnl_api
    fake = NS(settings={"accounts": ACCTS, "pnl": {"cash_flows": [{"date": date(2026, 8, 18), "account": "MGN", "amount": 5}]}})
    assert pnl_api._config_flows(fake) == [{"date": "2026-08-18", "account": "U1111111", "amount": 5}]


def test_capture_stores_daily_audusd_from_ibkr_exchange_rate(st):
    seed_close(st)
    ib = book()
    ib._values = [av("U1111111", "NetLiquidation", 101000, "AUD"), av("U1111111", "ExchangeRate", 1.5, "USD")]
    asyncio.run(today.collect(ib, st, alias, THU_2PM))
    assert st.q("SELECT * FROM fx_daily") == [{"date": "2026-08-20", "pair": "AUDUSD", "close": pytest.approx(1 / 1.5)}]
    ib._values = [v for v in ib._values if "ExchangeRate" not in v.tag]  # no rate: nothing guessed or kept from elsewhere
    st.w("DELETE FROM fx_daily")
    asyncio.run(today.collect(ib, st, alias, THU_2PM))
    assert st.q("SELECT * FROM fx_daily") == []


def _nav(st, *rows):
    st.w("INSERT INTO account_daily VALUES (?,?,?,?,?,?,?)", [(d, a, v, None, "AUD", "trading-hub", "x") for d, a, v in rows], many=True)


def test_calendar_days_deposits_gaps_and_holidays(st):
    _nav(st, ("2026-08-31", "U1111111", 100000.0), ("2026-09-01", "U1111111", 100500.0), ("2026-09-04", "U1111111", 102000.0),
         ("2026-09-08", "U1111111", 101000.0), ("2026-09-08", "U2222222", 50000.0))
    g = history.grid(st, alias, [{"date": "2026-09-04", "account": "U1111111", "amount": 1000}], today=date(2026, 9, 9))
    c = history.calendar(st, alias, g, today=date(2026, 9, 9))
    by = {x["d"]: x["a"] for x in c["days"]}
    assert list(by) == ["2026-08-31", "2026-09-01", "2026-09-04", "2026-09-08"]
    assert by["2026-08-31"]["MGN"]["p"] is None and by["2026-08-31"]["MGN"]["b"] is None       # a first reading is not a zero
    assert by["2026-09-01"]["MGN"] == {"p": 500.0, "n": 100500.0, "b": 100000.0, "f": None, "s": None}
    assert by["2026-09-04"]["MGN"] == {"p": 500.0, "n": 102000.0, "b": 101500.0, "f": 1000.0, "s": "2026-09-01"}   # two sessions missed
    assert by["2026-09-08"]["MGN"]["s"] is None and by["2026-09-08"]["SMSF"]["p"] is None      # Labor Day is no gap
    assert c["closed"] == ["2026-09-07"] and c["currency"] == {"MGN": "AUD", "SMSF": "AUD"}
    assert "U1111111" not in json.dumps(c)
    assert sum(r["MGN"]["p"] or 0 for r in by.values()) == sum(m["acct"]["MGN"]["pnl"] or 0 for m in g["months"])


def test_calendar_index_move_covers_the_same_sessions_as_the_pnl(st):
    st.con.execute("CREATE TABLE IF NOT EXISTS bars_daily (symbol TEXT, date TEXT, c REAL)")
    cols = [r[1] for r in st.con.execute("PRAGMA table_info(bars_daily)")]
    for d, v in (("2026-08-28", 5000.0), ("2026-08-31", 5050.0), ("2026-09-01", 5060.0), ("2026-09-02", 5151.0), ("2026-09-04", 5200.0)):
        row = {"symbol": "^GSPC", "date": d, "c": v, "source": "t", "updated": "x"}
        use = [k for k in row if k in cols]
        st.w(f"INSERT INTO bars_daily ({','.join(use)}) VALUES ({','.join('?' * len(use))})", [row[k] for k in use])
    _nav(st, *[(d, "U1111111", 1.0) for d in ("2026-08-31", "2026-09-02", "2026-09-03", "2026-09-04")])
    c = history.calendar(st, alias, history.grid(st, alias, today=date(2026, 9, 4)), today=date(2026, 9, 4))
    assert [x["spx"] for x in c["days"]] == [pytest.approx(1.0), pytest.approx(2.0), None, None]   # the 2nd covers the uncaptured 1st; the 3rd has no close


def test_calendar_holiday_with_a_net_value_does_not_hide_the_index(st):
    """BUG-136: IBKR's statement has a net value on Labor Day (7 Sep). It keeps its P&L, and Tuesday's index move runs from Friday."""
    st.con.execute("CREATE TABLE IF NOT EXISTS bars_daily (symbol TEXT, date TEXT, c REAL)")
    cols = [r[1] for r in st.con.execute("PRAGMA table_info(bars_daily)")]
    for d, v in (("2026-09-03", 5000.0), ("2026-09-04", 5050.0), ("2026-09-08", 5151.0)):
        row = {"symbol": "^GSPC", "date": d, "c": v, "source": "t", "updated": "x"}
        use = [k for k in row if k in cols]
        st.w(f"INSERT INTO bars_daily ({','.join(use)}) VALUES ({','.join('?' * len(use))})", [row[k] for k in use])
    _nav(st, ("2026-09-04", "U1111111", 100.0), ("2026-09-07", "U1111111", 101.0), ("2026-09-08", "U1111111", 103.0))
    c = history.calendar(st, alias, history.grid(st, alias, today=date(2026, 9, 8)), today=date(2026, 9, 8))
    assert [x["spx"] for x in c["days"]] == [pytest.approx(1.0), None, pytest.approx(2.0)]
    assert [x["a"]["MGN"]["p"] for x in c["days"]] == [None, 1.0, 2.0] and c["closed"] == ["2026-09-07"]


def test_calendar_sets_the_hubs_reading_against_its_own_reading_of_the_day_before(st):
    """The statement marks a day at other prices than the hub read: that gap is no P&L of the next day."""
    _nav(st, ("2026-09-02", "U1111111", 100_000.0), ("2026-09-03", "U1111111", 100_400.0), ("2026-09-04", "U1111111", 100_900.0))
    st.w("UPDATE account_daily SET source=? WHERE date<'2026-09-04'", (history.FLEX,))
    st.w("INSERT INTO nav_captures VALUES ('2026-09-03', 'U1111111', 98000.0)")
    c = lambda: [x["a"]["MGN"]["p"] for x in history.calendar(st, alias, history.grid(st, alias, today=date(2026, 9, 4)), today=date(2026, 9, 4))["days"]]  # noqa: E731
    assert c() == [None, 400.0, 2900.0]
    rec = lambda: history.calendar(st, alias, history.grid(st, alias, today=date(2026, 9, 4)), today=date(2026, 9, 4))["days"][-1]["a"]["MGN"]  # noqa: E731
    assert "x" not in rec()
    st.w("DELETE FROM nav_captures")
    assert rec()["p"] == 500.0 and rec()["x"] == 1                         # nothing of its own to set it against: said, not hidden (BUG-152)
    st.w("UPDATE account_daily SET source=?", (history.FLEX,))
    assert c() == [None, 400.0, 500.0]                                     # once the statement has both days it is statement against statement


def test_calendar_marks_today_while_its_session_runs_and_the_last_statement_day(st):
    st.con.execute("CREATE TABLE IF NOT EXISTS bars_daily (symbol TEXT, date TEXT, c REAL)")
    cols = [r[1] for r in st.con.execute("PRAGMA table_info(bars_daily)")]
    for d, v in (("2026-09-02", 5000.0), ("2026-09-03", 5050.0), ("2026-09-04", 5100.0)):
        row = {"symbol": "^GSPC", "date": d, "c": v, "source": "t", "updated": "x"}
        use = [k for k in row if k in cols]
        st.w(f"INSERT INTO bars_daily ({','.join(use)}) VALUES ({','.join('?' * len(use))})", [row[k] for k in use])
    _nav(st, *[(d, "U1111111", 1.0) for d in ("2026-09-02", "2026-09-03", "2026-09-04")])
    st.set_meta("flex_last", {"to": "2026-09-02"})
    day = date(2026, 9, 4)
    at = lambda h, m=0: history.calendar(st, alias, history.grid(st, alias, today=day), today=day, now=datetime(2026, 9, 4, h, m, tzinfo=clock.ET))  # noqa: E731
    assert at(12)["live"] == "2026-09-04" and at(12)["days"][-1]["spx"] is None and at(12)["statement"] == "2026-09-02"
    assert at(17)["live"] is None and at(17)["days"][-1]["spx"] == pytest.approx(100 * (5100 / 5050 - 1)) and at(17)["days"][-1]["c"] == 5100
    st.con.execute("CREATE TABLE IF NOT EXISTS market_meta (k TEXT PRIMARY KEY, v TEXT)")
    for hour, known in ((15, False), (16, True)):                          # a bar fetched before the close is no close
        st.w("INSERT OR REPLACE INTO market_meta VALUES ('bars_at:^GSPC', ?)", (str(datetime(2026, 9, 4, hour, 5, tzinfo=clock.ET).timestamp()),))
        assert (at(17)["days"][-1]["spx"] is not None) is known


def test_calendar_empty(st):
    assert history.calendar(st, alias, history.grid(st, alias))["days"] == []


def test_ticker_result_of_the_day_is_kept(st):
    seed_close(st)
    asyncio.run(today.collect(book(), st, alias, THU_2PM))
    asyncio.run(today.collect(book(), st, alias, THU_2PM))           # the later reading replaces the first
    assert st.q("SELECT * FROM ticker_daily") == [{"date": "2026-08-20", "account": "U1111111", "symbol": "SPX", "pnl": pytest.approx(867.0)}]
    c = history.calendar(st, alias, history.grid(st, alias, today=date(2026, 8, 20)), today=date(2026, 8, 20))
    assert c["days"][-1]["t"] == {"MGN": [["SPX", pytest.approx(867.0)]]}
    asyncio.run(today.collect(book(), st, alias, SAT))                # a weekend reading may lack the day's fills
    assert len(st.q("SELECT * FROM ticker_daily")) == 1


def test_ticker_result_is_not_kept_against_an_older_close(st):
    seed_close(st, "2026-08-18")
    asyncio.run(today.collect(book(), st, alias, THU_2PM))
    assert st.q("SELECT * FROM ticker_daily") == []


# ------------------------------------------------------------------ BUG-211: orders for both accounts, reported under the advisor's own
def put(con_id, strike):
    return NS(conId=con_id, secType="OPT", symbol="SPX", tradingClass="SPX", lastTradeDateOrContractMonth="20260918", strike=strike, right="P", currency="USD",
              multiplier="100", localSymbol="x", exchange="CBOE", primaryExchange="")


def advisor(st, legs, before, values, day="2026-08-20", copies=()):
    """`legs`: {conId: (strike, side, shares of the whole order, price, commission)}; `before`: {(account, conId): qty}; `values`: {(account, conId): value now}."""
    from trading_hub.positions import flex_export
    contracts = {i: put(i, x[0]) for i, x in legs.items()}
    key = lambda a, i: flex_export._key_text((a, "SPX", "20260918", float(legs[i][0]), "P"))  # noqa: E731
    st.w("INSERT OR REPLACE INTO positions_kv(key, value, updated_at) VALUES ('flex_journal', ?, 'x')",
         (json.dumps({"trade_date": day, "baseline_positions": {key(a, i): q for (a, i), q in before.items() if q}}),))
    when = datetime(2026, 8, 20, 15, 0, tzinfo=UTC)
    f = [NS(contract=contracts[i], execution=NS(acctNumber=acct, time=when, side=side, shares=n, price=px, execId=f"0001.{i}.{acct}.01", orderId=1, permId=2),
            commissionReport=NS(execId="r", commission=comm, currency="USD"))
         for i, (_k, side, total, px, c) in legs.items() for acct, n, comm in [("F1", total, c), *((a, total / 2, c / 2) for a in copies)]]
    f.append(NS(contract=NS(conId=99, secType="BAG", symbol="SPX", currency="USD", multiplier="100"), execution=NS(acctNumber="F1", time=when, side="BOT", shares=2.0, price=-1.0),
                commissionReport=None))
    sign = lambda i: 1 if legs[i][1] == "BOT" else -1  # noqa: E731
    pos = [NS(account=a, contract=contracts[i], position=q, avgCost=0.0) for a in ACCTS.values() for i in legs if (q := before.get((a, i), 0) + sign(i) * legs[i][2] / 2)]
    ib = StubIB(pos, [x for a in ACCTS.values() for x in (av(a, "NetLiquidation", 1000, "USD"), av(a, "ExchangeRate", 1.0, "USD"))],
                {k: NS(value=v, dailyPnL=0.0) for k, v in values.items()}, f)
    ib.managedAccounts = lambda: ["F1", *ACCTS.values()]
    res = asyncio.run(today.collect(ib, st, alias, THU_2PM))
    return {n: res["accounts"][n]["by_ticker"].get("SPX") for n in ACCTS}


OPENED = {11: (5000, "BOT", 2, 50.0, 2.0), 12: (4900, "SLD", 4, 40.0, 4.0), 13: (4800, "BOT", 2, 30.0, 2.0)}      # made-up figures
WORTH = {(a, i): v for a in ACCTS.values() for i, v in ((11, 5010.0), (12, -8020.0), (13, 2990.0))}


@pytest.mark.parametrize("copies", [(), ("U1111111", "U2222222")])
def test_a_trade_opened_for_both_accounts_counts_once_in_each(st, copies):
    seed_close(st)
    got = advisor(st, OPENED, {}, WORTH, copies=copies)
    assert got["SMSF"]["missing"] == 0 and got["SMSF"]["daily"] == pytest.approx(-24)      # -20 in value now, -4 in cash
    assert got["MGN"]["daily"] == pytest.approx(-24 + 5000 + 200)      # with the two that were gone (`seed_close`)


def test_a_trade_closed_for_both_accounts_counts_its_cash(st):
    st.w("INSERT INTO contract_values VALUES (?,?,?,?,?,?,?)", [("2026-08-19", a, 11, "SPX", 5200.0, "USD", "x") for a in ACCTS.values()], many=True)
    legs = {11: (5000, "SLD", 2, 53.0, 2.0)}
    got = advisor(st, legs, {(a, 11): 1 for a in ACCTS.values()}, {})
    assert got["MGN"]["daily"] == got["SMSF"]["daily"] == pytest.approx(5300 - 1 - 5200)      # it said -5,200 before


def test_a_split_that_is_not_certain_is_missing(st):
    st.w("INSERT INTO contract_values VALUES (?,?,?,?,?,?,?)", [("2026-08-19", a, 11, "SPX", 5200.0, "USD", "x") for a in ACCTS.values()], many=True)
    got = advisor(st, {11: (5000, "SLD", 2, 53.0, 2.0)}, {(a, 11): 1 for a in ACCTS.values()}, {}, day="2026-08-19")      # no list of what was held before
    assert got["MGN"]["daily"] is None and got["SMSF"]["daily"] is None and got["MGN"]["missing"] == 1
