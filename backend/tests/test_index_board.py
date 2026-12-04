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
    assert r["parts"]["edge"]["basis"] == "model" and r["parts"]["history"]["basis"] == "model, checked"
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


def test_bwb_legs_are_read_against_the_smile():
    _chain()
    b = client.get("/api/index/board").json()
    r = next(r for r in b["rows"] if r["family"] == "a14")
    v = r["value"]
    assert v["status"] in ("ok", "missing") and len(v["legs"]) == len(r["legs"]) and "heuristic" in v["basis"]
    for lg in v["legs"]:
        assert lg["tag"] in (None, "rich", "cheap", "fair")
        if lg["tag"] in ("rich", "cheap"):
            assert lg["good"] == ((lg["tag"] == "rich") == (lg["qty"] < 0))
    assert all(x["value"] is None for x in b["rows"] if x["family"] not in board.BWB)


def test_smile_fit_flags_a_bumped_quote():
    sb = {"spot": 100.0, "rows": []}
    for k in range(80, 101, 2):
        iv = 0.20 + 0.5 * (1 - k / 100) ** 2 + (0.02 if k == 90 else 0)
        sb["rows"].append({"expiry": "20270115", "strike": float(k), "right": "P", "iv": iv, "dte": 30, "fwd": 100.0})
    v = board.leg_value(sb, [{"qty": -2, "strike": 90.0, "right": "P", "expiry": "20270115"},
                             {"qty": 1, "strike": 94.0, "right": "P", "expiry": "20270115"}])
    assert v["legs"][0]["tag"] == "rich" and v["legs"][0]["good"] is True and v["legs"][0]["diff"] > 1.5
    assert v["legs"][1]["tag"] == "fair"
    assert board.leg_value(None, [])["status"] == "missing"


def _row(fam, score, kind="x", blocked=False, gates=()):
    parts = {"edge": {"label": "Expected P&L per day held", "points": score * 0.3, "out_of": 35}}
    return {"family": fam, "score": score, "kind": kind, "sym": "SPX", "strikes": "1/2/3", "blocked": blocked,
            "gates": list(gates), "parts": parts}


def test_why_not_bwb_names_the_gap_or_the_reason():
    assert board.why_not_bwb([_row("a14", 80)], [], {}) is None
    s = board.why_not_bwb([_row("put_cal", 70, "Put calendar"), _row("a14", 60, "A14 put BWB")], [], {})
    assert "scores 60 vs 70" in s and "expected p&l" in s
    s = board.why_not_bwb([_row("put_cal", 70), _row("f49", 50, gates=[{"name": "quoted", "ok": False}])], [], {})
    assert "gate fails: quoted" in s
    s = board.why_not_bwb([_row("fly", 70)], [{"family": "a14", "why": "no quotes"}], {})
    assert s.startswith("No BWB today: no quotes")


def test_regime_alert_when_band_worsens(monkeypatch):
    import numpy as np
    D = {"vix": np.array([20.0]), "vix3m": np.array([19.0])}  # 1.05: backwardation
    rows = [{"open": True, "strategy": "A14", "ivts": 0.85, "name": "A14 SPX", "ticker": "SPX", "entry_us": "2026-11-20"},
            {"open": True, "strategy": "A14", "ivts": 1.02, "name": "old", "ticker": "SPX", "entry_us": "2026-11-20"},
            {"open": False, "strategy": "F49", "ivts": 0.80, "name": "closed"},
            {"open": True, "strategy": "TimeEdge", "ivts": 0.80, "name": "cal"}]
    monkeypatch.setattr(S, "journal", lambda st: {"rows": rows, "status": "ok"})
    a = board.regime_alerts(state.get(), D)
    assert [x["name"] for x in a["alerts"]] == ["A14 SPX"] and a["alerts"][0]["to"] == "Backwardation"
    assert board.regime_alerts(state.get(), None)["status"] == "missing"


def test_backtest_weights_and_a14_vol_gates():
    assert board.WEIGHTS == {"edge": 15, "pop": 0, "theta": 30, "history": 35, "fit": 20}

    class St:
        def __init__(self, d):
            self.d = d

        def dseries(self, s):
            import pandas as pd
            if s not in self.d:
                raise KeyError(s)
            return pd.Series([self.d[s]])
    g = {x["name"]: x for x in board._a14_vol_gates(St({"VIX9D": 15.0, "VIX": 16.0, "SKEW": 125.0}))}
    assert g["VIX9D/VIX"]["ok"] is True and g["SKEW index"]["ok"] is None and g["SKEW index"]["warn"] is True
    g = {x["name"]: x for x in board._a14_vol_gates(St({"VIX9D": 17.0, "VIX": 16.0, "SKEW": 110.0}))}
    assert g["VIX9D/VIX"]["ok"] is False and g["SKEW index"]["warn"] is False
    g = {x["name"]: x for x in board._a14_vol_gates(St({}))}  # missing is missing, never a pass
    assert g["VIX9D/VIX"]["ok"] is None and "no VIX9D" in g["VIX9D/VIX"]["rule"] and g["SKEW index"]["warn"] is False
