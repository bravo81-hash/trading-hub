"""Stage prices are read from what the hub saved, never from the request (23 Dec 2026, second review, brief 1)."""
import asyncio
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_index_a14 import FakeChain

from trading_hub import state, ticket_prices, tickets
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.index import a14, board
from trading_hub.index import service as S
from trading_hub.index.fly import live
from trading_hub.market.store import Store

H = {"X-Hub-Token": security.TOKEN}
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=clock.ET)      # a Wednesday, last hour
client = TestClient(app, base_url="http://localhost:8800")


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or NOW))


def _chains(spx=NOW, rut=NOW):
    """SPX and RUT fetched on their own, each with its own time."""
    st = state.get()
    blob = {"symbols": {}, "missing": [], "vol": {}}
    for sym, at in (("SPX", spx), ("RUT", rut)):
        blob["symbols"].update(asyncio.run(a14.fetch_chain(FakeChain(), symbols=(sym,), now=at))["symbols"])
    for r in [r for s in blob["symbols"].values() for r in s["rows"]]:
        r["mdt"] = 1                                          # TWS says with each quote whether it is live
    for r in blob["symbols"]["RUT"]["rows"]:                 # the fake TWS lists SPX's classes for both
        r["trading_class"] = str(r["trading_class"]).replace("SPX", "RUT")
    a14.save_chain(Store(st.con, st.lock), {**blob, "ts": max(spx, rut).isoformat()})
    S.clear_cache()
    return blob


def _body(blob, sym="SPX", **kw):
    e = next(r["expiry"] for r in blob["symbols"][sym]["rows"] if r["right"] == "P")
    ks = sorted((r for r in blob["symbols"][sym]["rows"] if r["right"] == "P" and r["expiry"] == e), key=lambda r: r["strike"])[-3:]
    legs = [{"qty": q, "right": "P", "strike": r["strike"], "expiry": e, "tradingClass": r["trading_class"]} for q, r in zip((1, -2, 1), ks)]
    return {"source": "index", "symbol": sym, "account": "MGN", "name": "x", "strategy": "a14", "quantity": 1,
            "combos": [{"name": "bwb", "limit": 1.0, "legs": legs}], **kw}


def _post(body, path="tickets"):
    return client.post(f"/api/stage/{path}", json=body, headers=H)


def test_a_fresh_chain_is_stamped_on_the_ticket_with_its_quotes():
    b = _body(_chains(spx=NOW - timedelta(minutes=20)))
    c = _post(b, "check").json()
    assert c["block"] is None and c["prices"]["source"] == "tws" and "14:40 ET" in c["prices"]["text"]
    t = _post(b).json()
    assert t["prices"]["ts"] == (NOW - timedelta(minutes=20)).isoformat() and len(t["prices"]["legs"]) == 3
    assert t["prices"]["legs"][0]["mid"] is not None and not t["prices"]["weak"]


def test_one_index_on_yesterdays_chain_is_not_covered_by_the_others_fresh_one():
    blob = _chains(rut=NOW - timedelta(days=1))
    assert _post(_body(blob)).status_code == 200
    old = _post(_body(blob, "RUT"))
    assert old.status_code == 422 and "these prices are old" in old.text
    assert "these prices are old" in _post(_body(blob, "RUT"), "check").json()["block"]
    rows = board.build(state.get(), "MGN", now=NOW)["rows"]
    rut, spx = ([r for r in rows if r["sym"] == s and r["family"] == "a14"] for s in ("RUT", "SPX"))
    assert rut and spx and all(r["price_source"] == "STALE" and set(r["nat"]) == {"why"} for r in rut)
    assert all(r["price_source"] == "LIVE" and "cost" in r["nat"] for r in spx)


def test_saying_live_does_not_make_model_legs_live():
    b = _body(_chains(), price_source="live")
    b["combos"][0]["legs"][1]["strike"] += 1                 # a strike that is on no chain the hub read
    r = _post(b)
    assert r.status_code == 422 and "no TWS quotes for these legs" in r.text
    state.reset()
    assert _post(_body(_chains(), price_source="MODELLED")).status_code == 422      # a request can only make it stricter


def test_a_chain_from_this_morning_is_too_old_by_the_afternoon():
    r = _post(_body(_chains(spx=NOW - timedelta(minutes=90))))
    assert r.status_code == 422 and "90 minutes old" in r.text


def test_fly_legs_are_found_on_flys_own_chain():
    st, ts = state.get(), (NOW - timedelta(minutes=5)).isoformat()
    row = {"expiry": "20270115", "tradingClass": "SPXW", "strike": 6900.0, "right": "C", "bid": 10.0, "ask": None, "mid": 10.4}
    live.save(Store(st.con, st.lock), {"ts": ts, "strategy": "fly", "account_mode": "MGN", "chains": {"C|20270115": [row]}})
    b = {"source": "index", "symbol": "SPX", "combos": [{"legs": [{"qty": 1, "right": "C", "strike": 6900, "expiry": "2027-01-15", "tradingClass": "SPXW"}]}]}
    p = ticket_prices.look_up(st, b)
    assert p["source"] == "tws" and p["ts"] == ts and p["weak"] == ["6900C 2027-01-15: no bid and ask"]


