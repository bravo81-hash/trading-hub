"""One rule for how old is too old, one data line that says it, and the last-hour quote refresh (23 Dec 2026)."""
import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_ticket_prices import _body, _chains, _post

from trading_hub import snapshot, state, tickets
from trading_hub.api import index as api
from trading_hub.api import stocks as stocks_api
from trading_hub.app import app
from trading_hub.core import clock
from trading_hub.index import a14, board
from trading_hub.market.store import Store
from trading_hub.risk import inputs
from trading_hub.session import check
from trading_hub.system import dataline, sources, update

ET = clock.ET
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ET)      # a Wednesday, last hour
client = TestClient(app, base_url="http://localhost:8800")


def _min(n):
    return timedelta(minutes=n)


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or NOW))
    api._TRIED.clear()


@pytest.fixture
def tws(monkeypatch):
    t = SimpleNamespace(ib=object(), status=SimpleNamespace(connected=True, last_error=None))
    monkeypatch.setattr(state.get(), "tws", t)
    return t


def _rows(now=NOW):
    return {r["id"]: r for r in dataline.payload(state.get(), now)["rows"]}


# ------------------------------------------------------------------ the rule
@pytest.mark.parametrize(("read", "now", "old"), [
    ((15, 0), (15, 30), False), ((15, 0), (15, 31), True),       # the limit itself is still good
    ((15, 40), (16, 14), True), ((15, 40), (16, 20), False),     # index options trade to 16:15; after it the last quotes stand
    ((9, 0), (15, 0), True)])
def test_quotes_are_old_after_half_an_hour_while_index_options_trade(read, now, old):
    d = datetime(2026, 12, 2, tzinfo=ET)
    got = clock.quote_age(d.replace(hour=read[0], minute=read[1]).isoformat(), d.replace(hour=now[0], minute=now[1]))
    assert got["stale"] is old
    if old:
        assert f"{read[0]:02d}:{read[1]:02d} ET" in got["why"] and got["short"]


def test_last_sessions_quotes_stand_before_the_open_and_not_after_it():
    last = datetime(2026, 12, 1, 15, 50, tzinfo=ET).isoformat()
    assert not clock.quote_age(last, NOW.replace(hour=8))["stale"]
    assert clock.quote_age(last, NOW.replace(hour=9, minute=31))["stale"]
    assert clock.quote_age(None, NOW)["stale"] and clock.quote_age("soon", NOW)["stale"]


def test_check_index_stage_and_the_line_agree_on_the_same_quotes():
    """31-minute-old SPX quotes were stopped by Check, called LIVE by Index and taken by Stage."""
    blob, st = _chains(spx=NOW - _min(31), rut=NOW - _min(5)), state.get()
    st.fresh.ok("index_chain", now=NOW - _min(31))
    assert st.fresh.status("index_chain", NOW)["state"] == "stale"                                 # Check reads this
    rows = board.build(st, "MGN", now=NOW)["rows"]
    by = {s: {r["stale"] for r in rows if r["sym"] == s and r["family"] == "a14"} for s in ("SPX", "RUT")}
    assert by == {"SPX": {True}, "RUT": {False}}
    assert "31 minutes old" in _post(_body(blob), "check").json()["block"] and _post(_body(blob)).status_code == 422
    line = _rows()
    assert line["spx"]["state"] == "old" and line["rut"]["state"] == "ok" and line["spx"]["steps"] == ["index_chain"]


def test_a_ticket_sent_in_time_can_still_be_confirmed_after_the_limit():
    b = _body(_chains(spx=NOW - _min(25)))
    prices = _post(b).json()["prices"]
    later = NOW + _min(10)
    assert "max_min" not in prices and tickets.price_problem(state.get().settings, prices, later) is None
    assert tickets.price_problem(state.get().settings, {**prices, "max_min": clock.QUOTE_MAX_MIN}, later)     # a new one would not go


