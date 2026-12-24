"""Ideas worked out ahead for the phone (G27), every open trade's story in one answer, and what of it goes out in the phone's copy (N15)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.api import ahead
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.phone import payload
from trading_hub.risk import inputs
from trading_hub.story import service

ET, H = clock.ET, {"X-Hub-Token": security.TOKEN}
NOW = datetime(2026, 12, 1, 15, 5, tzinfo=ET)
client = TestClient(app, base_url="http://localhost:8800")


def on(day, h, m):
    return datetime(2026, 12, day, h, m, tzinfo=ET)


# ------------------------------------------------------------------ when
def test_hourly_in_the_session_and_never_in_the_last_hour():
    assert not ahead.due(on(1, 9, 45), None) and ahead.due(on(1, 9, 50), None)
    assert not ahead.due(on(1, 11, 0), on(1, 10, 10)) and ahead.due(on(1, 11, 5), on(1, 10, 10))
    assert ahead.due(on(1, 14, 50), on(1, 14, 20))                 # one last round before his hour starts
    assert not ahead.due(on(1, 14, 58), on(1, 14, 50))
    assert not ahead.due(on(1, 15, 1), None) and not ahead.due(on(1, 15, 59), on(1, 10, 0))


def test_a_half_day_ends_earlier_and_a_closed_day_never_starts():
    assert ahead.due(on(24, 11, 50), None) and not ahead.due(on(24, 12, 5), None)
    assert not ahead.due(on(25, 11, 0), None) and not ahead.due(on(26, 11, 0), None)


# ------------------------------------------------------------------ which trades
def row(i, kind="call_diagonal", rank=4, und="XYZ"):
    return {"id": i, "kind": kind, "underlying": und, "do": {"rank": rank}}


def test_only_stock_trades_that_need_a_decision_or_that_he_flagged():
    kind = next(iter(ahead.R.NEEDS))
    rows = [row("a", kind, 1), row("b", kind, 4), row("c", kind, 4, "ABC"), row("d", kind, 4), row("e", "index", 0)]
    assert [r["id"] for r in ahead.wanted(rows, set())] == ["a"]
    assert [r["id"] for r in ahead.wanted(rows, {"b", "ABC", "e"})] == ["a", "b", "c"]


# ------------------------------------------------------------------ a round, on a made-up book
def leg(qty, strike, right, expiry, opened, mid, iv=0.35):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "root": "XYZ", "open_price": opened, "mark": {"mid": mid, "iv": iv, "quote": "live", "src": "bid/ask mid"}}


@pytest.fixture
def book(monkeypatch):
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or NOW))
    t = {"id": "MGN#1", "name": "XYZ diagonal", "account": "MGN", "underlying": "XYZ", "strategy": None, "spot": 100.0, "margin": 1000.0, "one_pnl": 0.0, "opened": "2026-11-02T15:45:00-05:00",
         "legs": [leg(1, 85, "C", "2027-06-18", 20.0, 19.0), leg(-1, 105, "C", "2026-12-04", 2.0, .1)]}
    data = {**inputs.validate({"trades": [t]}), "as_of": NOW.isoformat(), "demo": True}
    monkeypatch.setattr(inputs, "current", lambda st: data)
    monkeypatch.setattr(ahead, "_flags", lambda: {"MGN#1"})
    x = state.get().extras
    x.pop("ahead", None)
    (x.get("stocks") or {}).pop("models", None)
    yield data
    x.pop("ahead", None)
    (x.get("stocks") or {}).pop("models", None)


def test_nothing_worked_out_yet_is_missing_and_a_round_needs_the_token(book):
    r = client.get("/api/ahead").json()
    assert r["status"] == "missing" and "once an hour" in r["why"] and r["trades"] == {}
    assert client.post("/api/ahead/run").status_code == 403


def test_a_round_shows_each_idea_beside_the_trade_as_it_is(book):
    r = client.post("/api/ahead/run", headers=H).json()
    x = r["trades"]["MGN#1"]
    assert r["status"] == "ok" and x["why"] is None and x["ideas"], x
    assert len(x["levels"]) == len(x["now"]["ys"]) >= ahead.POINTS and x["levels"][0] < x["view"][0] < x["view"][1] < x["levels"][-1] and x["now"]["max_loss"] < 0
    for i in x["ideas"]:
        assert i["legs"] and (i["why"] or len(i["after"]["ys"]) == len(x["levels"])), i["key"]
    assert client.get("/api/ahead").json()["trades"]["MGN#1"]["at"] == x["at"]


def test_a_trade_that_changed_since_loses_its_ideas(book):
    client.post("/api/ahead/run", headers=H)
    book["trades"][0]["legs"][1]["strike"] = 110.0
    assert client.get("/api/ahead").json()["trades"] == {}


def test_one_trade_that_fails_says_why(book, monkeypatch):
    async def boom(*_):
        raise LookupError("no chain")
    monkeypatch.setattr(ahead.MD, "repairs_of", boom)
    x = client.post("/api/ahead/run", headers=H).json()["trades"]["MGN#1"]
    assert x["ideas"] == [] and "LookupError" in x["why"]


def test_ideas_from_the_demo_book_never_stand_beside_the_real_one(book):
    client.post("/api/ahead/run", headers=H)
    book["demo"] = False
    assert client.get("/api/ahead").json()["status"] == "missing"


# ------------------------------------------------------------------ every open trade's story at once
def test_the_open_stories_say_why_there_are_none_without_prices(monkeypatch):
    monkeypatch.setattr(inputs, "current", lambda st: None)
    r = client.get("/api/story/open").json()
    assert r["status"] == "missing" and "TWS" in r["why"]


def test_each_open_story_carries_the_readings_own_time(book):
    r = client.get("/api/story/open").json()
    assert r["status"] == "ok" and r["as_of"] == book["as_of"] and set(r["trades"]) == {"MGN#1"}
    assert r["trades"]["MGN#1"]["split"]["ok"] in (True, False)


def test_one_odd_trade_never_hides_the_others(book, monkeypatch):
    monkeypatch.setattr(service, "_tell", lambda *_: 1 / 0)
    state.get().extras.pop("story", None)
    r = service.open_ones(state.get())
    assert r["status"] == "ok"


# ------------------------------------------------------------------ the phone's copy
def test_the_copy_carries_the_plan_the_story_the_ideas_and_the_limits():
    t = {"id": "MGN:1", "status": "ok", "xs": [0], "levels": [100], "steps": [], "trade": {"id": "MGN:1", "name": "x", "account": "MGN"}}
    raw = {"risk/trades": {"trades": [t]},
           "plan": {"trades": [{"id": "MGN:1", "do": {"tone": "r", "label": "Close", "why": "w", "rank": 0, "secret": 1}, "plan": {"name": "A14", "rules": [{"id": "stop", "usd": -5.0, "secret": 1}], "marks": [], "secret": 1}}]},
           "plan/odds": {"trades": {"MGN:1": {"odds": {"target": .6}, "why": None}}},
           "story/open": {"trades": {"MGN:1": {"pnl": 3.0, "split": {"ok": False, "why": "no price"}, "steps": [], "days": [["2026-12-01", 100.123456, 3.0, "model"]]}}},
           "ahead": {"trades": {"MGN:1": {"at": "t", "ideas": [{"key": "k", "legs": [], "after": None, "why": "no price"}], "now": {"ys": [1.4]}}}},
           "risk/stress": {"moves": [-5], "ivs": [0], "trades": [{"id": "MGN:1", "name": "x", "cells": [[-10.0]], "secret": 1}]}, "risk/stress/past": {"status": "missing", "why": "no history"},
           "risk/limits": {"config": {"values": {"stress": None}, "move": 5, "secret": 1}, "accounts": [{"label": "MGN", "checked": False, "reason": "no value"}], "each": []}}
    d = payload.shape(raw)
    x = d["trades"][0]
    assert x["do"]["label"] == "Close" and x["whole"]["rules"][0]["usd"] == -5.0 and x["odds"]["odds"]["target"] == .6
    assert x["story"]["split"]["why"] == "no price" and x["ideas"]["ideas"][0]["after"] is None and x["ideas"]["now"]["ys"] == [1]
    assert d["stress"]["trades"][0]["cells"] == [[-10.0]] and d["stress"]["past"] == {"why": "no history"}      # missing stays missing
    assert d["limits"]["accounts"][0]["checked"] is False and "secret" not in json.dumps(d)


def test_a_copy_without_the_new_views_leaves_them_empty_not_zero():
    d = payload.shape({"risk/trades": {"trades": [{"id": "MGN:1", "status": "ok", "trade": {"id": "MGN:1", "name": "x"}}]}})
    x = d["trades"][0]
    assert x["whole"] is None and x["story"] is None and x["ideas"] is None and d["stress"]["trades"] == [] and d["limits"]["accounts"] == []


def test_the_phone_says_which_closing_orders_wait_and_when_that_is_unknown():
    row = {"risk/trades": {"trades": [{"id": "MGN:1", "status": "ok", "trade": {"id": "MGN:1", "name": "x"}}]}}
    o = {"side": "BUY", "type": "LMT", "price": 1.0, "units": 1, "tif": "GTC", "working": True, "role": "target", "usd": 100.0, "permId": 987}
    of = lambda read, orders: payload.shape({**row, "exits": {"trades": [{"id": "MGN:1", "cover": None, "orders": orders}], "read": read}})["trades"][0]["waiting"]  # noqa: E731
    a, b = of({"status": "ok"}, [o]), of({"status": "missing", "why": "TWS timed out"}, [])
    assert a["known"] and a["orders"][0]["usd"] == 100 and "permId" not in a["orders"][0]
    assert not b["known"] and b["why"] == "TWS timed out" and payload.shape(row)["trades"][0]["waiting"] is None


def test_what_reads_the_account_is_marked_as_such():
    new = {"plan", "plan/odds", "story/open", "ahead", "exits", "risk/stress", "risk/stress/past", "risk/exposure", "risk/limits"}
    assert new <= set(payload.PATHS) and new <= set(payload.TWS_FED)      # so an old reading says it is old


def test_a_round_keeps_to_the_most_urgent_trades(book, monkeypatch):
    monkeypatch.setattr(ahead, "MOST", 0)
    x = client.post("/api/ahead/run", headers=H).json()["trades"]["MGN#1"]
    assert x["ideas"] == [] and "most urgent" in x["why"] and ahead.GAP < timedelta(hours=1)
