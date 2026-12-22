"""6 Dec 2026 strategy map: stocks = the structurer's own plan() grid + a causal trail; index = the two validated vol gates."""
from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import security
from trading_hub.index import service as IS
from trading_hub.index import strategy_map as IM
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks import strategy_map as SM

client = TestClient(app, base_url="http://localhost:8800")
H = {"X-Hub-Token": security.TOKEN}
FLY_KEYS = ("fly", "put_bwb", "put_cal", "call_cal")


def test_stock_grid_is_the_structurer_plan():
    g = SM.grid("Mega-Cap Liquid")
    assert len(g) == len(SM.ROWS) and all(len(r) == 3 for r in g)
    for i, (state, _) in enumerate(SM.ROWS[:4]):
        for j, reg in enumerate(SM.COLS):
            assert [x["key"] for x in g[i][j]] == OB.plan(state, reg, "Mega-Cap Liquid")
    pull_rich = g[SM.ROW_OF["Pullback to Support"]][2]
    assert [x["key"] for x in pull_rich] == ["bull_put", "csp"]
    # colour family + SMSF flag ride on each item (same-expiry 4-leg combos are a Check, like the cards)
    assert all(x["family"] in ("debit", "credit", "combo") for r in g for c in r for x in c)
    assert all(x["smsf"] == "Allowed" for x in g[0][0] + pull_rich)       # a cash-secured put is allowed in the SMSF
    down = g[SM.ROW_OF["Downtrend / Avoid"]]
    assert all([x["key"] for x in c] == ["bear_ir"] and c[0]["hedge_only"] and c[0]["smsf"] == "Check" for c in down)


def test_stock_map_missing_before_a_run_then_placed_after_the_demo_structurer():
    # a fresh app state may already hold a run from another test: only check the shape when missing
    m = client.get("/api/stocks/strategy-map").json()
    if m["status"] == "missing":
        assert m["why"] and m["grid"]
    r = client.post("/api/stocks/scan", headers=H, json={"demo": True, "r2000": False, "use_defaults": False, "pasted": "NVDA AAPL SPY"})
    assert r.status_code == 200, r.text
    s = client.post("/api/stocks/structurer", headers=H, json={"demo": True, "account": "MGN", "tickers": ["NVDA"]})
    assert s.status_code == 200, s.text
    m = client.get("/api/stocks/strategy-map", params={"ticker": "NVDA"}).json()
    assert m["status"] == "ok" and m["ticker"] == "NVDA" and "NVDA" in m["tickers"]
    assert m["now"]["state"] and m["now"]["row"] is not None
    # demo data saves no IV: the trail days are missing, said so, never placed on a guessed column
    assert len(m["trail"]) + len(m["trail_missing"]) <= SM.TRAIL
    assert all(p["col"] is not None for p in m["trail"])
    assert client.get("/api/stocks/strategy-map", params={"ticker": "ZZZZ"}).json()["status"] == "missing"


class _Store:
    def __init__(self, cols: dict):
        idx = pd.date_range("2026-11-30", periods=5, freq="B")
        self.d = {k: pd.Series(v, index=idx) for k, v in cols.items()}

    def dseries(self, s):
        if s not in self.d:
            raise KeyError(s)
        return self.d[s]

    def get_meta(self, _k):
        return None


def _patch(monkeypatch, cols):
    monkeypatch.setattr(IS, "store_of", lambda st: _Store(cols))


def _fams(params=None):
    IS.clear_cache()
    return {f["family"]: f for f in client.get("/api/index/strategy-map", params=params or {}).json()["families"]}