def test_a_new_snapshot_is_built_when_quotes_turn_old():
    """Nothing is fetched at that moment, so nothing else would tell the cards to stop rating them."""
    st = state.get()
    _chains(spx=NOW - _min(29), rut=NOW - _min(10))
    before = snapshot.key(st, NOW)
    assert snapshot.key(st, NOW + _min(1)) == before
    assert snapshot.key(st, NOW + _min(2)) != before


def test_saved_times_are_read_without_the_quotes_and_from_an_older_hubs_chain():
    store = Store(state.get().con, state.get().lock)
    _chains(spx=NOW, rut=NOW - _min(40))
    assert a14.saved_ts(store) == {"SPX": NOW.isoformat(), "RUT": (NOW - _min(40)).isoformat()}
    store.write("DELETE FROM market_meta WHERE k=?", (a14.SYM_TS_KEY,))
    assert a14.saved_ts(store)["RUT"] == (NOW - _min(40)).isoformat()


# ------------------------------------------------------------------ the line
def test_nothing_read_yet_is_missing_never_ok():
    got = _rows()
    assert not [k for k, r in got.items() if r["state"] == "ok"]
    assert got["tws"]["state"] == "failed" and got["spx"]["state"] == "missing" and got["ideas"]["why"]


def test_the_line_gives_each_thing_its_own_time(tws):
    st = state.get()
    st.fresh.ok("ibkr_positions", now=NOW - _min(2))
    st.fresh.ok("risk_marks", now=NOW - _min(40))
    st.fresh.failed("ibkr_pnl", "TWS said no", now=NOW - _min(1))
    got = _rows()
    assert got["tws"]["state"] == "ok" and got["positions"]["state"] == "ok" and got["positions"]["at"] == (NOW - _min(2)).isoformat()
    assert got["marks"]["state"] == "old" and got["marks"]["steps"] == ["risk"]
    assert got["pnl"]["state"] == "failed" and got["pnl"]["why"] == "TWS said no"


def test_an_export_behind_ibkr_is_named_in_the_line_and_in_the_verdict(tws):
    """29 Dec 2026: Go / no-go stopped every entry on 3 legs still open in ONE, while the line said everything was current (BUG-173)."""
    st, at = state.get(), "2026-12-02T09:10:00-05:00"
    try:
        assert _rows()["one"]["state"] == "missing"
        st.extras["positions"] = {"one": None, "one_error": "No ONE report found"}
        assert _rows()["one"]["state"] == "failed" and _rows()["one"]["why"] == "No ONE report found"
        st.extras["positions"] = {"one": {"file": "x.xlsx", "modified_at": at}}
        assert _rows()["one"]["state"] == "missing"                      # read, not compared yet: never ok
        st.extras["risk_inputs"] = {"trades": [], "behind": {}}
        assert (_rows()["one"]["state"], _rows()["one"]["at"]) == ("ok", at)
        # BUG-182: the time beside a comparison is that of the report it was made from
        early = (datetime.fromisoformat(at) - _min(30)).isoformat()
        st.extras["risk_inputs"] = {"trades": [], "behind": {}, "one_at": early}
        got = _rows()["one"]
        assert (got["state"], got["at"]) == ("missing", early) and got["why"].startswith("a newer report is saved")
        st.extras["risk_inputs"] = {"trades": [], "behind": {"MGN": {"gone": 3}}}
        got = _rows()["one"]
        assert got["state"] == "old" and got["why"] == "MGN: IBKR shows none of 3 option legs in it, and no fill that closed them. The positions may not have been read in full"
        # C28: what he traded today is for after the close, so in the session the row stays green and says so
        todo = [{"account": "MGN", "what": "closed", "name": "A14 Jan", "today": True, "guess": False}, {"account": "SMSF", "what": "opened", "name": "RUT", "today": True, "guess": False}]
        st.extras["risk_inputs"] = {"trades": [], "behind": {}, "record": todo}
        got = _rows()["one"]
        assert (got["state"], got["record"]) == ("ok", 2)
        assert got["why"] == "MGN: closed A14 Jan; SMSF: opened RUT options. The hub already counts what IBKR holds"
        after = _rows(NOW.replace(hour=17))["one"]
        assert after["state"] == "old" and "Record it in ONE and export again" in after["why"]
        st.extras["risk_inputs"]["record"] = [{**todo[0], "today": False}]      # yesterday's: he forgot it
        assert _rows()["one"]["state"] == "old"
    finally:
        st.extras.pop("positions", None)
        st.extras.pop("risk_inputs", None)
    row = {"label": "MGN", "ibkr_gone": 3, "stress": {}, "over": False, "reason": "IBKR shows none of 3 option legs in the ONE report"}
    lim = check.limits({"status": "ok", "accounts": [row]}, "MGN")
    assert lim["state"] == "missing" and check.verdict([lim], "Full size")["why"].startswith("Not known yet: Limits room (IBKR's positions not read in full).")
    guessed = check.limits({"status": "ok", "accounts": [{**row, "ibkr_gone": 0, "stress": {"guessed": 2, "limit": 5}}]}, "MGN")
    assert check.verdict([guessed], "Full size")["why"].startswith("Not known yet: Limits room. ")


