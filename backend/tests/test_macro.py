"""5 Dec 2026 macro/commodity view (docs/research/MACRO.md): weekly trend and support states, plan levels, drivers as
context only, and the concentration measure from the risk book. Missing data stays missing."""
import numpy as np
import pandas as pd

from trading_hub.desk import rulebook
from trading_hub.stocks import macro


def bars(closes, start="2016-01-04"):
    idx = pd.bdate_range(start, periods=len(closes))
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"Open": c.shift().fillna(c.iloc[0]), "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6})


def friday_end(df):
    """Cut so the last bar is a Friday: the week is complete."""
    while df.index[-1].weekday() != 4:
        df = df.iloc[:-1]
    return df


def test_rising_series_is_trend_on_with_a_tested_exit_at_the_40_week():
    df = friday_end(bars(np.linspace(50, 120, 1500)))
    s = macro.ticker_state("USO", df)
    assert s["status"] == "trend" and s["plan"]["kind"] == "trend" and s["plan"]["tag"] == "tested"
    assert s["plan"]["exit"] == s["ma40"] and s["plan"]["exit"] < s["close"]
    assert s["partial_week"] is False and s["chart"]["c"][-1] == s["close"]


def test_pullback_to_the_200_week_with_a_strong_close_is_a_support_starter():
    up, down = list(np.linspace(20, 100, 1100)), list(np.linspace(100, 72, 250))
    w = macro.weekly(friday_end(bars(up + down)))
    t = float(w.ma200.iloc[-1])
    tail = [t * 1.0, t * 0.995, t * 1.01, t * 1.03, t * 1.05]          # dip to the 200-week, close strong
    s = macro.ticker_state("SLV", friday_end(bars(up + down + tail)))
    assert s["status"] == "support" and s["signal"]["strong_close"]
    p = s["plan"]
    assert p["tag"] == "judgement" and p["size"].startswith("starter") and p["stop"] < s["support"] < s["close"]


def test_too_little_history_is_missing_never_a_state():
    s = macro.ticker_state("GLD", bars(np.linspace(10, 11, 50)))
    assert s["status"] == "missing" and "refresh" in s["why"].lower()
    assert macro.ticker_state("GLD", None)["status"] == "missing"


def test_unfinished_week_is_not_used_for_weekly_close_rules():
    df = bars(np.linspace(50, 120, 1500))
    while df.index[-1].weekday() != 2:   # end on a Wednesday
        df = df.iloc[:-1]
    s = macro.ticker_state("USO", df)
    assert s["partial_week"] is True and s["date"] < str(df.index[-1].date())


def test_drivers_are_context_with_effect_from_direction():
    up = pd.Series(np.linspace(90, 110, 600), index=pd.bdate_range("2023-01-02", periods=600))
    get = {"DX-Y.NYB": up, "TIP": up, "GC=F": up, "SI=F": up * 0.5}.get
    rows = macro.driver_rows("precious", get)
    usd = next(r for r in rows if r["key"] == "usd")
    assert usd["direction"] == "up" and usd["effect"] == "headwind"      # a rising dollar hurts gold
    tip = next(r for r in rows if r["key"] == "tip")
    assert tip["effect"] == "tailwind"
    assert all(r["status"] == "ok" for r in rows)
    assert macro.driver_rows("rates", lambda s: None)[0]["status"] == "missing"


def _risk(nav_aud=400000.0, rate=1.5):
    return {"captured_at": "2026-12-05T01:00:00+00:00",
            "book": {"by_ticker": [{"underlying": "SPX", "delta_dollars": 70000, "gamma_dollars": -20000},
                                   {"underlying": "NVDA", "delta_dollars": 40000, "gamma_dollars": 200},
                                   {"underlying": "GLD", "delta_dollars": 30000, "gamma_dollars": 500}]},
            "per_account": {"MGN": {"nav": nav_aud, "nav_currency": "AUD"}},
            "_feed": {"usd_rates": {"MGN": rate}}}


def _closes():
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2025-01-02", periods=300)
    spy = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300))), index=idx)
    nvda = pd.Series(100 * np.exp(np.cumsum(2 * np.log(spy).diff().fillna(0) + rng.normal(0, 0.01, 300))), index=idx)
    gld = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300))), index=idx)
    return {"SPY": spy, "QQQ": spy, "IWM": spy, "NVDA": nvda, "GLD": gld, "XLK": nvda, "EVN": gld}


def test_concentration_beta_weights_converts_nav_and_counts_shares():
    c = _closes()
    pos = {"legs": [{"secType": "STK", "underlying": "EVN", "qty": 100}]}
    out = macro.concentration(_risk(), pos, c.get)
    assert out["status"] == "ok" and out["nav_usd"] == round(400000 / 1.5)
    nv = next(r for r in out["rows"] if r["ticker"] == "NVDA")
    assert 1.6 < nv["beta"] < 2.4 and nv["sector"] == "Semis"
    spx = next(r for r in out["rows"] if r["ticker"] == "SPX")
    assert spx["proxy"] == "SPY" and spx["beta"] == 1.0
    assert any(r["ticker"] == "EVN" for r in out["rows"])               # shares count too
    assert out["spx_down10_usd"] < -0.1 * 70000                          # short gamma makes it worse than delta alone
    assert out["r2_spy"] is not None and 0 <= out["r2_spy"] <= 1


