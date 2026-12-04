"""4 Dec Index board: every structure on one 0-100 score, missing parts left out (never 0), 5-step risk graph."""
import asyncio

from fastapi.testclient import TestClient
from test_index_a14 import FakeChain, NOW
from test_index_fly import NOW as FNOW
from test_index_fly import FakeStore

from trading_hub import state
from trading_hub.app import app
from trading_hub.index import a14, board
from trading_hub.index import service as S
from trading_hub.index.fly import engine
from trading_hub.market.store import Store

client = TestClient(app, base_url="http://localhost:8800")


def _chain():
    st = state.get()
    a14.save_chain(Store(st.con, st.lock), asyncio.run(a14.fetch_chain(FakeChain(), symbols=("SPX", "RUT"), now=NOW)))
    S.clear_cache()


def test_no_chain_is_missing_with_a_reason():
    b = client.get("/api/index/board").json()
    assert b["status"] == "missing" and "chain" in b["why"] and b["rows"] == []


def test_board_ranks_every_row_on_one_scale_and_draws_five_lines():
    _chain()
    b = client.get("/api/index/board").json()
    assert b["status"] == "ok" and {r["family"] for r in b["rows"]} >= {"a14", "f49"}
    scores = [r["score"] for r in b["rows"]]
    assert scores == sorted(scores, reverse=True) and all(0 <= s <= 100 for s in scores)
    r = b["rows"][0]
    # no backtest data here: history is missing, shown as None and left out of the total, never scored 0
    assert r["parts"]["history"]["points"] is None and r["parts"]["history"]["raw"] is None
    assert abs(sum(p["out_of"] for p in r["parts"].values() if p["out_of"] is not None) - 100) < 0.5
    assert r["parts"]["edge"]["basis"] == "model" and r["parts"]["history"]["basis"] == "validated"
    assert r["legs"] and r["max_loss"] > 0 and 0 <= r["pop"] <= 1
    assert b["heat"]["cols"] and all(len(x["cells"]) == len(b["heat"]["cols"]) for x in b["heat"]["rows"])
    assert [p["group"] for p in b["picks"]] == ["a14", "f49", "fly", "cal"]
    g = client.get("/api/index/board/graph", params={"id": r["id"]}).json()
    assert g["status"] == "ok" and [s["label"] for s in g["steps"]][0] == "T+0" and g["steps"][-1]["label"] == "Expiry"
    assert client.get("/api/index/board/graph", params={"id": "nope"}).json()["status"] == "missing"


def test_fly_scanners_join_the_same_list(monkeypatch):
    _chain()
    real = engine.scan
    monkeypatch.setattr(engine, "scan", lambda strat, store, *a, **k: real(strat, FakeStore(), {}, "MGN", None, now=FNOW))
    st = state.get()
    b = board.build(st, "MGN", now=NOW)
    fams = {r["family"] for r in b["rows"]}
    assert {"fly", "put_bwb", "put_cal", "call_cal"} <= fams, fams
    cal = next(r for r in b["rows"] if r["family"] == "put_cal")
    assert len({lg["expiry"] for lg in cal["legs"]}) == 2 and cal["parts"]["history"]["v"] is None
    assert board.graph(cal["id"], now=NOW)["status"] == "ok"


def test_weights_come_from_settings():
    w = board.weights({"index": {"board": {"weights": {"edge": 50}}}})
    assert w["edge"] == 50 and w["pop"] == board.WEIGHTS["pop"]