def test_go_no_go_and_the_line_take_the_oldest_reading_from_the_same_rows(tws):
    """The card said 12 min, the line 17: the card asked only when either index was last read (BUG-174)."""
    st = state.get()
    _chains(spx=NOW - _min(16), rut=NOW - _min(12))
    st.fresh.ok("index_chain", now=NOW - _min(12))
    for s in ("ibkr_positions", "risk_marks", "ibkr_risk"):
        st.fresh.ok(s, now=NOW - _min(3))
    c = check.connection({"connected": True, "mode": "live"}, st.fresh.all(NOW), True, dataline.readings(st, NOW))
    assert c["asof"] == "Wed 14:44 ET, the oldest reading"
    assert c["state"] == "warn" and "FLY quotes: not fetched yet" in c["sub"] and "SPX" not in c["sub"]      # BUG-182


def test_the_line_says_which_quotes_are_being_read():
    """Reading SPX marked RUT and FLY as "reading…" too, and Fresh data marked none (BUG-175)."""
    async def go():
        async with api._fetch("spx", "vix"):
            return dataline.payload(state.get(), NOW)["reading"], api.fetching()
    assert asyncio.run(go()) == (["spx", "vix"], True)
    assert dataline.payload(state.get(), NOW)["reading"] is None

    async def fails():
        async with api._fetch("fly"):
            raise RuntimeError
    with pytest.raises(RuntimeError):
        asyncio.run(fails())
    assert api.reading() == [] and not api.fetching()


def test_one_unreadable_source_does_not_take_the_line_down(monkeypatch):
    monkeypatch.setattr(dataline, "_ideas", lambda *a: 1 / 0)
    got = _rows()
    assert got["ideas"]["state"] == "missing" and "ZeroDivisionError" in got["ideas"]["why"] and len(got) == 14


def test_vix_on_yesterdays_close_is_old_only_while_the_market_trades(monkeypatch):
    monkeypatch.setattr(board, "vol_now", lambda *a, **k: {"src": "close", "asof": "2026-12-01"})
    assert _rows()["vix"]["state"] == "old" and _rows()["vix"]["close"] == "2026-12-01"
    assert _rows(NOW.replace(hour=8))["vix"]["state"] == "ok"


VOL = {"VIX": 21.3, "VIX3M": 22.9, "VIX9D": 19.8}


