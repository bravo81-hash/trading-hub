"""C7 Review API: demo GETs, live 'missing' states, token protection on every POST, and the OptionStrat import."""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import security
from trading_hub.review import trades as TR

H = {"X-Hub-Token": security.TOKEN}
POSTS = ["/journal/import", "/journal/note", "/journal/settings", "/journal/tag", "/journal/ticket", "/journal/ticket/delete",
         "/journal/override", "/journal/override/delete", "/journal/review", "/journal/plan", "/optionstrat/import",
         "/backtest/run", "/scoreboard/call"]


@pytest.fixture
def c():
    return TestClient(app, base_url="http://localhost:8800")


@pytest.mark.parametrize("route", POSTS)
def test_every_post_needs_the_token(c, route):
    assert c.post("/api/review" + route, json={"demo": True}).status_code == 403
    assert c.post("/api/review" + route, json={"demo": True}, headers={"X-Hub-Token": "nope"}).status_code == 403


def test_routes_are_mounted(c):
    paths = set(app.openapi()["paths"])
    assert {"/api/review/journal", "/api/review/evidence", "/api/review/backtest", "/api/review/scoreboard",
            "/api/review/track", "/api/review/learn", "/api/review/quiz"} <= paths
    assert all("/api/review" + p in paths for p in POSTS)


def test_demo_journal_has_every_view(c):
    j = c.get("/api/review/journal?demo=true").json()
    assert j["demo"] is True and j["status"] == "ok"
    assert len(j["journal"]["book"]) >= 40 and j["journal"]["nav_now"] == {"MGN": 250000}
    v = j["views"]
    assert {"overview", "edge", "confidence", "discipline", "risk", "behaviour"} <= set(v)
    assert c.get("/api/review/journal/due?demo=true").json()["demo"] is True


def test_demo_views_answer(c):
    ev = c.get("/api/review/evidence?demo=true").json()
    assert ev["status"] == "ok" and ev["evidence"]["n"] > 10
    sb = c.get("/api/review/scoreboard?demo=true").json()
    assert sb["demo"] is True and sb["status"] == "ok" and "calls" in sb["scoreboard"]
    tr = c.get("/api/review/track?demo=true&horizon=20").json()
    assert tr["demo"] is True and tr["status"] == "ok"
    assert {"calls", "grades", "structurer", "cards", "income", "horizon"} <= set(tr["track"])
    assert tr["track"]["horizon"] == 20
    assert c.get("/api/review/track?demo=true&horizon=7").status_code == 422
    ln = c.get("/api/review/learn?demo=true&pattern=BRK26").json()
    assert ln["demo"] is True and ln["pattern"] == "BRK26" and ln["status"] == "ok" and "summary" in ln
    assert c.get("/api/review/learn?pattern=NOPE").status_code == 422
    qz = c.get("/api/review/quiz?demo=true&n=5").json()
    assert qz["demo"] is True and 0 < len(qz["cases"]) <= 5
    assert all({"ticker", "date", "answer", "code"} <= set(x) for x in qz["cases"])


def test_live_views_say_missing_without_inputs(c):
    j = c.get("/api/review/journal").json()
    assert j["demo"] is False and j["status"] == "missing"
    bt = c.get("/api/review/backtest").json()
    assert bt["status"] == "missing"
    assert c.post("/api/review/backtest/run", json={}, headers=H).status_code == 409   # no index history in a fresh hub


def test_post_with_token_writes_demo_only(c):
    r = c.post("/api/review/journal/note", json={"key": "DEMO MGN#101", "note": "held to target", "demo": True}, headers=H)
    assert r.status_code == 200
    j = c.get("/api/review/journal?demo=true").json()
    assert any(t.get("note") == "held to target" for t in j["journal"]["trades"] if t["key"] == "DEMO MGN#101")
    live = c.get("/api/review/journal/export").json()
    assert not live.get("notes")
    s = c.post("/api/review/scoreboard/call", json={"mine": "quiet", "demo": True}, headers=H)
    assert s.status_code == 200 and s.json()["mine"] == "quiet"
    assert c.post("/api/review/scoreboard/call", json={"mine": "maybe", "demo": True}, headers=H).status_code == 422


def _sheet(json_dates=False):
    d = (lambda x: x.isoformat()) if json_dates else (lambda x: x)
    hdr = [["All expired"] + [None] * 18, ["Name", "Return", "P/L", "Created", "Closed"] + [None] * 13 + ["Group"]]
    c0 = dt.datetime(2026, 3, 2, 6, 30)  # naive Sydney, as OptionStrat wrote it
    return hdr + [["SPX TE May", 0.05, 150.0, d(c0), d(c0 + dt.timedelta(days=9))] + [None] * 13 + ["TE"],
                  ["SMSF.RUT TZ Apr", -0.02, -60.0, d(c0), d(c0 + dt.timedelta(days=4))] + [None] * 13 + ["TZ"],
                  ["no dates", 1.0, 1.0, None, None] + [None] * 14]


def test_optionstrat_plain_row_parser_needs_no_openpyxl():
    out = TR.parse_optionstrat_rows(_sheet())
    assert [t["underlying"] for t in out] == ["SPX", "RUT"]
    assert out[0]["pnl"] == 150.0 and out[0]["ret_pct"] == pytest.approx(5.0) and out[0]["group"] == "TE"
    assert all(isinstance(t["opened"], dt.date) for t in out)
    assert TR.parse_optionstrat_rows(_sheet()[:2]) == []


def test_optionstrat_import_from_rows_replaces(c):
    body = {"rows": _sheet(json_dates=True)}
    r = c.post("/api/review/optionstrat/import", json=body, headers=H).json()
    assert r["ok"] and r["rows"] == 2
    r = c.post("/api/review/optionstrat/import", json=body, headers=H).json()
    assert r["rows"] == 2   # re-import replaces, no duplicates
    assert c.post("/api/review/optionstrat/import", json={}, headers=H).status_code == 422
    ev = c.get("/api/review/evidence").json()
    assert ev["demo"] is False and ev["source"]["optionstrat"]
    assert ev["status"] == "missing"   # no index history yet in a fresh hub: said, not guessed
