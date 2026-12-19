"""Visual Lab live-positions bridge (19 Dec 2026): GET /api/desk/live-positions is read-only, reuses the cached
PositionsCache, and the Desk page / Manage rows wire it in the same tab."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trading_hub import state, workspaces as W
from trading_hub.app import app
from trading_hub.desk import live_positions as LP

REPO = Path(__file__).resolve().parents[2]
DESK = REPO / "backend" / "trading_hub" / "static" / "desk.html"
WS = REPO / "frontend" / "src" / "workspaces" / "Workspaces.tsx"


@pytest.fixture
def client():
    W.invalidate()
    with TestClient(app, base_url="http://localhost:8800") as c:
        yield c
    W.invalidate()


@pytest.fixture
def demo_book(hub_root):
    dst = hub_root / "c3_book.json"
    shutil.copy(REPO / "backend" / "tests" / "fixtures" / "c3_book.json", dst)
    (hub_root / "settings.local.yaml").write_text(
        f"tws:\n  autoconnect: false\nlegacy:\n  enabled: false\nrisk:\n  demo_inputs: {dst}\n")
    state.reset()
    W.invalidate()


def test_empty_when_nothing_loaded(client):
    r = client.get("/api/desk/live-positions")
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "empty" and j["trades"] == [] and j["spot_live"] is False


def test_demo_book_normalised_with_marks_greeks_flags_and_aliases(client, demo_book):
    resp = client.get("/api/desk/live-positions")
    j = resp.json()
    assert j["status"] == "ok" and j["demo"] is True and j["spot_live"] is False
    by = {t["trade_id"]: t for t in j["trades"]}
    manage = {r["id"] for k in ("index", "stocks")
              for r in client.get(f"/api/workspaces/{k}/manage").json()["rows"]}
    assert set(by) == manage, "trade_id must match the Manage row id 1:1"
    t = by["MGN#101"]
    for k in ("underlying", "account", "strategy", "strategy_key", "lots", "dte", "dit", "spot", "spot_live",
              "open_net", "mark_net", "pnl_now", "pnl_pct", "margin", "greeks", "flags", "plan_summary", "legs"):
        assert k in t, k
    assert t["account"] in ("MGN", "SMSF") and t["strategy_key"] == "bwb" and t["lots"] == 1
    assert set(t["greeks"]) == {"delta", "gamma", "theta", "vega"}
    assert t["flags"] and all(f["kind"] in {"PT", "SL", "EXIT", "ADJUST", "REGIME", "DTE", "HOLD"} for f in t["flags"])
    assert t["pnl_now"] == pytest.approx(270.0)
    assert [lg["mark"] for lg in t["legs"]] == [52.4, 33.1, 14.9]
    assert all(set(lg) >= {"qty", "strike", "right", "expiry", "dte", "entry", "mark", "mark_source"} for lg in t["legs"])
    f49 = by["SMSF#404"]
    assert any(lg["mark"] is None and lg["mark_source"] == "missing" for lg in f49["legs"])
    assert not re.search(r"\b(?:DU|DF|U|F)\d{5,}\b", resp.text)


def test_manage_flags_match(client, demo_book):
    j = client.get("/api/desk/live-positions").json()
    rows = {r["id"]: r for r in client.get("/api/workspaces/index/manage").json()["rows"]}
    for t in j["trades"]:
        assert [f["kind"] for f in t["flags"]] == [f["kind"] for f in rows[t["trade_id"]]["flags"]]


def test_bwb_lots_use_gcd():
    assert LP.lots_of([{"qty": 1}, {"qty": -2}, {"qty": 1}]) == 1
    assert LP.lots_of([{"qty": 2}, {"qty": -4}, {"qty": 2}]) == 2
    assert LP.lots_of([]) == 1


def test_strategy_keys():
    bwb = [{"qty": 1, "right": "P", "strike": 6600, "expiry": "2026-10-30"},
           {"qty": -2, "right": "P", "strike": 6500, "expiry": "2026-10-30"},
           {"qty": 1, "right": "P", "strike": 6350, "expiry": "2026-10-30"}]
    assert LP.strategy_key("A14", "SPX A14 1 LOT", bwb) == "bwb"
    assert LP.strategy_key(None, None, bwb) == "bwb"
    trap111 = [{"qty": 1, "right": "P", "strike": 575, "expiry": "2027-01-15"},
               {"qty": -1, "right": "P", "strike": 570, "expiry": "2027-01-15"},
               {"qty": -1, "right": "P", "strike": 540, "expiry": "2027-01-15"}]
    trap112 = [dict(trap111[0]), dict(trap111[1]), {**trap111[2], "qty": -2}]
    assert LP.strategy_key(None, "QQQ 1-1-1", trap111) == "111"
    assert LP.strategy_key(None, None, trap111) == "111"
    assert LP.strategy_key(None, "SPY 112 trap", trap112) == "111"
    assert LP.strategy_key(None, None, trap112) == "111"
    pmcc = [{"qty": 1, "right": "C", "strike": 110, "expiry": "2027-12-17"},
            {"qty": -1, "right": "C", "strike": 125, "expiry": "2027-01-15"}]
    assert LP.strategy_key(None, "DIS PMCC", pmcc) == "pmcc"
    zebra = [{"qty": 2, "right": "C", "strike": 175, "expiry": "2027-01-15"},
             {"qty": -1, "right": "C", "strike": 185, "expiry": "2027-01-15"}]
    assert LP.strategy_key(None, None, zebra) == "zebra"
    pmcc_nameless = [dict(pmcc[0]), dict(pmcc[1])]
    assert LP.strategy_key(None, None, pmcc_nameless) == "pmcc"
    call_cal = [{"qty": 1, "right": "C", "strike": 120, "expiry": "2027-03-19"},
                {"qty": -1, "right": "C", "strike": 120, "expiry": "2027-01-15"}]
    assert LP.strategy_key(None, None, call_cal) == "calendar"
    vertical = [{"qty": 1, "right": "C", "strike": 110, "expiry": "2027-01-15"},
                {"qty": -1, "right": "C", "strike": 120, "expiry": "2027-01-15"}]
    assert LP.strategy_key(None, None, vertical) == "other"
    back_ratio = [{"qty": 2, "right": "C", "strike": 195, "expiry": "2027-01-15"},
                  {"qty": -1, "right": "C", "strike": 185, "expiry": "2027-01-15"}]
    assert LP.strategy_key(None, None, back_ratio) != "zebra"
    bear_zebra = [{"qty": 2, "right": "P", "strike": 195, "expiry": "2027-01-15"},
                  {"qty": -1, "right": "P", "strike": 185, "expiry": "2027-01-15"}]
    assert LP.strategy_key(None, None, bear_zebra) == "zebra"
    put_diag = [{"qty": 1, "right": "P", "strike": 120, "expiry": "2027-03-19"},
                {"qty": -1, "right": "P", "strike": 110, "expiry": "2027-01-15"}]
    assert LP.strategy_key(None, None, put_diag) == "other"
    assert LP.strategy_key(None, "SPY Put Diagonal", put_diag) == "other"   # the name must not make it a PMCC
    assert LP.strategy_key(None, "X CSP", [{"qty": -1, "right": "P", "strike": 100, "expiry": "2027-01-15"}]) == "wheel"


def test_raw_account_ids_are_masked():
    assert LP._safe_alias("U1234567") == "[account]"
    assert LP._safe_text("trade U1234567 x") == "trade [account] x"
    assert LP._safe_alias("SMSF") == "SMSF"


def test_desk_page_bridge_markup_and_same_tab():
    html = DESK.read_text(encoding="utf-8")
    assert 'class="hub-ws-nav"' in html
    assert 'id="vl-sync-hub-btn"' in html and "Sync from Hub" in html
    assert html.index('id="vl-sync-hub-btn"') < html.index('id="vl-upload-btn"')
    assert "/api/desk/live-positions" in html and "get('vislab')" in html
    assert "Upload ONE CSV" in html
    assert "nakedQty" in html and "entryMissing" in html and "real hub marks" not in html
    internal_blank = [a for a in re.findall(r"<a\b[^>]*>", html)
                      if 'target="_blank"' in a and re.search(r'href="/', a)]
    assert internal_blank == [], internal_blank
    ws = WS.read_text(encoding="utf-8")
    assert "/desk?vislab=${encodeURIComponent(r.id)}" in ws
    assert 'target="_blank"' not in ws


def test_index_split_matches_manage():
    assert W.INDEX_UNDERLYINGS == ("SPX", "RUT", "SPXW", "RUTW", "XSP")
    assert not hasattr(LP, "INDEX_UND")