@pytest.mark.parametrize(("kind", "read", "now", "said"), [
    ("live", (14, 50), (15, 0), "live"),
    ("live", (14, 0), (14, 45), "read 14:00 ET"),                   # it was live, but not any more
    ("live", (15, 58), (16, 30), "read 15:58 ET"),                  # after the bell nothing is
    ("frozen", (16, 10), (16, 30), "read 16:10 ET"),                # the day's last price stands
    ("delayed", (14, 50), (15, 0), "read 14:50 ET, delayed"),
    (None, (14, 50), (15, 0), "read 14:50 ET"),                     # not said is not live
    ("frozen", (14, 50), (15, 0), None), ("delayed and frozen", (14, 50), (15, 0), None), ("close", (14, 50), (15, 0), None)])
def test_vix_is_live_only_when_tws_says_so_and_a_stored_one_is_not_todays(monkeypatch, kind, read, now, said):
    """BUG-172: any VIX read with the quotes was called live, and yesterday's close or a frozen price could pass as today's."""
    monkeypatch.setattr(board, "_close_pair", lambda *a: (15.0, 20.0, "2026-12-01"))
    at, t = NOW.replace(hour=read[0], minute=read[1]), NOW.replace(hour=now[0], minute=now[1])
    blob = {"symbols": {}, "ts": at.isoformat(), "vol": VOL, "vol_kind": dict.fromkeys(VOL, kind)}
    v = board.vol_now(None, blob, t)
    assert (v["vix"], v["src"], v["said"]) == ((21.3, "live", said) if said else (15.0, "close", None))
    row = dataline._vix(None, None, blob, t)
    if said:
        assert row["live"] is (said == "live")
    else:
        assert row["state"] == "old" and row["why"] == "TWS sent no live VIX, so the gates are on yesterday's close"


def test_a_stored_vix9d_alone_leaves_the_other_two(monkeypatch):
    monkeypatch.setattr(board, "_close_pair", lambda *a: (12.0, 15.0, "2026-12-01"))
    blob = {"ts": NOW.isoformat(), "vol": VOL, "vol_kind": {"VIX": "live", "VIX3M": "live", "VIX9D": "close"}}
    v = board.vol_now(None, blob, NOW)
    assert v["vix"] == 21.3 and v["said"] == "live" and v["front_src"] == "close" and v["front"] == 0.8


def _inputs(priced, n):
    legs = [{"qty": 1, "strike": 100.0 + i, "right": "P", "expiry": "2027-02-19", "root": "SPY", "open_price": 1.0,
             "mark": {"mid": 1.0 if i < priced else None, "iv": .2, "quote": "live" if i < priced else None}} for i in range(n)]
    gone = {**legs[0], "mark": None, "gone": True}                  # IBKR no longer holds it: no price is expected
    return {"source": "x", "trades": [{"id": "MGN:1", "trade_id": 1, "name": "t", "account": "MGN", "underlying": "SPY", "spot": 100.0, "legs": [*legs, gone, gone]}]}


@pytest.mark.parametrize(("priced", "n", "state_"), [(1, 87, "failed"), (0, 1, "failed"), (44, 87, "ok"), (87, 87, "ok"), (0, 0, "ok")])
def test_a_read_that_came_back_mostly_empty_is_not_ok(priced, n, state_):
    """BUG-171: TWS had lost IBKR, 86 of 87 legs had no price and the line still said ok."""
    st = state.get()
    st.fresh.ok("risk_marks", now=NOW - _min(5))
    data = _inputs(priced, n) if n else {"source": "x", "trades": []}
    inputs.set_inputs(st, data)
    row = _rows()["marks"]
    assert row["state"] == state_
    if state_ == "failed":
        assert f"no price for {n - priced} of {n} option legs" in row["why"] and row["at"] == (NOW - _min(5)).isoformat()


def test_the_route_answers():
    d = client.get("/api/system/line").json()
    assert d["live"] is True and d["phase"] == "last_hour" and d["quote_max_min"] == 30 and d["session"] == "2026-12-02"
    assert d["auto"]["timer"] is False and "last hour" in d["auto"]["text"]


