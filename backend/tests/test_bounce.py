"""Triple oversold bounce (stocks/bounce.py, docs/research/BOUNCE.md)."""
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.stocks import bounce as B


def _bars(closes, start="2024-01-02"):
    c = pd.Series(closes, dtype=float, index=pd.bdate_range(start, periods=len(closes)))
    return pd.DataFrame({"Open": c, "High": c * 1.005, "Low": c * 0.995, "Close": c})


def _uptrend_then_dip(n=260, dip=3):
    up = list(100 * np.exp(np.linspace(0, 0.3, n)))           # steady rise: close far above the 200-day
    last = up[-1]
    return up + [last * (1 - 0.012 * (k + 1)) for k in range(dip)]   # three down days: fires on the third


def test_indicators_match_hand_values():
    df = _bars(list(range(1, 31)))
    ind = B.indicators(df)
    c = df["Close"].iloc[-20:]
    mid, sd = c.mean(), c.std(ddof=0)                          # population sd, as TradingView's ta.stdev
    assert abs(ind["bb_mid"].iat[-1] - mid) < 1e-9 and abs(ind["bb_lo"].iat[-1] - (mid - 2 * sd)) < 1e-9
    assert ind["rsi2"].iat[-1] == 100.0                         # only up days
    assert pd.isna(ind["sma200"].iat[-1]) and not ind["uptrend"].iat[-1]   # too short for a trend: never "up"


def test_a_sharp_dip_in_an_uptrend_fires_and_exits_on_rsi_or_time():
    closes = _uptrend_then_dip()
    ind = B.indicators(_bars(closes))
    ent = B.entries(ind)
    assert ent.iat[-1], ind.iloc[-1][["pctb", "rsi2", "k14", "uptrend"]].to_dict()
    trades, state = B.walk(ind, ent)
    assert state["status"] == "holding" and state["new_today"] and state["day"] == 0
    # ten more flat-ish down days: the time stop closes it on day 10
    more = closes + [closes[-1] * (1 - 0.001 * k) for k in range(1, 11)]
    ind2 = B.indicators(_bars(more))
    trades2, state2 = B.walk(ind2, B.entries(ind2))
    done = [t for t in trades2 if t["why"] != "open"]
    assert done and done[-1]["why"] == "time" and done[-1]["days"] == 10
    # a bounce: RSI(2) > 70 exits on the first up close
    bounce = closes + [closes[-1] * 1.05]
    ind3 = B.indicators(_bars(bounce))
    trades3, state3 = B.walk(ind3, B.entries(ind3))
    assert state3["status"] == "exit_today" and state3["why"] == "rsi"


def test_no_new_trade_while_one_is_open():
    closes = _uptrend_then_dip(dip=6)
    ind = B.indicators(_bars(closes))
    ent = B.entries(ind)
    trades, state = B.walk(ind, ent)
    assert len(trades) == 1 and ent.iloc[-3:].sum() >= 2       # setup repeats, one trade only
    assert state["repeat_setup"] is True


def test_spread_plan_long_atm_short_near_quarter_delta():
    p = B.spread_plan(600.0, 0.16)
    assert p["long_strike"] == 600 and p["short_strike"] >= 606
    assert 0.18 <= p["short_delta"] <= 0.32
    assert 0 < p["debit"] < p["width"] and abs(p["max_gain"] + p["debit"] - p["width"]) < 0.02
    assert p["breakeven"] == round(600 + p["debit"], 2)


def test_contracts_split_the_budget_across_a_cluster():
    one = B.contracts(100_000, 3, 10.0)
    three = B.contracts(100_000, 3, 10.0, share=3)
    assert one["n"] == 3 and three["n"] == 1
    assert B.contracts(None, 3, 10.0)["n"] is None              # no NAV: no size, never 0
    assert B.contracts(10_000, 3, 10.0)["n"] == 0 and B.contracts(10_000, 3, 10.0)["why"]


def test_build_missing_bars_and_missing_iv_say_so():
    out = B.build(lambda t: None, lambda t: None)
    assert out["status"] == "missing" and all(r["status"] == "missing" for r in out["rows"])
    df = _bars(_uptrend_then_dip())
    out = B.build(lambda t: df, lambda t: None, nav_usd=200_000)
    r = out["rows"][0]
    assert r["status"] == "ok" and r["plan"] is None and r["iv_missing"]
    assert out["firing"] == list(B.TICKERS) and out["cluster"]
    out = B.build(lambda t: df, lambda t: (0.18, "test"), nav_usd=200_000)
    sizes = [r["size"]["n"] for r in out["rows"]]
    alone = B.contracts(200_000, 3, out["rows"][0]["plan"]["debit"])["n"]
    assert all(n is not None and n <= alone for n in sizes)


def test_route_without_bars_is_missing_not_an_error():
    client = TestClient(app, base_url="http://localhost:8800")
    r = client.get("/api/stocks/bounce?live=false")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "missing" and len(body["rows"]) == 3 and body["tag"].startswith("tested")


def test_route_reads_cached_bars_and_prices_with_the_vol_index_when_no_iv():
    from trading_hub import state
    from trading_hub.index.service import store_of
    from trading_hub.stocks import data as D
    from trading_hub.stocks import service as SV
    st = state.get()
    S = SV.settings_for(st.settings)
    df = _bars(_uptrend_then_dip(), start="2025-11-03")
    for t in B.TICKERS:
        D.write_cache(S, "yfinance", t, df)
    client = TestClient(app, base_url="http://localhost:8800")
    body = client.get("/api/stocks/bounce?live=false").json()
    assert body["status"] == "ok" and all(r["status"] == "ok" for r in body["rows"])
    r = body["rows"][0]
    assert [x["key"] for x in r["tests"]] == ["trend", "rising50", "pctb", "rsi2", "k14"]
    assert r["plan"] is None or r["plan"]["iv_source"]          # priced only with a named IV source
    assert store_of(st) is not None


def test_rising_50_day_filter_blocks_a_dip_when_the_trend_rolls_over():
    # 200 days up, then 60 days drifting down (50-day falling) but still above the 200-day, then a sharp dip
    up = list(100 * np.exp(np.linspace(0, 0.5, 200)))
    drift = [up[-1] * (1 - 0.0008 * k) for k in range(1, 61)]
    closes = up + drift + [drift[-1] * (1 - 0.012 * (k + 1)) for k in range(3)]
    ind = B.indicators(_bars(closes))
    last = ind.iloc[-1]
    assert last["uptrend"] and not last["rising50"]
    assert not B.entries(ind).iat[-1]                                    # filter on: no trade
    assert B.entries(ind, rules={"use_slope": False}).iat[-1]           # the original rule would have fired