def test_index_map_reads_the_gates_and_the_trail(monkeypatch, calendars_on):
    _patch(monkeypatch, {"VIX": [16, 16, 16, 16, 16.0], "VIX3M": [18, 18, 18, 18, 19.0], "VIX9D": [15, 15, 15, 15, 14.0],
                         "SKEW": [125, 125, 125, 125, 118.0]})
    IS.clear_cache()
    m = client.get("/api/index/strategy-map").json()
    assert m["status"] == "ok"
    assert m["now"]["term"] == round(16 / 19, 3) and m["now"]["front"] == round(14 / 16, 3)
    fams = {f["family"]: f for f in m["families"]}
    # every index structure is on the map now (7 Dec 2026): nothing left in an "untested" row
    assert set(fams) == {"a14", "f49", "put_bwb", "fly", "put_cal", "call_cal"} and m["untested"] == []
    assert fams["a14"]["fits"] is True and fams["f49"]["fits"] is True and fams["a14"]["zone"]["y_basis"] == "rule"
    assert fams["put_cal"]["zone"]["y_basis"] == "heuristic" and fams["put_cal"]["placement"] == "rule + heuristic"
    # this fake store has no SPX history: FLY's conditions and verdict are missing, never a pass
    assert m["fly_missing"] and all(fams[k]["state"] == "missing" and fams[k]["fits"] is None for k in FLY_KEYS)
    skew = next(g for g in m["gates"] if g["name"] == "SKEW")
    assert skew["warn"] is True and skew["ok"] is None
    assert len(m["trail"]) == IM.TRAIL and m["trail"][0]["date"] < m["trail"][-1]["date"]