def test_a_time_is_never_promised_for_a_timer_that_is_off():
    st = state.get()
    assert sources.payload(st, NOW)["next_auto"] is None and update.payload(st)["next_auto"] is None
    st.settings.setdefault("index", {})["auto"] = {"last_hour": False}
    assert "last hour" not in update.auto_words(st)["text"]
    st.settings["workspaces"] = {"legacy_auto_refresh": True}
    assert sources.payload(st, NOW)["next_auto"] and update.auto_words(st)["timer"] is True


# ------------------------------------------------------------------ the last-hour refresh
@pytest.fixture
def fetches(monkeypatch, tws):
    calls = []

    async def fake(*a, symbols=None, **k):
        calls.append(symbols)
    monkeypatch.setattr(api, "refresh_index_chain", fake)
    return calls


def _tick(now=NOW):
    return asyncio.run(api.quotes_tick(now))


def test_it_reads_only_what_is_old_one_index_at_a_time(fetches):
    _chains(spx=NOW - _min(16), rut=NOW - _min(5))
    assert _tick() == ["SPX"] and fetches == [("SPX",)]
    assert _tick(NOW + _min(11)) == ["SPX", "RUT"]      # the fake saves nothing, so SPX is still old


def test_only_in_the_last_hour_with_tws_and_the_switch_on(fetches, tws):
    assert _tick(NOW.replace(hour=11)) == [] and _tick(NOW.replace(hour=16, minute=5)) == []
    tws.status.connected = False
    assert _tick() == []
    tws.status.connected = True
    st = state.get()
    st.settings.setdefault("index", {})["auto"] = {"last_hour": False}
    assert _tick() == []
    st.settings["index"]["auto"] = {"on": False}        # the older switch turns every chain refresh off
    assert _tick() == [] and fetches == []


def test_it_steps_back_while_tws_reads_something_he_asked_for(fetches, monkeypatch):
    with monkeypatch.context() as m:
        m.setitem(update.status, "running", True)
        assert _tick() == []
    with monkeypatch.context() as m:
        m.setattr(stocks_api, "job_view", lambda: {"state": "running"})
        assert _tick() == []
    assert _tick() == ["SPX", "RUT"]


def test_a_refresh_he_presses_meanwhile_goes_before_the_next_index(monkeypatch, tws):
    order = []

    async def fake(*a, symbols=None, **k):
        async with api._FETCH_LOCK:
            order.append(symbols or "his")
            await asyncio.sleep(0.01)
    monkeypatch.setattr(api, "refresh_index_chain", fake)
    monkeypatch.setattr(api, "_FETCH_LOCK", asyncio.Lock())

    async def go():
        t = asyncio.create_task(api.quotes_tick(NOW))
        await asyncio.sleep(0.005)
        await asyncio.gather(t, api.refresh_index_chain())
    asyncio.run(go())
    assert order == [("SPX",), "his"]                   # RUT waits for the next minute


def test_a_failing_read_is_not_tried_every_minute(monkeypatch, tws):
    tries = []

    async def fake(*a, symbols=None, **k):
        tries.append(symbols[0])
        raise HTTPException(502, "no quotes")
    monkeypatch.setattr(api, "refresh_index_chain", fake)
    assert _tick() == [] and _tick(NOW + _min(1)) == [] and tries == ["SPX", "RUT"]
    _tick(NOW + _min(6))
    assert tries == ["SPX", "RUT"] * 2


# ------------------------------------------------------------------ the lines beside Send
def _lines(body):
    return {x["id"]: x for x in _post(body, "check").json()["lines"]}


def _held(right_qty, strike, expiry, account="MGN", at=NOW):
    state.get().extras["positions"] = {"captured_at": at.isoformat(), "accounts": ["MGN", "SMSF"], "legs": [
        {"account": account, "underlying": "SPX", "tradingClass": "SPXW", "right": "P", "qty": right_qty, "strike": strike, "expiry": expiry}]}


