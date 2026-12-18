"""Regression tests for single-tab navigation, calm snapshot keys, and single-symbol Index scans (SPX / RUT / FLY)."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trading_hub import snapshot, state, workspaces as W
from trading_hub.api import index as I
from trading_hub.app import app
from trading_hub.core import security
from trading_hub.index import a14
from trading_hub.index import service as S

REPO = Path(__file__).resolve().parents[2]
H = {"X-Hub-Token": security.TOKEN}


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    from trading_hub.desk import heads
    monkeypatch.setattr(heads, "stale", lambda st: False)
    monkeypatch.setattr(snapshot, "BACKGROUND", False)
    W.set_override("all", None)
    yield
    W.set_override("all", None)


@pytest.fixture()
def client():
    return TestClient(app, base_url="http://localhost:8800")


def _allow_index(monkeypatch):
    monkeypatch.setattr(W, "regime", lambda st: {
        "index": {"state": "allowed", "why": "ok", "families": []},
        "stocks": {"state": "allowed", "why": "ok", "families": []},
    })
    monkeypatch.setattr(W, "tws_status", lambda st: {"connected": True, "label": "LIVE", "detail": None})


def test_scan_spx_fetches_only_spx(client, monkeypatch):
    _allow_index(monkeypatch)
    idx_calls, fly_calls = [], []

    async def fake_idx(dte_min=7, dte_max=110, symbols=None):
        idx_calls.append(tuple(symbols) if symbols else None)
        return {"ts": "2026-12-19T15:00:00-05:00", "symbols": {"SPX": {"spot": 6000.0, "quotes": 10}}, "missing": [], "vol": {}}

    async def fake_fly(strategy, account=None):
        fly_calls.append((strategy, account))
        return {}

    monkeypatch.setattr(I, "refresh_index_chain", fake_idx)
    monkeypatch.setattr(I, "refresh_fly_chain", fake_fly)
    res = client.post("/api/workspaces/index/scan", json={"sym": "SPX", "account": "MGN"}, headers=H)
    assert res.status_code == 200, res.text
    d = res.json()
    assert idx_calls == [("SPX",)]
    assert fly_calls == []
    assert d["fetched"] == ["SPX"]
    assert d["scanned_sym"] == "SPX"
    assert "SPX fetched" in d["chain_source"]


def test_scan_rut_fetches_only_rut(client, monkeypatch):
    _allow_index(monkeypatch)
    idx_calls, fly_calls = [], []

    async def fake_idx(dte_min=7, dte_max=110, symbols=None):
        idx_calls.append(tuple(symbols) if symbols else None)
        return {"ts": "2026-12-19T15:00:00-05:00", "symbols": {"RUT": {"spot": 2300.0, "quotes": 10}}, "missing": [], "vol": {}}

    async def fake_fly(strategy, account=None):
        fly_calls.append((strategy, account))
        return {}

    monkeypatch.setattr(I, "refresh_index_chain", fake_idx)
    monkeypatch.setattr(I, "refresh_fly_chain", fake_fly)
    res = client.post("/api/workspaces/index/scan", json={"sym": "RUT", "account": "MGN"}, headers=H)
    assert res.status_code == 200, res.text
    d = res.json()
    assert idx_calls == [("RUT",)]
    assert fly_calls == []
    assert d["fetched"] == ["RUT"]
    assert d["scanned_sym"] == "RUT"


def test_scan_fly_fetches_only_fly_for_selected_account(client, monkeypatch):
    _allow_index(monkeypatch)
    idx_calls, fly_calls = [], []

    async def fake_idx(dte_min=7, dte_max=110, symbols=None):
        idx_calls.append(symbols)
        return {}

    async def fake_fly(strategy, account=None):
        fly_calls.append((strategy, account))
        return {}

    monkeypatch.setattr(I, "refresh_index_chain", fake_idx)
    monkeypatch.setattr(I, "refresh_fly_chain", fake_fly)
    res = client.post("/api/workspaces/index/scan", json={"sym": "FLY", "account": "SMSF"}, headers=H)
    assert res.status_code == 200, res.text
    d = res.json()
    assert idx_calls == []
    assert fly_calls == [(s, "SMSF") for s in W.FLY_FAMILIES]
    assert d["fetched"] == list(W.FLY_FAMILIES)
    assert d["scanned_sym"] == "FLY"


def test_scan_rejects_unknown_symbol(client):
    res = client.post("/api/workspaces/index/scan", json={"sym": "QQQ", "account": "MGN"}, headers=H)
    assert res.status_code == 422


def test_refresh_index_chain_single_symbol_preserves_other_symbol(monkeypatch):
    """Scanning SPX only must keep the last saved RUT chain in the store (and vice versa)."""
    from trading_hub.market import chain as MC
    st = state.get()
    store = S.store_of(st)
    a14.save_chain(store, {
        "ts": "2026-12-19T14:00:00-05:00",
        "symbols": {
            "SPX": {"spot": 5990.0, "rows": [{"strike": 5900.0}]},
            "RUT": {"spot": 2310.0, "rows": [{"strike": 2250.0}]},
        },
        "missing": [],
        "vol": {"VIX": 15.0, "VIX9D": 14.0, "VIX3M": 17.5},
    })

    class DummyChain:
        def __init__(self, tws):
            pass

        async def level(self, sym):
            return {"VIX": 15.2, "VIX9D": 14.1, "VIX3M": 17.6}[sym]

    seen_syms = []

    async def fake_fetch(chain, symbols, dte_min, dte_max, now):
        seen_syms.append(tuple(symbols))
        return {
            "ts": "2026-12-19T15:05:00-05:00",
            "symbols": {"SPX": {"spot": 6010.0, "rows": [{"strike": 5950.0}]}},
            "missing": [],
        }

    monkeypatch.setattr(MC, "TwsChain", DummyChain)
    monkeypatch.setattr(a14, "fetch_chain", fake_fetch)
    out = asyncio.run(I.refresh_index_chain(symbols=("SPX",)))
    assert seen_syms == [("SPX",)]
    assert out["requested"] == ["SPX"]
    assert list(out["symbols"].keys()) == ["SPX"]
    saved = a14.load_chain(store)
    assert saved["symbols"]["SPX"]["spot"] == 6010.0
    assert saved["symbols"]["RUT"]["spot"] == 2310.0


def test_unchanged_positions_cycle_does_not_rebuild_snapshot():
    """Repeated 30 s positions polls with identical legs/ONE file must keep snapshot.key stable."""
    st = state.get()
    base = {
        "captured_at": "2026-12-19T15:00:00-05:00",
        "legs": [{"account": "MGN", "symbol": "SPX", "secType": "OPT", "expiry": "20270115", "strike": 5900.0, "right": "P", "qty": -2}],
        "one": {"file": "export.csv", "source_mtime": 1700000000.0},
        "fills_today": [],
    }
    st.extras["positions"] = dict(base)
    st.fresh.ok("one_report", "export.csv")
    k1 = snapshot.key(st)
    # New dict object with identical content and fresher one_report last_ok timestamp: key must stay identical
    st.extras["positions"] = {**base, "captured_at": "2026-12-19T15:00:30-05:00", "legs": [dict(base["legs"][0])]}
    st.fresh.ok("one_report", "export.csv")
    k2 = snapshot.key(st)
    assert k2 == k1

    # An actual position change must move the key immediately
    changed_leg = {**base["legs"][0], "qty": -1}
    st.extras["positions"] = {**base, "legs": [changed_leg]}
    k3 = snapshot.key(st)
    assert k3 != k1


def test_no_target_blank_on_internal_workspace_navigation():
    top_bar = (REPO / "frontend" / "src" / "shell" / "TopBar.tsx").read_text(encoding="utf-8")
    workspaces = (REPO / "frontend" / "src" / "workspaces" / "Workspaces.tsx").read_text(encoding="utf-8")
    assert 'target="_blank"' not in top_bar
    assert 'target="_blank"' not in workspaces
    assert "Scan FLY" in workspaces


def test_desk_page_has_same_tab_links_back_to_workspaces(client):
    """/desk is a standalone page: it must link back to Markets, Index, Stocks and the Full Hub in the same tab."""
    import re
    html = (REPO / "backend" / "trading_hub" / "static" / "desk.html").read_text(encoding="utf-8")
    m = re.search(r'<nav class="hub-ws-nav"[^>]*>(.*?)</nav>', html, re.S)
    assert m, "desk.html has no workspace navigation strip"
    nav = m.group(1)
    for href in ("/markets", "/index", "/stocks", "/#session"):
        assert f'href="{href}"' in nav, href
    assert 'href="/desk"' in nav and 'aria-current="page"' in nav
    assert "_blank" not in nav
    served = client.get("/desk")
    assert served.status_code == 200 and 'class="hub-ws-nav"' in served.text


def test_html_entry_pages_are_not_cached_but_hashed_assets_are(client):
    """19 Dec: /desk and the SPA index.html revalidate on every load; hashed /assets bundles keep normal caching."""
    d = client.get("/desk")
    assert d.status_code == 200 and d.headers.get("cache-control") == "no-cache"
    if (REPO / "frontend" / "dist" / "index.html").exists():
        for p in ("/", "/markets", "/index", "/stocks"):
            r = client.get(p)
            assert r.status_code == 200 and r.headers.get("cache-control") == "no-cache", p
        assets = sorted((REPO / "frontend" / "dist" / "assets").glob("*.js"))
        if assets:
            a = client.get("/assets/" + assets[0].name)
            assert a.status_code == 200 and a.headers.get("cache-control") != "no-cache"