def _card(source, at, ticker="AVGO"):
    legs = [{"qty": q, "right": "C", "strike": float(k), "expiry": "2027-02-19", "bid": 9.9, "ask": 10.1, "mid": 10.0} for q, k in ((1, 400), (-1, 430))]
    return {"cs": {"ticker": ticker}, "chain": {"source": source, "fetched_at": at}, "top": [{"key": "bull_call", "legs": legs}]}


def _stock(sym="AVGO"):
    return {"source": "stocks", "symbol": sym, "account": "MGN", "name": "x", "strategy": "bull_call", "quantity": 1, "combos": [
        {"name": "Bull call", "limit": 7.8, "legs": [{"qty": 1, "right": "C", "strike": 400, "expiry": "20270219"}, {"qty": -1, "right": "C", "strike": 430, "expiry": "20270219"}]}]}


def test_stock_prices_come_from_the_last_run_or_a_newer_ticker_check():
    box = state.get().extras.setdefault("stocks", {})
    assert "no quotes for these AVGO legs" in _post(_stock()).text
    old, new = ((NOW - timedelta(minutes=m)).isoformat() for m in (200, 3))
    box["structurer"] = {"rows": [_card("TWS (OPRA, read-only snapshot)", old)]}
    assert "200 minutes old" in _post(_stock()).text
    box["quick"] = {"AVGO": _card("Yahoo (delayed / last published)", new)}
    t = _post(_stock())
    assert t.status_code == 200 and t.json()["prices"]["source"] == "yahoo" and "delayed" in t.json()["prices"]["text"]
    box.update(quick={}, structurer={"demo": True, "rows": [_card("DEMO (synthetic, not market data)", new)]})
    r = _post({**_stock(), "price_source": "LIVE", "name": "y"})
    assert r.status_code == 422 and "Demo prices" in r.text


def test_a_share_class_is_the_same_name_with_a_dash_or_a_dot():
    st = state.get()
    st.extras["stocks"] = {"quick": {"BRK-B": {**_card("TWS (OPRA)", NOW.isoformat(), "BRK-B")}}}
    assert ticket_prices.look_up(st, _stock("BRK.B"))["source"] == "tws"


def test_a_close_names_every_leg_that_is_not_on_a_live_quote(hub_root):
    st = state.get()
    legs = [{"qty": q, "strike": k, "right": "P", "expiry": "2027-01-15", "root": "SPX", "open_price": 1.0,
             "mark": {"mid": 5.0, "iv": 0.2, "quote": quote, "src": src}} for q, k, quote, src in (
                 (1, 6725.0, "live", "bid/ask mid"), (-2, 6575.0, "live", "IB model"), (1, 6375.0, "prior close", "prior close"))]
    st.extras["risk_inputs"] = {"as_of": NOW.isoformat(), "trades": [{"id": "MGN:1", "account": "MGN", "underlying": "SPX", "legs": legs}]}
    b = {"source": "index", "symbol": "SPX", "account": "mgn", "closing": True, "combos": [{"legs": [
        {"qty": -lg["qty"], "right": "P", "strike": lg["strike"], "expiry": lg["expiry"], "tradingClass": "SPX"} for lg in legs]}]}
    c = _post(b, "check").json()
    assert c["block"] is None and c["prices"]["weak"] == ["6575P 2027-01-15: IB model", "6375P 2027-01-15: prior close"]
    assert "XSP" in _post({**b, "symbol": "XSP", "source": "stocks"}, "check").json()["block"]     # said before Send, not a 422 after it


def test_the_check_needs_the_token_and_makes_nothing():
    b = _body(_chains())
    assert client.post("/api/stage/check", json=b).status_code == 403
    _post(b, "check")
    assert client.get("/api/stage/tickets").json()["tickets"] == []


def test_every_send_goes_through_the_lookup():
    """The rule is only as good as the route that applies it."""
    src = (Path(ticket_prices.__file__).parent / "api" / "stage.py").read_text(encoding="utf-8")
    assert "prices=_look_up(st, body)" in src and tickets.LIVE_SOURCES == ("tws", "yahoo")


def test_a_chain_read_on_a_saturday_is_never_the_last_quotes_before_the_close(monkeypatch):
    sat = datetime(2026, 12, 5, 7, 12, tzinfo=clock.ET)      # BUG-243: the page said "old quotes", the check beside the order ticked them
    for now, at, tone in ((sat, sat, "warn"), (sat, datetime(2026, 12, 4, 15, 46, tzinfo=clock.ET), "ok")):
        monkeypatch.setattr(clock, "now_et", lambda t=None, now=now: t.astimezone(clock.ET) if t else now)
        blob = _chains(spx=at, rut=at)
        got = _post(_body(blob), "check").json()
        line = next(x for x in got["lines"] if x["id"] == "prices")
        assert got["block"] is None and line["state"] == tone, line
        assert ("with the market closed" in line["text"]) is (tone == "warn") and "before the close" not in line["text"]