def test_the_lines_say_what_was_checked_and_what_could_not_be():
    b = _body(_chains(spx=NOW - _min(4)))
    got = _lines(b)
    assert got["prices"]["state"] == "ok" and got["clash"]["state"] == "missing" and "not been read" in got["clash"]["text"]
    assert "smsf" not in got and got["verdict"]["state"] in ("ok", "warn", "missing")
    _held(1, 1000.0, "20270115")
    assert _lines(b)["clash"]["state"] == "ok"
    _held(1, 1000.0, "20270115", at=NOW - _min(20))
    assert _lines(b)["clash"]["state"] == "warn" and "20 min old" in _lines(b)["clash"]["text"]


def test_a_clash_shows_before_send_and_only_in_its_own_account():
    b = _body(_chains())
    lg = b["combos"][0]["legs"][0]
    _held(-1, lg["strike"], lg["expiry"])
    c = _post(b, "check").json()
    assert "leg clash" in c["block"] and {x["id"]: x["state"] for x in c["lines"]}["clash"] == "stop"
    assert _post(b).status_code == 422                                     # the same answer the ticket gets
    _held(-1, lg["strike"], lg["expiry"], account="SMSF")
    assert _post(b, "check").json()["block"] is None


def test_the_smsf_line_and_the_verdict_line():
    b = {**_body(_chains()), "account": "SMSF"}
    lg = b["combos"][0]["legs"][0]
    assert _lines(b)["smsf"]["state"] == "ok"
    c = _post({**b, "combos": [{"legs": [{**lg, "right": "C", "qty": -1}, {**lg, "right": "C", "expiry": "20270618"}]}]}, "check").json()
    assert {x["id"]: x["state"] for x in c["lines"]}["smsf"] == "stop" and c["block"]
    w = {"level": "stand_aside", "text": "The hub says Stand aside"}
    from trading_hub import ticket_checks
    assert ticket_checks._verdict(w)["state"] == "warn"                    # his rule: warn, never refuse
    assert ticket_checks._verdict({"level": "unknown", "text": "x"})["state"] == "missing" and ticket_checks._verdict(None)["state"] == "ok"


def test_the_exit_line_is_the_trade_card_the_plan_will_use():
    b = _body(_chains())
    a14 = _lines(b)["exit"]
    assert a14["state"] == "ok" and "+7% of margin" in a14["text"] and "7 days to expiry" in a14["text"] and "A14 card" in a14["text"]
    assert "0.95" in a14["text"]                                          # SPX: the stop only counts in a stressed curve
    assert "short strikes" in _lines({**b, "strategy": "f49"})["exit"]["text"]
    assert _lines({**b, "strategy": "something"})["exit"]["state"] == "missing"
    assert "exit" not in _lines({**b, "closing": True})


def test_a_stock_ticket_says_how_it_will_be_left_too():
    leg = {"qty": -1, "right": "P", "strike": 100.0, "expiry": "20270115"}
    b = lambda key: {"source": "stocks", "symbol": "NVDA", "account": "MGN", "strategy": key, "quantity": 1, "combos": [{"legs": [leg]}]}  # noqa: E731
    assert "50% of the credit" in _lines(b("csp"))["exit"]["text"] and "judgement" in _lines(b("csp"))["exit"]["text"]
    assert {k: _lines(b(k))["exit"]["state"] for k in ("bull_call", "zebra", "diagonal", "bull_put", "itm_diag", "")} == {
        "bull_call": "ok", "zebra": "ok", "diagonal": "ok", "bull_put": "ok", "itm_diag": "info", "": "missing"}