def test_concentration_missing_pieces_stay_missing():
    assert macro.concentration(None, None, lambda s: None)["status"] == "missing"
    assert macro.concentration(_risk(), None, lambda s: None)["status"] == "missing"     # no SPY bars
    no_rate = _risk()
    no_rate["_feed"] = {}
    out = macro.concentration(no_rate, None, _closes().get)
    assert out["nav_usd"] is None and out["spy_equiv_x_nav"] is None                  # never guessed


def test_build_without_bars_says_so_and_rulebook_lists_the_macro_rules():
    out = macro.build(lambda s: None)
    assert out["status"] == "missing" and len(out["missing"]) == len(macro.UNIVERSE)
    names = [r["name"] for r in rulebook.macro_rules()]
    assert "Macro trend (40-week)" in names and "Long-term support pullback" in names
    assert macro.RULES["support"]["tag"] == "judgement" and macro.RULES["trend"]["tag"] == "tested"


def test_nav_borrows_the_rate_of_another_account_in_the_same_currency():
    r = _risk()
    r["per_account"]["SMSF"] = {"nav": 150000.0, "nav_currency": "AUD"}      # TWS sent no rate for it
    assert macro.nav_usd(r) == (400000 + 150000) / 1.5
    r["per_account"]["X"] = {"nav": 1000.0, "nav_currency": "EUR"}           # no EUR rate anywhere: stays missing
    assert macro.nav_usd(r) is None


def test_sector_uses_the_known_map_before_correlation():
    c = _closes()
    c["AAPL"] = c["GLD"]                                                       # uncorrelated with tech
    r = _risk()
    r["book"]["by_ticker"].append({"underlying": "AAPL", "delta_dollars": 10000, "gamma_dollars": 0})
    out = macro.concentration(r, None, c.get)
    assert next(x for x in out["rows"] if x["ticker"] == "AAPL")["sector"] == "Tech"


def test_asx_evn_is_evolution_mining_not_the_nyse_muni_fund():
    """Gemini audit (9 Dec): ASX:EVN (Evolution Mining, gold, AUD) was read as NYSE EVN (a muni-bond fund, US$)."""
    c = _closes()
    c["EVN.AX"] = c["GLD"] / 20                                   # A$ closes, own series
    c["EVN"] = c["GLD"] * 0 + 11.0                                # the NYSE fund: must not be used
    pos = {"legs": [{"secType": "STK", "underlying": "EVN", "qty": 250, "currency": "AUD", "exchange": "ASX"}]}
    out = macro.concentration(_risk(), pos, c.get)
    ev = next(r for r in out["rows"] if r["ticker"].startswith("EVN"))
    assert ev["ticker"] == "EVN.AX" and ev["sector"] == "Precious metals"
    assert ev["delta_usd"] == round(250 * float(c["EVN.AX"].iloc[-1]) / 1.5)  # A$ → US$ at IBKR's rate
    assert out["left_out"] == []
    # IBKR portfolio rows can carry no exchange: the currency still routes it to the ASX listing
    assert macro.yahoo_symbol({"underlying": "EVN", "currency": "AUD"}) == ("EVN.AX", "AUD")
    assert macro.yahoo_symbol({"underlying": "EVN", "currency": "USD", "exchange": "NYSE"}) == ("EVN", "USD")
    assert macro.yahoo_symbol({"underlying": "VOD", "currency": "GBP", "exchange": "LSE"}) is None   # pence: not guessed
    assert "EVN.AX" in macro.needed(pos) and "EVN.AX" not in macro.needed()


def test_a_share_we_cant_price_is_listed_as_left_out_not_dropped():
    c = _closes()
    pos = {"legs": [{"secType": "STK", "underlying": "EVN", "qty": 250, "currency": "AUD", "exchange": "ASX"},
                    {"secType": "STK", "underlying": "BHP", "qty": 10, "currency": "GBP", "exchange": "LSE"}]}
    out = macro.concentration(_risk(), pos, c.get)                # no EVN.AX bars yet
    assert not any(r["ticker"].startswith("EVN") for r in out["rows"])
    why = {x["ticker"]: x["why"] for x in out["left_out"]}
    assert "EVN.AX" in why["EVN"] and "refresh" in why["EVN"] and "no price source" in why["BHP"]
    risk = _risk()
    risk["per_account"] = {"MGN": {"nav": 100000.0, "nav_currency": "USD"}}
    risk["_feed"] = {"usd_rates": {}}
    c["EVN.AX"] = c["GLD"] / 20
    out = macro.concentration(risk, pos[:1] if isinstance(pos, list) else {"legs": pos["legs"][:1]}, c.get)
    assert [x["why"] for x in out["left_out"]] == ["no AUD→US$ rate from TWS"]   # never counted as if A$ were US$
