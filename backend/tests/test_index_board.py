"""4 Dec Index board: every structure on one 0-100 score, missing parts left out (never 0), 5-step risk graph."""
import asyncio

import pytest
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
    # no backtest data here: history is missing, shown as None (never scored 0) and counted at a quarter of its weight
    assert r["parts"]["history"]["points"] is None and r["parts"]["history"]["raw"] is None
    assert r["unmeasured"] == ["history"] and r["parts"]["history"]["neutral"] == 8.75 and r["measured_pct"] == 65
    assert abs(sum(p["out_of"] for p in r["parts"].values() if p["out_of"] is not None) - 100) < 0.5
    assert r["parts"]["edge"]["basis"] == "model" and r["parts"]["history"]["basis"] == "model, checked"
    assert r["legs"] and r["max_loss"] > 0 and 0 <= r["pop"] <= 1
    assert b["heat"]["cols"] and all(len(x["cells"]) == len(b["heat"]["cols"]) for x in b["heat"]["rows"])
    assert [p["group"] for p in b["picks"]] == ["a14", "f49", "fly"]     # no card for the paused calendars
    g = client.get("/api/index/board/graph", params={"id": r["id"]}).json()
    assert g["status"] == "ok" and [s["label"] for s in g["steps"]][0] == "T+0" and g["steps"][-1]["label"] == "Expiry"
    assert client.get("/api/index/board/graph", params={"id": "nope"}).json()["status"] == "missing"


def test_paused_calendars_are_not_scanned(monkeypatch):
    """22 Dec 2026: calendars are paused by default, and a paused family is left out of the board altogether."""
    _chain()
    seen = []

    def scan(strat, *a, **k):
        seen.append(strat)
        raise LookupError("no chain")
    monkeypatch.setattr(engine, "scan", scan)
    b = board.build(state.get(), "MGN", now=NOW)
    assert seen == ["fly", "put_bwb"] and set(b["verdicts"]) == {"fly", "put_bwb"}
    assert client.get("/api/index/fly/overview").json()["rows"][0]["strategy"] == "fly"
    assert {r["strategy"] for r in client.get("/api/index/fly/overview").json()["rows"]} == {"fly", "put_bwb"}


def test_fly_scanners_join_the_same_list(monkeypatch, calendars_on):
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
    # SKEW is amber when LOW: the under-122 tercile was the losing one (INDEX_BACKTESTS.md s4)
    assert g["VIX9D/VIX"]["ok"] is True and g["SKEW index"]["ok"] is None and g["SKEW index"]["warn"] is False
    g = {x["name"]: x for x in board._a14_vol_gates(St({"VIX9D": 17.0, "VIX": 16.0, "SKEW": 110.0}))}
    assert g["VIX9D/VIX"]["ok"] is False and g["SKEW index"]["warn"] is True
    g = {x["name"]: x for x in board._a14_vol_gates(St({}))}  # missing is missing, never a pass
    assert g["VIX9D/VIX"]["ok"] is None and "no VIX9D" in g["VIX9D/VIX"]["rule"] and g["SKEW index"]["warn"] is False


def test_chain_age_stale_before_this_session():
    from datetime import datetime as D
    from trading_hub.core import clock as C
    fri_1534 = "2026-12-04T15:34:00-05:00"
    # Monday 7 Dec in session: Friday's chain is stale, not rated
    a = board.chain_age(fri_1534, D(2026, 12, 7, 10, 0, tzinfo=C.ET))
    assert a["stale"] and "2026-12-04" in a["why"]
    # Monday before the open: Friday's chain is the last session's, still current
    assert not board.chain_age(fri_1534, D(2026, 12, 7, 8, 0, tzinfo=C.ET))["stale"]
    # same day: current
    assert not board.chain_age(fri_1534, D(2026, 12, 4, 15, 50, tzinfo=C.ET))["stale"]
    assert board.chain_age(None, D(2026, 12, 4, 15, 50, tzinfo=C.ET))["stale"]


def test_picks_never_say_gates_pass_when_stale_or_unchecked():
    base = {"group": "fly", "sym": "SPX", "strikes": "1/2", "score": 67, "blocked": False}
    p = board.picks([{**base, "id": "a", "stale": True, "stale_why": "chain fetched 2026-12-03", "gates": [{"name": "g", "ok": True}]}])
    fly = next(x for x in p if x["group"] == "fly")
    assert fly["verdict"].startswith("Not rated") and fly["score"] is None and fly["tone"] == "a"
    p = board.picks([{**base, "id": "b", "stale": False, "stale_why": None, "gates": []}])
    assert next(x for x in p if x["group"] == "fly")["verdict"].startswith("Gates not all known")
    p = board.picks([{**base, "id": "c", "stale": False, "stale_why": None,
                      "gates": [{"name": "FLY verdict", "ok": False}, {"name": "VIX/VIX3M", "ok": True}]}])
    assert next(x for x in p if x["group"] == "fly")["verdict"] == "Gate fails: FLY verdict"


def test_every_row_carries_the_term_structure_gate_and_fly_rows_its_verdict(monkeypatch):
    _chain()
    real = engine.scan
    monkeypatch.setattr(engine, "scan", lambda strat, store, *a, **k: real(strat, FakeStore(), {}, "MGN", None, now=FNOW))
    b = board.build(state.get(), "MGN", now=NOW)
    assert all(r["gates"][0]["name"] == "VIX/VIX3M" for r in b["rows"])
    fly = [r for r in b["rows"] if r["family"] in ("fly", "put_bwb", "put_cal", "call_cal")]
    assert fly and all(any(g["name"] == "FLY verdict" for g in r["gates"]) for r in fly)
    assert all(r["stale"] for r in fly)  # FLY priced from its model chain here: shown, not rated
    assert [r["stale"] for r in b["rows"]] == sorted(r["stale"] for r in b["rows"])  # rated rows first