def test_the_check_says_what_one_lot_does_to_the_limits_for_a_trade_and_a_bad_day(monkeypatch):
    from trading_hub.risk import inputs
    leg = lambda q, k, px: {"qty": q, "right": "P", "strike": k, "expiry": "2027-01-15", "open_price": px, "mark": {"mid": px, "iv": 0.2}}  # noqa: E731
    trade = {"id": "1", "name": "x", "account": "MGN", "underlying": "SPX", "spot": 6900.0, "strategy": "TimeEdge", "margin": 5000.0, "one_pnl": 0.0,
             "legs": [leg(1, 6800.0, 90.0), leg(-1, 6700.0, 70.0)]}
    book = {"trades": [trade], "margins": {"MGN": {"nav": 150_000.0, "rate": 1.5, "currency": "AUD"}}}
    monkeypatch.setattr(inputs, "current", lambda st: book)
    b = {**_body(_chains()), "max_loss": -2000.0}
    first, = _post(b, "check").json()["fits"]                              # none set, none being tried: the risk budget is always there
    assert first["key"] == "budget" and first["limit"] == 25 and first["base"][0] < 0 and first["lot"][0] < 0
    state.get().settings.setdefault("risk", {})["limits"] = {"trade": 3, "stress": 10}
    got = {x["key"]: x for x in _post(b, "check").json()["fits"]}
    assert set(got) == {"budget", "trade", "stress"} and got["trade"]["limit"] == 3 and got["trade"]["trial"] is None
    assert -2.0 <= got["trade"]["lot"][0] < 0                              # never more than all it can lose: 2,000 of US$100,000
    assert got["stress"]["why"] is None and len(got["stress"]["base"]) == len(got["stress"]["lot"]) == 2
    trade["spot"] = None                                                   # an open trade without a price: not known, never room
    blind = {x["key"]: x for x in _post(b, "check").json()["fits"]}["stress"]
    assert blind["lot"] is None and blind["why"]
    assert _post({**b, "closing": True}, "check").json()["fits"] == []


def test_the_size_is_measured_against_his_own_caps(monkeypatch):
    from trading_hub.risk import inputs
    leg = lambda q, k, px: {"qty": q, "right": "P", "strike": k, "expiry": "2027-01-15", "open_price": px}  # noqa: E731
    trade = {"account": "MGN", "strategy": "A14", "legs": [leg(1, 100.0, 5.0), leg(-1, 90.0, 2.0)], "one_pnl": 0.0}
    book = {"trades": [trade], "margins": {"MGN": {"nav": 15_000.0, "rate": 1.5, "currency": "AUD"}}}        # US$10,000; at most $300 to lose
    monkeypatch.setattr(inputs, "current", lambda st: book)
    b = _body(_chains())
    assert _post(b, "check").json()["room"] == []                          # no cap set: nothing is measured, and the page says so
    state.get().settings.setdefault("risk", {})["limits"] = {"cap:A14": 7.5, "cap:total": {"MGN": 20}}
    assert _post(b, "check").json()["room"] == [
        {"name": "all A14 trades", "used": 3.0, "cap": 7.5, "waiting": []}, {"name": "all open trades", "used": 3.0, "cap": 20, "waiting": []}]
    trade["legs"][0]["open_price"] = None                                  # one trade without a worst case: not known, never 0
    assert [r["used"] for r in _post(b, "check").json()["room"]] == [None, None]
    assert _post({**b, "closing": True}, "check").json()["room"] == []


