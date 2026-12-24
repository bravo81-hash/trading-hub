"""His own alerts (N17): what he may ask for, when one is true for long enough, what the phone is told, and that nothing here can trade."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.own_alerts import rules, service
from trading_hub.phone import alerts as phone_alerts
from trading_hub.phone import payload, push
from trading_hub.phone import service as phone
from trading_hub.risk import inputs

ET = clock.ET
NOW = datetime(2026, 12, 1, 15, 5, tzinfo=ET)            # 7:05 AM in Melbourne
NIGHT = datetime(2026, 12, 1, 11, 0, tzinfo=ET)          # 3 AM there
JAN = "2027-01-15"
client, H = TestClient(app, base_url="http://localhost:8800"), {"X-Hub-Token": security.TOKEN}


def leg(qty, strike, right, opened, mid, iv=0.35, src="bid/ask mid"):
    return {"qty": qty, "strike": strike, "right": right, "expiry": JAN, "root": "XYZ", "open_price": opened, "mark": {"mid": mid, "iv": iv, "quote": "live", "src": src}}


def trade(legs=None, spot=100.0, tid="MGN#1"):
    return {"id": tid, "name": "XYZ short put", "account": "MGN", "underlying": "XYZ", "strategy": None, "spot": spot, "margin": 2000.0, "opened": "2026-11-20T10:00:00-05:00", "legs": legs or [leg(-1, 95, "P", 2.0, 1.5)]}


@pytest.fixture
def hub(monkeypatch):
    """A clock and a book the test moves: hub(now, spot=…) looks once and returns what came true."""
    real, box = clock.now_et, {"now": NOW, "data": None}
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or box["now"]))
    monkeypatch.setattr(inputs, "current", lambda _: box["data"])

    def put(now=NOW, read=None, demo=False, trades=None, **kw):
        box["now"] = now
        box["data"] = {**inputs.validate({"trades": trades if trades is not None else [trade(**kw)]}), "as_of": (read or now).isoformat(), "demo": demo}

    def look(now=NOW, **kw):
        put(now, **kw)
        return service.look(state.get(), now)
    look.put, look.box = put, box
    put()
    return look


def save(clauses, base="MGN#1", ticker="XYZ", code=200, **kw):
    r = client.post("/api/own-alerts", json={"ticker": ticker, "base": base, "clauses": clauses, **kw}, headers=H)
    assert r.status_code == code, r.text
    return r.json()


def spot(v, now, sym="XYZ"):
    state.get().extras["own_spots"] = {sym: {"v": v, "at": now.isoformat()}}


BELOW = [{"kind": "price", "op": "below", "value": 97}]


# ------------------------------------------------------------------ what he may ask for
@pytest.mark.parametrize("c", [[], None, [{"kind": "moon"}], [{"kind": "price", "op": "below", "value": 0}], [{"kind": "price", "op": "near", "value": 5}], [{"kind": "price", "op": "above", "value": True}],
                               [{"kind": "price", "op": "above", "value": float("nan")}], [{"kind": "dte", "value": 2.5}], [{"kind": "time", "value": "25:00"}], [{"kind": "date", "value": "soon"}],
                               [{"kind": "leg", "op": "above", "value": 30}], [{"kind": "leg", "op": "above", "value": 130, "leg": {"expiry": JAN, "strike": 95, "right": "P"}}], BELOW * 2, BELOW * 7])
def test_a_condition_that_makes_no_sense_is_refused(c):
    with pytest.raises(rules.BadAlert):
        rules.clean(c, True)


def test_without_a_trade_only_a_price_a_date_and_a_time_can_be_followed():
    assert len(rules.clean([*BELOW, {"kind": "date", "value": "2026-12-18"}, {"kind": "time", "value": "15:00"}], False)) == 3
    for k in ("pnl", "delta", "dte"):
        with pytest.raises(rules.BadAlert):
            rules.clean([{"kind": k, "op": "below", "value": 5}], False)


def test_it_reads_like_a_sentence():
    c = rules.clean([{"kind": "price", "op": "below", "value": 6500}, {"kind": "pnl", "op": "below", "value": -1200}, {"kind": "dte", "value": 21}, {"kind": "leg", "op": "above", "value": 30, "leg": {"expiry": JAN, "strike": 6400, "right": "P"}}], True)
    assert rules.sentence(c, "SPX") == "SPX is below 6,500 and P&L is below −$1,200 and 21 days or fewer to expiry and the delta of the 15 Jan 6400P is above 30"


# ------------------------------------------------------------------ how long it has to be true
def test_a_price_has_to_stay_there_for_the_minutes_he_chose(hub):
    save(BELOW, hold=2)
    m = lambda n: NOW + timedelta(minutes=n)  # noqa: E731
    for n, px, want in ((0, 96.5, 0), (1, 96.4, 0), (2, 97.2, 0), (3, 96.9, 0), (4, 96.0, 0), (5, 95.9, 1), (6, 95.0, 0)):       # the bounce at minute 2 starts it again
        spot(px, m(n))
        assert len(hub(m(n), read=NOW)) == want, n
    a = client.get("/api/own-alerts").json()["alerts"][0]
    assert a["status"] == "met" and a["met"] == ["95.9 now"]


def test_a_pnl_needs_two_readings_that_agree_and_a_gap_starts_it_again(hub):
    save([{"kind": "pnl", "op": "above", "value": 40}], hold=2)
    at = lambda n: NOW - timedelta(minutes=30) + timedelta(minutes=n)  # noqa: E731
    assert hub(at(0), read=at(0)) == [] and hub(at(4), read=at(0)) == []        # the same reading looked at again proves nothing
    assert len(hub(at(5), read=at(5))) == 1
    save([{"kind": "pnl", "op": "above", "value": 40}], hold=2)
    assert hub(at(6), read=at(5)) == [] and hub(at(25), read=at(25)) == []      # the hub was off in between
    assert len(hub(at(30), read=at(30))) == 1


def test_every_condition_has_to_hold_together(hub):
    save([*BELOW, {"kind": "time", "value": "15:30"}], hold=0)
    spot(96, NOW)
    assert hub(NOW) == []
    late = NOW.replace(hour=15, minute=31)
    spot(96, late)
    assert len(hub(late, read=NOW)) == 1


def test_nothing_is_judged_on_old_or_missing_prices_or_outside_the_session(hub):
    save(BELOW, hold=0)
    save([{"kind": "pnl", "op": "below", "value": 9000}], hold=0)
    assert hub(NOW, read=NOW - timedelta(minutes=40), spot=90.0) == []
    row = client.get("/api/own-alerts").json()["alerts"][0]["rows"][0]
    assert row["now"] is not None                                             # shown, with nothing decided on it
    unpriced = trade([leg(-1, 95, "P", 2.0, 1.5, src="IB model")])
    assert [a["clauses"][0]["kind"] for a in hub(NOW, trades=[{**unpriced, "spot": None}])] == [] and hub(NOW, trades=[unpriced]) == []      # no bid and ask: no P&L to act on
    after = NOW.replace(hour=17)
    spot(90, after)
    assert hub(after, spot=90.0) == []
    assert len(hub(NOW, spot=90.0)) == 2


def test_a_date_or_days_left_alone_needs_no_market(hub):
    save([{"kind": "date", "value": "2026-12-02"}])
    save([{"kind": "dte", "value": 44}])
    assert hub(NOW) == []
    assert len(hub(datetime(2026, 12, 2, 6, 0, tzinfo=ET))) == 2


def test_deltas_are_the_trades_own_and_the_options_own(hub):
    v = client.get("/api/own-alerts/values", params={"ticker": "XYZ", "base": "MGN#1"}).json()
    assert v["values"]["delta"]["v"] > 0 and v["legs"][0]["delta"] == pytest.approx(v["values"]["delta"]["v"]) and {m["kind"] for m in v["marks"]} == {"short", "be"} and v["values"]["pnl"]["v"] == 50
    hit = [{"kind": "leg", "op": "above", "value": 5, "leg": {"expiry": JAN, "strike": 95, "right": "P"}}]
    save(hit, hold=0)
    save([{**hit[0], "leg": {"expiry": JAN, "strike": 96, "right": "P"}}], code=422)      # not in this trade
    assert len(hub(NOW)) == 1


# ------------------------------------------------------------------ keeping, changing, putting away
PLAN = {"name": "Roll down", "lots": 1, "legs": [{"qty": 1, "right": "P", "strike": 95, "expiry": JAN}, {"qty": -1, "right": "P", "strike": 90, "expiry": JAN}]}


def test_the_planned_change_is_kept_and_says_when_the_trade_is_no_longer_the_same(hub):
    aid = save(BELOW, plan=PLAN, note=" roll it ")["saved"]
    a = client.get("/api/own-alerts").json()["alerts"][0]
    assert a["plan"]["legs"][1]["strike"] == 90 and a["plan"]["changed"] is False and a["note"] == "roll it" and a["trade"] == "MGN#1"
    hub.put(trades=[trade([leg(-2, 95, "P", 2.0, 1.5)])])
    assert client.get("/api/own-alerts").json()["alerts"][0]["plan"]["changed"] is True
    hub.put(trades=[])
    a = client.get("/api/own-alerts").json()["alerts"][0]
    assert a["gone"] and hub(NOW, trades=[]) == [] and a["id"] == aid
    save(BELOW, plan={**PLAN, "lots": 0}, base=None, code=422)


def test_paused_again_and_done(hub):
    aid = save(BELOW, hold=0)["saved"]
    put = lambda s: client.post(f"/api/own-alerts/{aid}/set", json={"status": s}, headers=H)  # noqa: E731
    assert put("off").json()["alerts"][0]["status"] == "off" and hub(NOW, spot=90.0) == []
    put("on")
    assert len(hub(NOW, spot=90.0)) == 1 and hub(NOW, spot=90.0) == []
    again = put("on").json()["alerts"][0]
    assert again["status"] == "on" and again["met"] is None
    assert put("met").status_code == 422 and client.post("/api/own-alerts/99/set", json={"status": "on"}, headers=H).status_code == 404
    save([{"kind": "price", "op": "above", "value": 120}], id=aid)
    assert [a["say"] for a in client.get("/api/own-alerts").json()["alerts"]] == ["XYZ is above 120"]
    assert client.post(f"/api/own-alerts/{aid}/delete", json={}, headers=H).json()["alerts"] == []


def test_changes_need_the_hubs_token_and_the_demo_book_is_kept_apart(hub):
    assert client.post("/api/own-alerts", json={"ticker": "XYZ", "clauses": BELOW}).status_code == 403
    hub.put(demo=True)
    save(BELOW, hold=0)
    assert service.look(state.get(), NOW) == [] and len(client.get("/api/own-alerts").json()["alerts"]) == 1
    hub.put()
    assert client.get("/api/own-alerts").json()["alerts"] == []


# ------------------------------------------------------------------ the phone
@pytest.fixture
def sent(monkeypatch):
    st, out = phone._db(), []
    monkeypatch.setattr(push, "send", lambda sub, msg, contact, post=None: out.append(msg))
    st.con.execute("INSERT OR REPLACE INTO phone_push(id, body, added) VALUES('p', '{}', '2026-12-01')")
    st.con.commit()
    phone_alerts.save({"on": True, "from": "06:00", "to": "22:00"})
    return out


def test_the_phone_is_told_in_his_hours_and_at_night_only_when_he_said_so(hub, sent):
    save(BELOW, hold=0, plan=PLAN)
    save([{"kind": "price", "op": "below", "value": 98}], hold=0, any_time=True)
    for a in hub(NIGHT, spot=96.0):
        phone_alerts.own_note(service.message_of(a, service.find(hub.box["data"], a["trade_key"])), NIGHT)
    assert phone_alerts.own_send(NIGHT) == 1 and sent[0]["title"] == "XYZ short put: XYZ is below 98" and sent[0]["trade"] == "MGN#1"
    phone_alerts.note_down([], phone_alerts.cfg(), "2026-12-01")                # the plan's own round never clears one of his
    assert phone_alerts.waiting() == [] and phone_alerts.own_send(NIGHT) == 0
    assert phone_alerts.own_send(NOW) == 1 and "You planned: Roll down." in sent[1]["body"] and phone_alerts.own_send(NOW) == 0
    phone_alerts.save({"own": False})
    phone_alerts.own_note({"id": 9, "trade": None, "title": "t", "text": "", "any_time": True}, NOW)
    phone_alerts.save({"own": True})
    assert phone_alerts.own_send(NOW) == 0                                      # switched off then: not kept for later


def test_one_that_waited_a_day_is_no_longer_news(hub, sent):
    note = {"id": 9, "trade": None, "title": "t", "text": "", "any_time": True}
    phone_alerts.own_note(note, NOW)
    assert phone_alerts.own_send(NOW + timedelta(hours=24)) == 0 and phone_alerts.own_send(NOW + timedelta(hours=23)) == 1


def test_the_phone_copy_holds_them_to_read(hub):
    save(BELOW, plan=PLAN)
    got = payload.shape({"own-alerts": client.get("/api/own-alerts").json()})["own_alerts"]
    assert got["rows"][0]["rows"][0]["now"] == 100 and got["rows"][0]["say"] == "XYZ is below 97" and got["rows"][0]["plan"]["name"] == "Roll down" and payload.shape({})["own_alerts"] is None


# ------------------------------------------------------------------ prices from TWS
class Tws:
    def __init__(self, ticks): self.ticks, self.asked = ticks, []
    def reqMarketDataType(self, n): pass

    async def qualifyContractsAsync(self, c):
        c.conId = 0 if c.symbol == "NOPE" else 1
        return [c]

    def reqMktData(self, c, generic, snapshot, regulatorySnapshot):
        assert snapshot and not regulatorySnapshot                              # its own request, and never a paid one
        self.asked.append(c.symbol)
        return SimpleNamespace(**{"bid": None, "ask": None, "last": None, "close": None, "marketDataType": 1, **self.ticks[c.symbol]})


def test_an_old_last_trade_or_an_unsaid_type_fires_nothing(monkeypatch):
    monkeypatch.setattr(service, "WAIT_S", 0.0)
    service._CONTRACTS.clear()
    ib = Tws({"QUIET": {"last": 10.0}, "AWAY": {"last": 10.0, "bid": 10.5, "ask": 11.5}, "WIDE": {"last": 11.0, "bid": 10.5, "ask": 11.5}, "UNSAID": {"bid": 99.9, "ask": 100.1, "marketDataType": None}})
    got = asyncio.run(service.read_spots(ib, ["QUIET", "AWAY", "WIDE", "UNSAID"], NOW))
    assert got["WIDE"]["v"] == 11 and [got[s]["v"] for s in ("QUIET", "AWAY", "UNSAID")] == [None] * 3
    assert "last trade" in got["QUIET"]["why"] and "didn't say" in got["UNSAID"]["why"]


def test_only_a_live_price_counts(monkeypatch):
    monkeypatch.setattr(service, "WAIT_S", 0.0)
    service._CONTRACTS.clear()
    ib = Tws({"SPX": {"last": 6500.0}, "XYZ": {"bid": 99.9, "ask": 100.1}, "OLD": {"close": 50.0}, "LATE": {"last": 10.0, "marketDataType": 3}, "ICE": {"last": 10.0, "marketDataType": 2}})
    got = asyncio.run(service.read_spots(ib, ["SPX", "XYZ", "OLD", "LATE", "NOPE", "ICE"], NOW))
    assert got["ICE"]["v"] is None and "frozen" in got["ICE"]["why"]
    assert got["SPX"]["v"] == 6500 and got["XYZ"]["v"] == 100 and got["OLD"]["v"] is None and "delayed" in got["LATE"]["why"] and "doesn't know" in got["NOPE"]["why"]
    assert service.wanted([{"symbol": "SPX", "clauses": BELOW}, {"symbol": "RUT", "clauses": [{"kind": "pnl"}]}]) == ["SPX"]