def test_index_map_leaves_the_paused_calendars_out(monkeypatch):
    _patch(monkeypatch, {"VIX": [16.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [15.0] * 5})
    assert set(_fams()) == {"a14", "f49", "put_bwb", "fly"}


def test_index_map_front_stress_dims_a14_only(monkeypatch):
    _patch(monkeypatch, {"VIX": [16.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [17.0] * 5})
    fams = _fams()
    assert fams["a14"]["fits"] is False and fams["f49"]["fits"] is True
    # VIX9D/VIX above 1.0 is the leg-based heuristic: a caution on F49, never a fail
    assert fams["f49"]["caution"] is True and fams["f49"]["state"] == "fit"


def test_index_map_missing_is_missing_not_a_pass(monkeypatch):
    _patch(monkeypatch, {})
    IS.clear_cache()
    m = client.get("/api/index/strategy-map").json()
    assert m["status"] == "missing" and "VIX" in m["why"]
    assert all(f["fits"] is None for f in m["families"]) and m["trail"] == []


def test_index_map_locks_only_the_call_calendar_for_the_smsf(monkeypatch, calendars_on):
    # FLY's allowed_strategies: the call calendar is the only index structure an SMSF can't hold; the fly + call
    # diagonal swaps its call side for a vertical / debit spread / put calendar there, so it stays on the map
    _patch(monkeypatch, {"VIX": [16.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [15.0] * 5})
    f = _fams({"account": "SMSF"})
    assert f["call_cal"]["locked"] and f["call_cal"]["state"] == "locked"
    assert not f["fly"]["locked"] and f["fly"]["smsf_note"] and not f["put_cal"]["locked"]
    assert not any(x["locked"] for x in _fams({"account": "MGN"}).values())


class _Reg:
    def __init__(self, vix3m=19.5, strong=False, cluster=False, n=0):
        self.vix3m, self.strong_cluster, self.cluster, self.n_on = vix3m, strong, cluster, n


def _fly(monkeypatch, vix, verdicts, vix3m=19.5, cluster=False, ma200=2.0, events=()):
    from datetime import date
    from trading_hub.index.fly import strategies as FS
    from trading_hub.index.fly.settings import load_settings
    ctx = FS.Context(spot=6000.0, vix=vix, vix9d=vix - 1, vix3m=vix3m, rv10=10.0, dist_ma200_pct=ma200, cluster=cluster,
                     strong_cluster=False, n_signals=2 if cluster else 0, event_calendar=list(events), today=date(2026, 12, 4))
    monkeypatch.setattr(IM, "_fly_regime", lambda st, store: (_Reg(vix3m, False, cluster, ctx.n_signals), ctx, load_settings({}), None))
    monkeypatch.setattr(IM, "_fly_verdicts", lambda st, account: {k: {"status": "ok", "decision": d, "label": d}
                                                                  for k, d in verdicts.items()})


def test_index_map_rates_fly_structures_with_flys_own_conditions_and_verdict(monkeypatch, calendars_on):
    _patch(monkeypatch, {"VIX": [16.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [15.0] * 5})     # term 0.842: board gate passes
    _fly(monkeypatch, 16.0, {"fly": "yes", "put_bwb": "marginal", "put_cal": "yes", "call_cal": "no"})
    f = _fams()
    assert f["fly"]["state"] == "fit" and f["put_cal"]["state"] == "fit"
    assert f["put_bwb"]["state"] == "wait"              # FLY's verdict Marginal: the map waits too
    assert f["call_cal"]["state"] == "skip"             # FLY says No: the map can't say fits
    names = [r["name"] for r in f["put_cal"]["rules"]]
    assert names[0] == "VIX/VIX3M" and "Contango" in names and "Low-to-moderate IV" in names and "Calm regime" in names
    assert "IV elevated, not extreme" in [r["name"] for r in f["put_bwb"]["rules"]]


def test_index_map_calendar_skips_outside_flys_vix_band(monkeypatch, calendars_on):
    _patch(monkeypatch, {"VIX": [16.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [15.0] * 5})
    _fly(monkeypatch, 25.0, {"fly": "yes", "put_bwb": "yes", "put_cal": "yes", "call_cal": "yes"}, vix3m=27.0)
    f = _fams()
    assert f["put_cal"]["state"] == "skip" and f["put_cal"]["short"] == "✗ Low-to-moderate IV"   # VIX 11-22
    assert f["put_bwb"]["state"] == "fit"                                                         # VIX 15-30


def test_index_map_board_term_gate_beats_a_fly_yes(monkeypatch, calendars_on):
    _patch(monkeypatch, {"VIX": [18.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [17.0] * 5})     # term 0.947 > 0.90
    _fly(monkeypatch, 18.0, {"fly": "yes", "put_bwb": "yes", "put_cal": "yes", "call_cal": "yes"})
    f = _fams()
    # 10 Dec: calendars still stop at 0.90; put BWB and fly are amber (one size down) until 1.00
    assert all(f[k]["state"] == "skip" and f[k]["short"] == "✗ VIX/VIX3M" for k in ("put_cal", "call_cal"))
    assert all(f[k]["state"] == "fit" and f[k]["short"] == "one size down: VIX/VIX3M" for k in ("put_bwb", "fly"))
    assert f["put_cal"]["flips"].startswith("VIX ≤ ~17.1")
    # the plotted box matches the rule: soft families reach 1.00, A14 and calendars stop at 0.90 (Gemini on PR 88)
    assert f["fly"]["zone"]["x_max"] == f["put_bwb"]["zone"]["x_max"] == f["f49"]["zone"]["x_max"] == 1.0
    assert f["a14"]["zone"]["x_max"] == f["put_cal"]["zone"]["x_max"] == 0.90


def test_index_map_backwardation_stops_every_family(monkeypatch, calendars_on):
    _patch(monkeypatch, {"VIX": [20.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [17.0] * 5})     # term 1.05
    _fly(monkeypatch, 18.0, {"fly": "yes", "put_bwb": "yes", "put_cal": "yes", "call_cal": "yes"})
    f = _fams()
    assert all(f[k]["state"] == "skip" for k in ("a14", "f49") + FLY_KEYS)


def test_index_map_verdict_is_flys_scan(monkeypatch, calendars_on):
    """The verdict on the map is FLY's engine.scan verdict, the one the Rule card shows."""
    from trading_hub.index.fly import engine as FE
    calls = []

    def fake_scan(k, *a, **kw):
        calls.append(k)
        return {"status": "ok", "source": "model", "verdict": {"decision": "no", "label": "No — skip", "reasons": ["x"]}}
    monkeypatch.setattr(FE, "scan", fake_scan)
    monkeypatch.setattr(FE, "market_events", lambda store: ([], "ok"))
    IS.clear_cache()
    from trading_hub import state
    v = IM._fly_verdicts(state.get(), None)
    assert sorted(calls) == sorted(FLY_KEYS) and all(x["label"] == "No — skip" for x in v.values())



def test_index_map_calendar_reads_flys_event_window(monkeypatch, calendars_on):
    # FLY's calendar_conditions with the economic calendar loaded: an event in the next 7 days fails the calendars only
    from datetime import date
    _patch(monkeypatch, {"VIX": [16.0] * 5, "VIX3M": [19.0] * 5, "VIX9D": [15.0] * 5})
    _fly(monkeypatch, 16.0, {"fly": "yes", "put_bwb": "yes", "put_cal": "yes", "call_cal": "yes"},
         events=[{"date": date(2026, 12, 9), "name": "FOMC"}])
    f = _fams()
    assert f["put_cal"]["state"] == "skip" and f["put_cal"]["short"] == "✗ No event in the next 7 days"
    assert f["fly"]["state"] == "fit" and f["put_bwb"]["state"] == "fit"