def test_a_trade_already_sent_counts_towards_the_caps_before_the_book_shows_it(monkeypatch):
    """23 Dec 2026 (Meta Muse): two trades sent in one session were each checked as if the other weren't there."""
    from trading_hub import tickets
    from trading_hub.risk import inputs
    book = {"trades": [], "margins": {"MGN": {"nav": 10_000.0, "rate": 1.0, "currency": "USD"}, "SMSF": {"nav": 10_000.0, "rate": 1.0, "currency": "USD"}}}
    monkeypatch.setattr(inputs, "current", lambda st: book)
    st = state.get()
    st.settings.setdefault("risk", {})["limits"] = {"cap:A14": 7.5, "cap:total": 20}
    legs = [{"qty": q, "right": "P", "strike": k, "expiry": "20270115", "tradingClass": "SPX"} for q, k in ((1, 6500), (-1, 6495))]
    t = lambda **kw: tickets.create(st.con, st.settings, {"source": "index", "symbol": "SPX", "account": "MGN", "strategy": "f49", "name": "spread", "quantity": 2,  # noqa: E731
                                                          "combos": [{"name": "spread", "legs": legs, "limit": 1.5}], **kw})
    one = t()                                                              # 2 lots at 1.50: at most $300, 3% of the account
    t(account="SMSF", name="other account")
    room = lambda: {r["name"]: (r["used"], r["waiting"]) for r in _post(_body(_chains()), "check").json()["room"]}  # noqa: E731
    assert room() == {"all A14 trades": (0.0, []), "all open trades": (3.0, [one["id"]])}
    book["trades"] = [{"account": "MGN", "underlying": "SPX", "strategy": "F49", "one_pnl": 0.0, "legs": [
        {**lg, "qty": 2 * lg["qty"], "expiry": "2027-01-15", "open_price": px} for lg, px in zip(legs, (5.0, 3.5), strict=True)]}]
    assert room()["all open trades"] == (6.0, [one["id"]])                 # he held 2 already and adds 2: not filled, so both count (BUG-64)
    ib = lambda n, at: st.extras.__setitem__("positions", {"captured_at": at, "legs": [  # noqa: E731
        {**lg, "account": "MGN", "underlying": "SPX", "qty": n * lg["qty"]} for lg in legs]})
    now = clock.now_et()
    st.con.execute("UPDATE stage_tickets SET status='staged', staged=?, result=? WHERE id=?", (now.isoformat(), json.dumps(
        {"orders": ["filled"], "fills": {"at": now.isoformat(), "legs": [[2.0, 2.0]]}}), one["id"]))
    ib(2, (now - timedelta(minutes=1)).isoformat())
    assert room()["all open trades"] == (6.0, [one["id"]])                 # filled after IBKR's positions were read
    ib(4, (now + timedelta(seconds=1)).isoformat())
    assert room()["all open trades"] == (6.0, [one["id"]])                 # IBKR has 4, the book still 2
    for lg in book["trades"][0]["legs"]:
        lg["qty"] *= 2
    assert room()["all open trades"] == (6.0, [])                          # the book has them all: counted once
    # BUG-67: the book may carry ONE's Saturday and IBKR the Thursday of the same monthly; a weekly beside it is another contract
    for lg in book["trades"][0]["legs"]:
        lg["expiry"] = "2027-01-16"
    for lg in st.extras["positions"]["legs"]:
        lg["expiry"] = "20270114"
    assert room()["all open trades"] == (6.0, [])
    for lg in book["trades"][0]["legs"]:
        lg.update(expiry="2027-01-15", root="SPXW")
    assert room()["all open trades"] == (9.0, [one["id"]])
    st.extras.pop("positions")
    st.con.execute("UPDATE stage_tickets SET status='new', result=NULL WHERE id=?", (one["id"],))
    book["trades"] = []
    tickets.cancel(st.con, one["id"])
    assert room()["all open trades"] == (0.0, [])
    naked = t(name="naked", quantity=1, combos=[{"name": "call", "legs": [{**legs[0], "qty": -1, "right": "C"}], "limit": -4.0}])
    assert room()["all open trades"] == (None, [naked["id"]])              # no ceiling: the share isn't known


def test_the_account_and_unreadable_legs_are_named():
    b = _body(_chains())
    assert _lines({**b, "account": "All"})["account"]["state"] == "stop"
    assert _lines({**b, "combos": [{"legs": [{"qty": 1}]}]})["legs"]["state"] == "stop"


def test_nav_is_this_accounts_own_or_missing():
    b = _body(_chains())
    state.get().extras["risk"] = {"per_account": {"SMSF": {"nav": 500_000, "nav_currency": "USD"}}}
    assert _post(b, "check").json()["nav"] is None                         # not the SMSF's, borrowed
    state.get().extras["risk"]["per_account"]["MGN"] = {"nav": 90_000, "nav_currency": "USD"}
    assert _post(b, "check").json()["nav"] == 90_000