@pytest.mark.parametrize("paused", [True, False])
def test_auto_refresh_only_in_session_with_tws(monkeypatch, paused):
    from datetime import datetime as D
    from trading_hub.api import index as api
    from trading_hub.core import clock as C
    calls = []

    async def idx(*a, **k):
        calls.append("index")

    async def fly(strat, acct=None):
        calls.append(strat)
    monkeypatch.setattr(api, "refresh_index_chain", idx)
    monkeypatch.setattr(api, "refresh_fly_chain", fly)
    st = state.get()
    st.settings.setdefault("index", {})["pause_calendars"] = paused

    class T:
        ib = object()

        class status:
            connected = True
    monkeypatch.setattr(st, "tws", T())
    open_ = D(2026, 12, 7, 10, 0, tzinfo=C.ET)
    assert asyncio.run(api.auto_tick(D(2026, 12, 7, 8, 0, tzinfo=C.ET))) == []  # before the open
    got = asyncio.run(api.auto_tick(open_))
    assert got[0] == "index" and set(got[1:]) == {"fly", "put_bwb"} | (set() if paused else {"put_cal", "call_cal"})   # paused: not fetched
    T.status.connected = False
    assert asyncio.run(api.auto_tick(open_)) == []  # no TWS, nothing to do


def test_missing_history_counts_at_a_quarter_not_as_the_mean_of_the_rest():
    """Gemini audit (9 Dec): re-weighting a missing history over the model parts let an untested shape outrank a tested
    one with the same model numbers. Missing now counts at a quarter of its weight (10 Dec, was the midpoint): not 0
    (missing is not bad), not the mean."""
    from trading_hub.index import board as B
    m = {"max_loss": 1000.0, "exp_pnl": 0.24 * 1000 * 10 / 100, "exit_days": 10, "pop": 0.6, "theta": 4.0}
    gates = [{"ok": True}]
    weak = B.score(m, 0.06, gates, False, B.WEIGHTS)       # tested, history 0.2 of full
    good = B.score(m, 0.27, gates, False, B.WEIGHTS)       # tested, history 0.9 of full
    unk = B.score(m, None, gates, False, B.WEIGHTS)        # untested shape, same model numbers
    assert weak["score"] < unk["score"] < good["score"]
    assert unk["parts"]["history"]["points"] is None and unk["parts"]["history"]["neutral"] == 8.75
    assert unk["unmeasured"] == ["history"] and weak["unmeasured"] == [] and weak["parts"]["history"]["neutral"] is None
    # a fully-measured row scores exactly as before
    full = sum(B.WEIGHTS.values())
    assert good["score"] == round(sum(p["points"] for p in good["parts"].values()))
    assert abs(sum(p["out_of"] for p in good["parts"].values()) - 100) < 0.5 and full == 100
    # among rows that all lack history, the order is the same as the old re-weighted score
    lo = B.score({**m, "theta": 1.0}, None, gates, False, B.WEIGHTS)
    assert lo["score"] < unk["score"]


def test_untested_row_does_not_beat_a_tested_row_with_history_of_0075_a_day():
    """Bhavik, 10 Dec: untested history counts at a quarter of its weight (8.75 of 35), the same as a tested history of
    +0.075%/day (0.25 x FULL 0.30). An untested row must not outrank a tested row at or above that, same model numbers."""
    from trading_hub.index import board as B
    m = {"max_loss": 1000.0, "exp_pnl": 0.24 * 1000 * 10 / 100, "exit_days": 10, "pop": 0.6, "theta": 4.0}
    gates = [{"ok": True}]
    unk = B.score(m, None, gates, False, B.WEIGHTS)
    assert B.NEUTRAL == 0.25 and B.FULL["history"] == 0.30
    def exact(s):
        return sum(p["points"] or 0.0 for p in s["parts"].values()) + s["neutral_points"]

    same = B.score(m, 0.075, gates, False, B.WEIGHTS)
    assert unk["score"] <= same["score"] and exact(unk) <= exact(same) + 1e-9
    # before integer rounding the untested row is strictly behind from a little above +0.075%/day; the displayed
    # integer score can tie (65 = 65 at 0.08) but never leads
    for h in (0.08, 0.10, 0.15, 0.30):
        t = B.score(m, h, gates, False, B.WEIGHTS)
        assert exact(unk) < exact(t) and unk["score"] <= t["score"], h
    # not a penalty either: a tested row with flat or negative history does not jump ahead of an untested one
    assert B.score(m, 0.0, gates, False, B.WEIGHTS)["score"] < unk["score"]


def test_each_row_carries_its_bid_ask_figures_and_the_ranking_ignores_them(monkeypatch):
    """22 Dec 2026 (Bhavik): show the idea at the bid/ask beside the mid; score and order stay on the mid."""
    _chain()
    st = state.get()
    rows = board.build(st, "MGN", now=NOW)["rows"]
    r = next(x for x in rows if x["family"] == "a14")
    assert r["nat"]["slip"] > 0 and abs(r["nat"]["cost"] - r["cost"] - r["nat"]["slip"]) < 0.02
    assert abs(r["nat"]["max_loss"] - r["max_loss"] - r["nat"]["slip"]) < 0.02 and r["nat"]["exp_pnl"] < r["exp_pnl"]
    monkeypatch.setattr(board.quotes, "at_fill", lambda *a, **k: {"why": "off"})
    again = board.build(st, "MGN", now=NOW)["rows"]
    assert [(x["strikes"], x["score"]) for x in again] == [(x["strikes"], x["score"]) for x in rows]
