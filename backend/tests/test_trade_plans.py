"""Trade plans and flashcards (G34): the dot points say what the hub's rules do, and stay short enough to read at a glance."""
from __future__ import annotations

import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import clock
from trading_hub.risk.plans import CARDS
from trading_hub.strategies import library, plans

NOW = datetime(2026, 12, 1, 15, 30, tzinfo=clock.ET)


@pytest.fixture(scope="module")
def got():
    return plans.build(library.text())


def test_every_strategy_has_a_whole_plan_and_it_is_short(got):
    ids = [r["id"] for r in got["rows"]]
    assert len(ids) == len(set(ids)) and {r["id"] for r in library.text()} <= set(ids)
    assert {r["group"] for r in got["rows"]} == {g["id"] for g in got["groups"]}
    for r in got["rows"]:
        points = [*(x for k in plans.PARTS for x in r[k]), *(x["text"] for x in r["exit"])]
        assert all(1 <= len(r[k]) <= 6 for k in plans.PARTS) and 1 <= len(r["exit"]) <= 5, r["id"]
        assert all(len(x) <= 85 and "{" not in x for x in points), (r["id"], [x for x in points if len(x) > 85 or "{" in x])
        assert all(x["kind"] in plans.KINDS for x in r["exit"]) and len(r["proof"]) == 2 and r["test"], r["id"]
        assert r["library"] or r["sketch"] or r["shape"], f"{r['id']}: no picture"


def test_the_exits_are_the_ones_a_real_trade_gets(got):
    """Each target, stop and date in the plan the hub builds for a real trade stands in the dot points too, and the other way round."""
    mine = {r["id"]: r for r in got["rows"]}
    for r in library.text():
        real = library.example(r, NOW)["plan"]["exits"]
        text = {k: " ".join(x["text"] for x in mine[r["id"]]["exit"] if x["kind"] == k) for k in plans.KINDS}
        for x in real:
            if x["kind"] in ("target", "stop") and x["pct"]:
                assert re.search(rf"(?<!\d){abs(x['pct']):g}( to \d+)?%", text[x["kind"]]), (r["id"], x["title"], text)
            if x["kind"] == "time" and x["dte"] is not None:
                assert re.search(rf"(?<!\d){x['dte']} days? before", text["time"]), (r["id"], x["title"], text)
            assert text[x["kind"]] or (x["kind"] == "none" and r["id"] != "put_bwb"), (r["id"], x["title"])
        assert bool(text["stop"]) == any(x["kind"] == "stop" for x in real), r["id"]


def test_a_changed_rule_changes_the_page(got, monkeypatch):
    monkeypatch.setitem(CARDS["A14"], "tp", 9.0)
    a = next(r for r in plans.build(library.text(), {"bounce": {"dip_size_pct": 15}, "falling": {"fund_pct": 5}})["rows"] if r["id"] == "a14")
    assert "SPX +9%" in a["exit"][0]["text"] and a["gauge"]["target"] == 9.0
    rows = {r["id"]: r for r in plans.build(library.text(), {"bounce": {"dip_size_pct": 15}, "falling": {"fund_pct": 5}})["rows"]}
    assert rows["dips"]["setup"][1].startswith("15%") and rows["futures_slice"]["entry"][0].startswith("5%")


def test_what_is_paused_or_only_watched_says_so():
    rows = {r["id"]: r for r in plans.build(library.text(("cal",), ("f49",)))["rows"]}
    assert "Paused" in rows["calendars"]["note"] and "Watch only" in rows["f49"]["note"] and rows["a14"]["note"] is None


def test_the_route_sends_them():
    r = TestClient(app, base_url="http://localhost:8800").get("/api/strategies").json()
    assert len(r["plans"]["rows"]) >= 22 and [g["id"] for g in r["plans"]["groups"]] == ["index", "options", "shares", "falling"]


def test_a_changed_plan_keeps_its_old_words_and_says_why(got):
    """2 Jan 2027: the way back. `was` holds only parts that really differ, with no hole left in them."""
    changed = [r for r in got["rows"] if r["was"]]
    assert len(changed) >= 15 and all(r["turn"] for r in got["rows"])
    for r in changed:
        assert r["why"] and r["was"]["until"] == "2027-01-02", r["id"]
        for part in (*plans.PARTS, "exit"):
            if part in r["was"]:
                assert r["was"][part] != r[part] and "{" not in str([x["text"] if isinstance(x, dict) else x for x in r["was"][part]]), (r["id"], part)
    csp = next(r for r in got["rows"] if r["id"] == "csp")
    assert "1.5% of the strike" in csp["when"][1] + csp["when"][2] + csp["when"][0] and "1% of the strike" in " ".join(csp["was"]["when"])
