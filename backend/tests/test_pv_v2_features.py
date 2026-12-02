# from: pv tests/test_v2_features.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_snapshot_is_self_contained_and_small, test_snapshot_default_name_and_folders, test_snapshot_runs_offline_in_headless_chrome
"""Watchlists, sizing, evidence, replay and the HTML snapshot."""

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import evidence as EV
from trading_hub.stocks import pipeline
from trading_hub.stocks.demo import demo_frames
from trading_hub.stocks.engine import analyse, evaluate
from trading_hub.stocks.sizing import assign_sizes, bucket_from_cap, multipliers, refresh_caps
from trading_hub.stocks.universe import INDEX_LIKE, build_universe, builtin_watchlists, is_index_like, parse_watchlist, tv_link
import pv_synth as synth

APP = Path(__file__).resolve().parents[1]


@pytest.fixture
def S(tmp_path):
    s = load_settings()
    s["data"]["cache_dir"] = str(tmp_path / "cache")
    return s


# ---------- TradingView lists
def test_parser_keeps_sections_with_spaces_and_drops_non_us():
    txt = "###LONG SIDE,NASDAQ:AAPL,NYSE:BRK.B,###NOT YET,AMEX:SPY\nTSX:SHOP,BATS:CBOE,NASDAQ:aapl"
    rows = parse_watchlist(txt)
    tick = [r[0] for r in rows]
    assert tick == ["AAPL", "BRK-B", "SPY", "CBOE"]          # no bogus "SIDE"/"YET", no TSX, deduped
    assert rows[0][2] == "Long Side" and rows[2][2] == "Not Yet"
    assert rows[1][1] == "NYSE:BRK.B"
    assert tv_link("NYSE:BRK.B") == "https://www.tradingview.com/chart/?symbol=NYSE:BRK.B"


def test_builtin_lists_load_and_combine_with_yaml(S):
    wl = builtin_watchlists()
    assert {"Sector ETFs", "Liquid 100"} <= set(wl)          # C6: "My Positions" comes from held positions
    meta = build_universe(S, True, ["Sector ETFs"], None, ["ZZZT"])
    assert "ZZZT" in meta and any("Sector ETFs" in m.lists for m in meta.values())
    yaml_only = build_universe(S, True, [], None, None)
    assert set(yaml_only) < set(meta)


def test_index_like_list_ported():
    assert len(INDEX_LIKE) >= 35 and {"SPY", "QQQ", "IWM", "XLK", "GLD", "TLT"} <= INDEX_LIKE
    assert is_index_like("^VIX") and not is_index_like("NVDA")


# ---------- sizing
def test_market_cap_buckets_and_multipliers(S):
    assert bucket_from_cap(500e9, S) == "large" and bucket_from_cap(31e9, S) == "large"
    assert bucket_from_cap(30e9, S) == "mid" and bucket_from_cap(7.5e9, S) == "mid"
    assert bucket_from_cap(7e9, S) == "small" and bucket_from_cap(1e9, S) == "small"
    S["size"]["small_max_b"] = 2
    assert bucket_from_cap(5e9, S) == "mid"
    assert multipliers(S) == {"small": 1.0, "mid": 1.0, "large": 1.0, "index": 0.0}


def test_caps_cached_and_dollar_volume_fallback(S):
    calls = []

    def fake(t):
        calls.append(t)
        return {"BIG": 50e9, "MID": 12e9}.get(t)

    caps = refresh_caps(S, ["BIG", "MID", "NOCAP", "SPY"], fetcher=fake)
    assert sorted(calls) == ["BIG", "MID", "NOCAP"]          # ETFs are never looked up
    refresh_caps(S, ["BIG", "MID"], fetcher=fake)
    assert len(calls) == 3                                     # cached for the week
    fr = {t: synth.frame(np.full(30, 10.0), np.full(30, 1e5)) for t in ("BIG", "MID", "NOCAP", "SPY")}
    sz = assign_sizes(S, fr, caps)
    assert sz["BIG"]["size"] == "large" and sz["MID"]["size"] == "mid" and sz["SPY"]["size"] == "index"
    assert sz["NOCAP"]["size"] == "small" and "$ volume" in sz["NOCAP"]["src"]


# ---------- evidence
def test_evidence_edge_is_forward_return_minus_ticker_base():
    S0 = load_settings()
    df = synth.breakout()
    f, p = analyse(df, synth.flat_spy(), S0)
    # pretend a signal fired 30 bars before the end and give it a known forward return
    k = len(f) - 30
    p = p.copy()
    p["SIG_BRK26"] = False
    p.iloc[k, p.columns.get_loc("SIG_BRK26")] = True
    ev = EV.build({"T": (f, p)}, {"T": {"size": "small"}}, 10, 20)
    row = [r for r in ev["rows"] if r["code"] == "BRK26" and r["size"] == "small"][0]
    base = f["fwd20"].mean()
    assert row["n"] == 1 and row["edge"] == pytest.approx(f["fwd20"].iloc[k] - base, abs=0.02)
    tbl = EV.table(ev)
    assert "Heavy-volume 26w-high breakout" in set(tbl["Pattern"]) and len(tbl) == 12


def test_saved_evidence_roundtrip(tmp_path):
    ev = {"rows": [{"code": "BRK26", "size": "all", "n": 10, "edge": 1.0}], "built": "x"}
    p = EV.save(ev, tmp_path / "evidence.json")
    assert EV.load(p)["rows"][0]["edge"] == 1.0


# ---------- pipeline, replay, snapshot (synthetic DEMO bars, nothing written to the app folder)
@pytest.fixture(scope="module")
def bundle():
    s = load_settings()
    names = ["SPY", "QQQ", "IWM", "^VIX", "XLK", "XLF", "AAPL", "MSFT", "NVDA", "CAVA", "AAON", "MOD"]
    return s, pipeline.run(s, "free", [], True, frames_override=demo_frames(names), demo=True)


def test_pipeline_bundle(bundle):
    s, b = bundle
    assert not b["picks"].empty and b["evidence"] is not None
    assert set(b["picks"]["side"]) <= {"LONG", "SHORT", "BEAR", "SKIP", "INDEX"}
    assert (b["picks"].loc[b["picks"]["ticker"] == "SPY", "side"] == "INDEX").all()


def test_replay_zero_matches_live_and_never_peeks(bundle):
    s, b = bundle
    t = b["picks"]["ticker"].iloc[0]
    live = b["picks"].iloc[0]
    r0 = pipeline.replay_pick(b, s, t, 0)
    assert r0.side == live["side"] and r0.setup == live["setup"] and r0.score == pytest.approx(live["score"])
    f, p = b["analysed"][t]
    for back in (5, 17, 30):
        r = pipeline.replay_pick(b, s, t, back)
        assert r.date == f.index[-1 - back]
        # same call from a frame that physically ends that day
        df = b["res"].frames[t].iloc[: len(f) - back]
        spy = b["res"].frames["SPY"]["Close"].iloc[: len(f) - back]
        f2, p2 = analyse(df, spy, s)
        r2 = evaluate(t, f2, p2, s, -1, size=b["sizes"].get(t), evmap=__import__("trading_hub.stocks.engine", fromlist=["x"]).evidence_map(b["evidence"]),
                      rs_pct=None, index_like=is_index_like(t, s))
        assert (r.side, r.setup, r.bars_ago) == (r2.side, r2.setup, r2.bars_ago)






