"""The trade plan (G23): its rules per strategy, where an open trade stands on them, his own numbers, and what a ticket saves."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.risk import inputs, plans
from trading_hub.stocks import roll, trade_stand as TS
from trading_hub.tradeplan import live, odds, rules, service, store

NOW = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)
H = {"X-Hub-Token": security.TOKEN}
client = TestClient(app, base_url="http://localhost:8800")
JAN, JUN = "2027-01-15", "2027-06-18"


def leg(qty, strike, right, expiry, opened, mid=None, iv=0.35, root="XYZ"):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "root": root, "open_price": opened, "mark": {"mid": opened if mid is None else mid, "iv": iv, "quote": "live", "src": "bid/ask mid"}}


SPREAD = [leg(1, 100, "C", JAN, 5.0), leg(-1, 110, "C", JAN, 2.0)]
DIAGONAL = [leg(1, 85, "C", JUN, 20.0), leg(-1, 105, "C", "2026-12-18", 2.0)]
PUT = [leg(-1, 95, "P", JAN, 2.0)]
ZEBRA = [leg(2, 95, "C", JAN, 9.0), leg(-1, 101, "C", JAN, 4.0)]
STRADDLE = [leg(1, 100, "C", JAN, 4.0), leg(1, 100, "P", JAN, 4.0)]


def plan(legs, und="XYZ", strategy=None, **kw):
    return rules.build({"strategy": strategy, "underlying": und, "legs": legs}, parts=kw.pop("parts", None), spot=kw.pop("spot", 100.0), now=NOW, **kw)


def by(p):
    return {r["id"]: r for r in [*p["exits"], *p["manage"]]}


# ------------------------------------------------------------------ the rules
@pytest.mark.parametrize("legs,name,ids", [
    (SPREAD, "bull call spread", {"target", "nostop", "time"}), (DIAGONAL, "call diagonal", {"target", "stop", "roll"}),
    (PUT, "short put", {"target", "strike", "time"}), (ZEBRA, "zebra", {"target", "strike", "time"})])
def test_every_stock_shape_has_a_way_out_in_profit_at_a_loss_and_in_time(legs, name, ids):
    p = plan(legs)
    assert p["basis"] == "card" and p["name"].lower() == name.lower() and ids <= set(by(p))
    assert p["enter"] and all(x["text"] for x in p["enter"])


def test_the_numbers_are_the_cards_own():
    s, d, u = by(plan(SPREAD)), by(plan(DIAGONAL)), by(plan(PUT))
    assert s["target"]["usd"] == pytest.approx(700 * TS.SPREAD_TAKE[0] / 100) and s["nostop"]["usd"] == -300
    assert d["target"]["usd"] == pytest.approx(2000 * TS.CAMPAIGN_TAKE[0] / 100) and d["stop"]["usd"] == pytest.approx(2000 * TS.CAMPAIGN_STOP / 100)
    assert u["target"]["usd"] == pytest.approx(200 * TS.PUT_TAKE / 100) and u["strike"]["price"] == 95
    assert s["time"]["dte"] == TS.TIME_DTE and s["time"]["date"] == "2026-12-24"        # 21 days before is Christmas Day
    assert d["roll"]["start"] <= d["roll"]["date"] < "2026-12-18"


def test_an_index_card_follows_risk_trade_plans_and_his_numbers_there():
    a14 = [leg(q, k, "P", JAN, o, root="SPX") for q, k, o in ((1, 5900, 60.0), (-2, 5800, 45.0), (1, 5600, 32.0))]
    p = plan(a14, "SPX", "a14", spot=6200.0, margin=2000.0)
    c = plans.CARDS["A14"]
    assert p["name"] == "A14" and by(p)["target"]["usd"] == pytest.approx(20 * c["tp"]) and by(p)["target"]["tag"] == rules.TESTED
    assert any(r["hard"] for r in p["exits"]) and by(p)["time"]["date"] < JAN
    mine = by(plan(a14, "SPX", "a14", spot=6200.0, margin=2000.0, own={"target_pct": 12}))["target"]
    assert mine["usd"] == 240 and mine["tag"] == rules.YOURS
    assert by(plan(a14, "SPX", "a14", spot=6200.0))["target"]["usd"] is None             # no margin: no dollar amount is made up


@pytest.mark.parametrize("card", [k for k in plans.CARDS])
def test_no_index_card_is_left_without_a_way_out(card):
    p = plan([leg(1, 6000, "P", JAN, 60.0, root="SPX"), leg(-1, 5900, "P", JAN, 40.0, root="SPX")], "SPX", card, spot=6200.0, margin=2000.0)
    assert p["basis"] == "card" and any(r["kind"] == "target" for r in p["exits"]) == ("tp" in plans.CARDS[card]) and any(r["kind"] in ("stop", "close", "none") for r in p["exits"])


def test_a_shape_without_a_rule_gets_a_guide_that_says_so():
    p = plan(STRADDLE)
    assert p["basis"] == "general" and {r["tag"] for r in p["exits"]} == {rules.GENERAL} and p["auto"]["time_dte"] == rules.GEN_DTE
    v = rules.general_values(None, None, -400, 30)                                       # a credit with no cap on its loss
    assert v == {"target_usd": 200, "stop_usd": 800, "time_dte": 10}


def test_his_own_numbers_win_and_are_marked_his():
    r = by(plan(SPREAD, own={"target_usd": 500, "stop_usd": 150, "time_dte": 10}))
    assert (r["target"]["usd"], r["stop"]["usd"], r["time"]["dte"]) == (500, -150, 10) and "nostop" not in r
    assert {r[k]["tag"] for k in ("target", "stop", "time")} == {rules.YOURS}


def test_earnings_dividends_and_a_missing_date_are_on_the_plan():
    p = plan(DIAGONAL, events={"earnings": "2026-12-10", "dividend": {"date": "2026-12-14"}})
    e, d = by(p)["earnings"], by(p)["dividend"]
    assert e["date"] == "2026-12-09" and e["hard"] and d["date"] == "2026-12-11" and d["event"] == "2026-12-14"      # the Friday before
    assert [m["date"] for m in p["marks"]] == sorted(m["date"] for m in p["marks"])
    assert "unknown" in by(plan(SPREAD, events={"earnings_unknown": True}))["earnings"]["title"]
    assert "earnings" not in by(plan(SPREAD, events={"earnings": "2027-03-01"}))        # after it expires


def test_a_date_on_a_holiday_moves_to_the_session_before():
    p = by(plan(SPREAD, own={"time_dte": 21}))["time"]
    assert p["date"] == "2026-12-24"                                                     # 25 Dec is shut
    assert by(plan(SPREAD, own={"time_dte": 1}))["time"]["title"] == "Time is up at 1 day to expiry"


# ------------------------------------------------------------------ where it stands
def trade(legs, tid="MGN#1", **kw):
    t = {"id": tid, "name": "XYZ", "account": "MGN", "underlying": "XYZ", "strategy": None, "spot": 100.0, "margin": 1000.0, "one_pnl": 0.0, "opened": "2026-11-20", "legs": legs, **kw}
    t["opened"] = f"{t['opened']}T15:30:00-05:00"
    return inputs.validate({"trades": [t]})["trades"][0]


def stand(t, close=100.0):
    return TS.stand(t, {"close": close, "date": "2026-11-30", "kind": "close"}, NOW, NOW)


def standing(t, status=None, line=None, **kw):
    p = plan(t["legs"], own=t.get("own_plan"), line=line, held=True, **kw)
    live.stock(p, stand(t), status, line, NOW)
    return p


def test_a_reached_target_is_today_and_says_what_it_is():
    t = trade([leg(1, 100, "C", JAN, 5.0, 9.0), leg(-1, 110, "C", JAN, 2.0, 2.0)])
    p = standing(t)
    assert by(p)["target"]["state"] == "fired" and by(p)["target"]["near"] == 1.0
    assert live.coming(p) == {"date": "2026-12-01", "days": 0, "label": "Take profit", "kind": "target"}


def test_near_grows_with_the_pnl_and_a_missing_price_is_missing():
    p = standing(trade([leg(1, 100, "C", JAN, 5.0, 8.0), leg(-1, 110, "C", JAN, 2.0, 2.0)]))
    assert by(p)["target"]["state"] == "soon" and by(p)["target"]["near"] == pytest.approx(300 / 350, abs=.001)
    legs = [leg(1, 100, "C", JAN, 5.0), {**leg(-1, 110, "C", JAN, 2.0), "mark": {"mid": None, "iv": None}}]
    r = by(standing(trade(legs)))["target"]
    assert r["state"] == "missing" and r["near"] is None


def test_the_next_date_is_the_first_one_ahead():
    n = live.coming(standing(trade(DIAGONAL)))
    assert n["label"] == "Roll by" and n["days"] > 0


def test_the_stocks_exit_line_counts_on_its_trades():
    line = {"line": 97.0, "line_basis": "close below its 50-day", "hard": 90.0, "short": False, "close": 96.0, "label": "below"}
    r = by(standing(trade(SPREAD), "act", line))["chart"]
    assert r["state"] == "fired" and r["price"] == 97


# ------------------------------------------------------------------ his own numbers where the hub decides
def test_his_stop_closes_the_trade_on_manage():
    legs = [leg(1, 100, "C", JAN, 5.0, 4.0), leg(-1, 110, "C", JAN, 2.0, 2.0)]
    t = trade(legs)
    assert roll.advise("call_spread", stand(t), None, [])["action"] == "hold"
    t["own_plan"] = {"stop_usd": 80}
    s = stand(t)
    assert {c["id"]: c["state"] for c in s["checks"]}["stop"] == "fired" and s["own"]
    assert roll.advise("call_spread", s, None, [])["action"] == "close"


def test_a_shape_without_rules_is_checked_once_it_has_his():
    t = trade(STRADDLE)
    assert stand(t)["checks"][0]["id"] == "shape"
    t["own_plan"] = {"target_usd": 400, "stop_usd": 400, "time_dte": 21}
    assert {c["id"] for c in stand(t)["checks"]} == {"profit", "stop", "time"} and roll.advise("other", stand(t), None, [])["action"] == "hold"


def test_a_diagonals_campaign_rule_keeps_the_side_he_did_not_set():
    t = trade([leg(1, 85, "C", JUN, 20.0, 12.0), leg(-1, 105, "C", JAN, 2.0, 2.0)], own_plan={"target_usd": 900})
    c = {x["id"]: x for x in stand(t)["checks"]}
    assert c["campaign"]["state"] == "fired" and "stop" in c["campaign"]["text"] and c["profit"]["state"] == "ok"


# ------------------------------------------------------------------ odds
def test_the_odds_add_up_and_a_nearer_target_is_reached_more_often():
    from trading_hub.modeler import figures as F
    part = F.held_part(trade(SPREAD), NOW)[0]
    far, close = (odds.simulate([part], plan(SPREAD, own={"target_usd": x, "stop_usd": 200}, parts=[part]), 100.0, .35, NOW) for x in (500, 100))
    for o in (far, close):
        assert o["target"] + o["stop"] + o["time_win"] + o["time_loss"] == pytest.approx(1)
    assert close["target"] > far["target"] + .2 and close["days"] < far["days"]
    assert odds.simulate(None, plan(SPREAD), 100.0, .35, NOW) is None


# ------------------------------------------------------------------ saved with the ticket
@pytest.fixture
def st():
    s = state.get()
    s.con.execute("DELETE FROM trade_plans")
    s.con.execute("DELETE FROM risk_trade_plans")
    s.con.commit()
    yield s
    s.con.execute("DELETE FROM trade_plans")
    s.con.execute("DELETE FROM risk_trade_plans")
    s.con.commit()


def add(st, legs, **kw):
    return store.Store(st.con, st.lock).add(**{"account": "MGN", "symbol": "XYZ", "name": "XYZ", "plan": {"exits": []}, "legs": legs, "own": {"stop_usd": 200}, "why": " above support ", "now": NOW, **kw})


def test_a_plan_joins_the_trade_it_became_once(st):
    add(st, SPREAD, ticket_id=7)
    t = trade([{**x, "qty": 2 * x["qty"]} for x in SPREAD], opened="2026-12-01")         # filled with two lots
    other = trade(PUT, tid="MGN#2", opened="2026-12-01")
    data = {"trades": [t, other]}
    store.attach(st, data, NOW)
    assert t["own_plan"] == {"stop_usd": 200} and "own_plan" not in other
    row = store.Store(st.con, st.lock).of_trade(plans.trade_key(t))
    assert row["ticket_id"] == 7 and row["why"] == "above support" and store.Store(st.con, st.lock).link(data["trades"], NOW) == []


@pytest.mark.parametrize("kw", [{"opened": "2026-11-20"}, {"account": "SMSF"}])
def test_an_older_trade_or_another_account_is_not_it(st, kw):
    add(st, SPREAD)
    t = trade(SPREAD, **{"opened": "2026-12-01", **kw})
    store.attach(st, {"trades": [t]}, NOW)
    assert "own_plan" not in t


def test_the_demo_book_never_takes_a_real_plan(st):
    add(st, SPREAD)
    store.attach(st, {"trades": [trade(SPREAD, opened="2026-12-01")], "demo": True}, NOW)
    assert st.con.execute("SELECT trade_key FROM trade_plans").fetchone()[0] is None


def test_an_index_plans_dollars_become_its_exit_plan_as_percentages(st):
    legs = [leg(q, k, "P", JAN, 40.0, root="SPX") for q, k in ((1, 5900), (-2, 5800), (1, 5600))]
    add(st, legs, symbol="SPX", own={"target_usd": 150, "stop_usd": 300, "time_dte": 14})
    t = trade(legs, underlying="SPX", strategy="A14", opened="2026-12-01", margin=1500.0, spot=6200.0)
    store.attach(st, {"trades": [t]}, NOW)
    got = plans.PlanStore(st.con, st.lock).get(plans.trade_key(t))
    assert (got["target_pct"], got["stop_pct"], got["time_dte"]) == (10, -20, 14) and "own_plan" not in t


@pytest.mark.parametrize("own", [{"target_usd": -5}, {"stop_usd": 0}, {"time_dte": -1}, {"target_usd": "x"}, {"other": 1}, {"target_usd": float("nan")}])
def test_a_value_that_cant_be_a_plan_is_refused(own):
    with pytest.raises(store.BadValue):
        store.clean(own)


# ------------------------------------------------------------------ the routes
@pytest.fixture
def book(monkeypatch, st):
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or NOW))
    data = {**inputs.validate({"trades": [trade(SPREAD), trade(DIAGONAL, tid="MGN#2"), trade(STRADDLE, tid="MGN#3")]}), "as_of": NOW.isoformat(), "demo": False}
    monkeypatch.setattr(inputs, "current", lambda _: data)
    return data


def test_every_open_trade_is_on_the_calendar(book):
    r = client.get("/api/plan").json()
    assert r["status"] == "ok" and r["today"] == "2026-12-01" and len(r["trades"]) == 3
    for t in r["trades"]:
        assert t["plan"]["rules"] and all(x["state"] in ("ok", "soon", "fired", "missing", "info") for x in t["plan"]["rules"]) and t["plan"]["next"]
    roll = next(x for x in r["trades"][1]["plan"]["rules"] if x["kind"] == "roll")
    assert roll["basis"] in ("days", "marks")           # BUG-133: what it was judged on travels with it to the phone alerts


def test_his_numbers_are_kept_checked_and_can_be_taken_back(book):
    url = "/api/plan/MGN%231"
    assert client.post(url, json={"own": {"target_usd": 400}}).status_code == 403
    r = client.post(url, json={"own": {"target_usd": 400, "stop_usd": 100}, "why": "breakout"}, headers=H).json()
    assert by(r["plan"])["target"]["usd"] == 400 and r["plan"]["saved"]["why"] == "breakout" and book["trades"][0]["own_plan"] == {"target_usd": 400.0, "stop_usd": 100.0}
    back = client.post(url, json={"own": {}, "why": "breakout"}, headers=H).json()
    assert by(back["plan"])["target"]["usd"] == 350 and "own_plan" not in book["trades"][0]
    assert client.post(url, json={"own": {"stop_usd": -1}}, headers=H).status_code == 422
    assert client.get("/api/plan/GONE").status_code == 404
    book["demo"] = True
    assert client.post(url, json={"own": {}}, headers=H).status_code == 409


TICKET = {"source": "stocks", "symbol": "XYZ", "account": "MGN", "name": "Bull call XYZ", "strategy": "bull_call", "quantity": 2, "max_loss": 300.0,
          "combos": [{"name": "x", "limit": 3.0, "legs": [{"qty": q, "strike": k, "right": "C", "expiry": "20270115", "tradingClass": "XYZ"} for q, k in ((1, 100), (-1, 110))]}]}


def priced(monkeypatch):
    from trading_hub import ticket_prices
    from trading_hub.api import stage
    monkeypatch.setattr(ticket_prices, "look_up", lambda *_: {"legs": [{"bid": 4.9, "ask": 5.1, "mid": 5.0}, {"bid": 1.9, "ask": 2.1, "mid": 2.0}]})
    monkeypatch.setattr(stage, "_spot", lambda *_: 100.0)


def test_a_draft_counts_every_lot_and_saves_nothing(book, monkeypatch, st):
    priced(monkeypatch)
    r = client.post("/api/plan/draft", json={**TICKET, "own": {"stop_usd": 200}}, headers=H).json()["plan"]
    assert r["lots"] == 2 and by(r)["target"]["usd"] == pytest.approx(700) and by(r)["target"]["close_at"] == {"side": "sell", "price": 6.5} and by(r)["stop"]["usd"] == -200
    assert r["odds"] and st.con.execute("SELECT COUNT(*) FROM trade_plans").fetchone()[0] == 0
    assert client.post("/api/plan/draft", json={**TICKET, "combos": []}, headers=H).status_code == 422


def test_a_new_ticket_keeps_its_plan_and_a_close_does_not(book, monkeypatch, st):
    priced(monkeypatch)
    ticket = {"id": 41, "account": "MGN", "symbol": "XYZ", "name": "Bull call XYZ"}
    service.save_with_ticket(st, ticket, {**TICKET, "plan": {"own": {"time_dte": 14}, "why": "trend"}})
    r = client.get("/api/plan/ticket/41").json()
    assert r["own"] == {"time_dte": 14} and r["why"] == "trend" and by(r["plan"])["time"]["dte"] == 14
    for kw in ({"closing": True}, {"rolling": True}):
        service.save_with_ticket(st, {**ticket, "id": 42}, {**TICKET, **kw})
    service.save_with_ticket(st, {**ticket, "id": 42, "duplicate": True}, TICKET)
    service.save_with_ticket(st, {**ticket, "id": 42}, {**TICKET, "combos": "broken"})   # never an error on the ticket
    assert client.get("/api/plan/ticket/42").status_code == 404


def test_a_general_guides_numbers_become_the_trades_own(book, monkeypatch, st):
    priced(monkeypatch)
    legs = [{"qty": 1, "strike": 100, "right": r, "expiry": "20270115", "tradingClass": "XYZ"} for r in "CP"]
    service.save_with_ticket(st, {"id": 43, "account": "MGN", "symbol": "XYZ", "name": "s"}, {**TICKET, "strategy": "custom", "combos": [{"name": "x", "legs": legs}]})
    own = store.Store(st.con, st.lock).of_ticket(43)["own"]
    assert set(own) == {"target_usd", "stop_usd", "time_dte"}
    t = trade([leg(2, 100, r, JAN, 4.0) for r in "CP"], opened=(NOW + timedelta(days=1)).date().isoformat())
    store.attach(st, {"trades": [t]}, NOW)
    assert t["own_plan"] == own and {c["id"] for c in stand(t)["checks"]} == {"profit", "stop", "time"}


def test_a_fund_has_no_earnings_date_to_look_up():
    from trading_hub.api import manage
    assert manage._events(state.get(), "SPY")["earnings_unknown"] is False and manage._events(state.get(), "ZZZQ")["earnings_unknown"] is True
