"""C6 Stage 2 helpers: sparkline closes, payoff curves, the demo showcase universe, and fill attach."""
from __future__ import annotations

import pandas as pd

from trading_hub.stocks import held as HELD
from trading_hub.stocks import service as SV
from trading_hub.stocks import settings as SET
from trading_hub.stocks.demo import DEMO_NAMES, demo_showcase


def test_spark_returns_last_n_closes_and_is_empty_when_bars_are_missing():
    closes = list(range(100, 180))
    f = pd.DataFrame({"Close": closes}, index=pd.bdate_range("2025-01-01", periods=len(closes)))
    assert SV._spark((f, None), n=60) == [float(x) for x in closes[-60:]]
    assert SV._spark(None) == []
    assert SV._spark((pd.DataFrame({"Open": [1]}), None)) == []  # no Close column: missing, not flat


def test_scan_summary_attaches_spark_to_each_pick():
    S = SET.load({})
    b = SV.run_scan(S, {"agg": {}, "status": "ok"}, {"demo": True, "r2000": False}, tws=None)
    out = SV.scan_summary(b, {"agg": {}, "status": "ok"})
    assert out["status"] == "ok" and out["picks"]
    for p in out["picks"]:
        assert "spark" in p
        if p["ticker"] in (b.get("analysed") or {}):
            assert len(p["spark"]) == 60
            assert all(isinstance(x, float) for x in p["spark"])


def test_structurer_view_attaches_a_payoff_curve_to_each_card():
    S = SET.load({})
    b = SV.run_scan(S, {"agg": {}, "status": "ok"}, {"demo": True, "r2000": False}, tws=None)
    raw = SV.run_structurer(b, S, {"agg": {}, "status": "ok", "rows": []}, {"account": "MGN", "demo": True})
    view = SV.structurer_view(raw, S)
    assert view["status"] == "ok" and view["rows"]
    carded = [st for r in view["rows"] for st in r["top"]]
    assert carded, "demo structurer should build at least one card"
    for st in carded:
        pay = st.get("payoff")
        assert pay and len(pay["x"]) == len(pay["y"]) >= 20
        assert all(isinstance(x, (int, float)) for x in pay["x"] + pay["y"])
    bare = SV.structurer_view(raw, None)
    assert bare["status"] == "ok"
    assert all("payoff" not in st for r in bare["rows"] for st in r.get("top") or [])


def test_demo_showcase_scripts_setups_for_every_scan_list():
    frames = demo_showcase()
    assert set(DEMO_NAMES + ["QQQ", "SPY", "IWM", "^VIX"]).issubset(frames)
    # scripted breakout: last close is above the prior 26-week high, on heavy volume
    prior = frames["NVDA"].iloc[:-1]
    last = frames["NVDA"].iloc[-1]
    assert float(last["Close"]) > float(prior["Close"].tail(130).max())
    assert float(last["Volume"]) > 2 * float(prior["Volume"].tail(50).mean())

    S = SET.load({})
    b = SV.run_scan(S, {"agg": {}, "status": "ok"}, {"demo": True, "r2000": False}, tws=None)
    picks = list(b["picks"].itertuples())
    assert any(p.side == "LONG" for p in picks)
    assert any(getattr(p, "dont_chase", "") for p in picks)
    assert any(getattr(p, "washout_watch", "") for p in picks)
    assert {p.ticker for p in picks if p.side == "INDEX"} >= {"SPY", "QQQ", "IWM"}


def test_attach_fills_copies_per_share_avg_price_and_leaves_missing_missing():
    legs = [
        {"account": "MGN", "secType": "OPT", "underlying": "SPY", "expiry": "20270105",
         "strike": 145.0, "right": "C", "qty": -1.0, "avg_price": 8.4},
        {"account": "MGN", "secType": "OPT", "underlying": "QQQ", "expiry": "2027-01-05",
         "strike": 95.0, "right": "C", "qty": -1.0},  # no avg_price: fill stays missing
        {"account": "SMSF", "secType": "STK", "underlying": "AAPL", "qty": 100.0, "avg_price": 55.0},
        {"account": "MGN", "secType": "OPT", "underlying": "IWM", "expiry": "20270105",
         "strike": 200.0, "right": "C", "qty": -1.0, "avg_price": 3.1},
    ]
    out = HELD.load({}, {"legs": legs, "captured_at": "2026-12-03T09:00:00Z"})
    assert out["status"] == "ok"
    by = {(r["symbol"], r.get("right"), r.get("expiry")): r for r in out["rows"]}
    assert by[("SPY", "C", "2027-01-05")]["fill"] == 8.4          # YYYYMMDD expiry is normalised
    assert "fill" not in by[("QQQ", "C", "2027-01-05")]           # missing stays missing
    assert "fill" not in by[("AAPL", None, None)]                 # stock legs are not given a fill
    assert by[("IWM", "C", "2027-01-05")]["fill"] == 3.1
    assert by[("IWM", "C", "2027-01-05")]["account"] == "MGN"


def test_structurer_prices_held_names_so_the_roll_monitor_has_rows():
    S = SET.load({})
    # the demo chain lists expiries relative to today (ET), so the held legs must too
    from trading_hub.stocks.options_data import synthetic_chain
    exps = sorted(synthetic_chain("SPY", 110.0, 0.2, S)["expiries"])
    short_exp, long_exp = (e.replace("-", "") for e in (exps[0], exps[-1]))
    legs = [
        {"account": "MGN", "secType": "OPT", "underlying": "SPY", "expiry": short_exp,
         "strike": 112.5, "right": "C", "qty": -1.0, "avg_price": 20.0},
        {"account": "MGN", "secType": "OPT", "underlying": "SPY", "expiry": long_exp,
         "strike": 100.0, "right": "C", "qty": 1.0, "avg_price": 33.0},
    ]
    pos = HELD.load({}, {"legs": legs, "captured_at": "2026-12-03T09:00:00Z"})
    assert pos["status"] == "ok" and "SPY" in pos["agg"]
    b = SV.run_scan(S, pos, {"demo": True, "r2000": False}, tws=None)
    raw = SV.run_structurer(b, S, pos, {"account": "MGN", "demo": True, "tickers": []})
    assert any(r["cs"]["ticker"] == "SPY" for r in raw["rows"])
    watch = next(r.get("income_watch") for r in raw["rows"] if r["cs"]["ticker"] == "SPY")
    assert watch and watch.get("short")
    mon = watch.get("monitor") or {}
    assert mon.get("state") in {"HOLD", "ROLL SOON", "ROLL NOW"}, mon
    assert mon.get("collected") and mon.get("pct") is not None
    roll = SV.roll_view(raw)
    assert any(r["ticker"] == "SPY" and (r.get("monitor") or {}).get("state") in {"HOLD", "ROLL SOON", "ROLL NOW"} for r in roll["rows"])
