"""11 Dec 2026, "make every tab agree": every decision route reads ONE snapshot.

Fails if any two routes report a different value for the same field (snapshot id, VIX, VIX3M, VIX/VIX3M, VIX9D/VIX,
family sizes, strategy cards, the day's verdict) in the same snapshot, with a live chain and with closes only.
"""
import asyncio

import market_fixture
import pytest
from fastapi.testclient import TestClient
from test_index_a14 import FakeChain

from trading_hub import snapshot, state
from trading_hub.app import app
from trading_hub.core import clock
from trading_hub.index import a14, board
from trading_hub.index import service as S

client = TestClient(app, base_url="http://localhost:8800")
ROUTES = ["/api/market/readiness", "/api/index/board", "/api/session/check", "/api/session/enter", "/api/index/pick",
          "/api/decision", "/api/index/strategy-map"]


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    from trading_hub.desk import heads
    monkeypatch.setattr(heads, "stale", lambda st: False)


def _seed(live: bool):
    st = state.get()
    store = S.store_of(st)
    market_fixture.load_store(store)
    b = asyncio.run(a14.fetch_chain(FakeChain(), symbols=("SPX",), now=clock.now_et()))
    if live:  # a chain from this session, with the VIX levels it read (different from every close)
        b["ts"] = clock.now_et().isoformat(timespec="seconds")
        b["vol"] = {"VIX": 21.3, "VIX3M": 22.9, "VIX9D": 19.8}
    else:     # a chain from an old session: its levels must never be used
        b["ts"] = "2026-11-20T15:00:00-05:00"
        b["vol"] = {"VIX": 99.0, "VIX3M": 50.0, "VIX9D": 77.0}
    a14.save_chain(store, b)
    S.clear_cache()
    snapshot.reset()


def _get(r):
    res = client.get(r)
    assert res.status_code == 200, (r, res.text[:400])
    return res.json()


def _close(a, b):
    return a is None and b is None or (a is not None and b is not None and abs(a - b) < 5e-3)


@pytest.mark.parametrize("live", [True, False])
def test_every_route_reports_the_same_snapshot(live):
    _seed(live)
    out = {r: _get(r) for r in ROUTES}
    V = out["/api/decision"]["vol"]
    assert V["src"] == ("live" if live else "close")
    if live:
        assert V["vix"] == 21.3 and V["vix3m"] == 22.9 and _close(V["front"], 19.8 / 21.3)
    else:
        assert V["vix"] != 99.0 and V["vix3m"] != 50.0

    # one snapshot id everywhere it is reported
    ids = {r: (b.get("snapshot") or {}).get("id") for r, b in out.items()}  # strategy map included (12 Dec)
    assert len(set(ids.values())) == 1 and None not in ids.values(), ids

    # one VIX / VIX3M / term / front
    rd = out["/api/market/readiness"]
    ctx = out["/api/index/board"]["context"]
    sm = out["/api/index/strategy-map"]["now"]
    chk = out["/api/session/check"]["vol"]
    terms = {"readiness": rd.get("ivts"), "board": ctx.get("term"), "session": chk["term"], "decision": V["term"],
             "strategy_map": sm["term"]}
    assert all(_close(t, V["term"]) for t in terms.values()), terms
    assert _close(rd.get("front"), V["front"]) and _close(ctx.get("vix"), V["vix"]) and _close(sm["vix"], V["vix"])
    assert _close(ctx.get("vix3m"), V["vix3m"]) and _close(sm["vix3m"], V["vix3m"])
    assert _close(sm["front"], V["front"])
    p = out["/api/index/pick"]
    if p.get("status") == "ok":
        assert _close(p["vol"]["term"], V["term"])
        assert p["pick"] is None  # the model's own #1 is detail ("model_pick"), never a second pick

    # one set of cards, sizes and one verdict
    def cards(body):
        return [(c["id"], c["state"], c.get("size")) for c in body["cards"]]
    dec = out["/api/decision"]
    for r in ("/api/index/board", "/api/session/enter", "/api/index/pick"):
        if out[r].get("cards") is not None:
            assert cards(out[r]) == cards(dec), r
            assert out[r]["verdict"] == dec["verdict"], r
    assert out["/api/session/check"]["verdict"] == dec["verdict"]
    assert [(c["id"], (c.get("row") or {}).get("id")) for c in out["/api/session/enter"]["cards"]] == \
           [(c["id"], c["row_id"]) for c in dec["cards"]]
    assert rd.get("size") == dec["readiness"]["size"]


def test_impossible_quotes_are_rejected():
    m = {"max_loss": 1.0, "pop": 1.0, "exp_pnl": 50.0}
    legs = [{"right": "C", "strike": 7425.0, "qty": -1, "mid": 60.0}, {"right": "C", "strike": 7425.0, "qty": 1, "mid": 3.0}]
    assert board.impossible("call_cal", legs, {**m, "cost": -6309.0})
    assert board.impossible("a14", [{"right": "P", "strike": 5900.0, "qty": 1, "mid": -0.5}], {"max_loss": 900.0, "pop": 0.6})
    assert board.impossible("a14", [{"right": "P", "strike": 5900.0, "qty": 1, "mid": 4.0}], {"max_loss": 900.0, "pop": 0.6}) is None


def test_snapshot_key_moves_with_each_positions_and_risk_cycle():
    """12 Dec (Gemini on #92): a counter per cycle, never id() of a dict (in-place changes, reused addresses)."""
    st = state.get()
    k0 = snapshot.key(st)
    st.extras["positions_rev"] = st.extras.get("positions_rev", 0) + 1
    k1 = snapshot.key(st)
    st.extras["risk_rev"] = st.extras.get("risk_rev", 0) + 1
    k2 = snapshot.key(st)
    assert k0 != k1 != k2 and k0 != k2


def test_rule_cards_pick_follows_the_snapshot(monkeypatch):
    """12 Dec (Gemini on #92): a new snapshot is a new pick, so its vol and gates can't lag the verdict stamped on it."""
    from trading_hub.api import index as api_index
    _seed(True)
    a = _get("/api/index/pick")
    calls = []
    real = api_index._pick_compute
    monkeypatch.setattr(api_index, "_pick_compute", lambda *a_, **k: calls.append(1) or real(*a_, **k))
    st = state.get()
    st.extras["risk_rev"] = st.extras.get("risk_rev", 0) + 1   # a new risk cycle: a new snapshot, same chain
    b = _get("/api/index/pick")
    assert b["snapshot"]["id"] != a["snapshot"]["id"]
    assert calls, "the pick was served from the old snapshot's cache"
    if b.get("status") == "ok":
        assert _close(b["vol"]["term"], b["snapshot"]["vol"]["term"])
