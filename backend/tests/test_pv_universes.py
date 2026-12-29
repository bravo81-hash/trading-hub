# from: pv tests/test_universes.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_seed_members_file_is_a_full_index
"""v2.2.1: two universes - liquid Russell 2000 slice for the volume scan, TradingView-list universe for options."""

import asyncio
import json

import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import russell as R
from trading_hub.stocks import universe as U


@pytest.fixture
def S(tmp_path):
    s = load_settings()
    s["data"]["cache_dir"] = str(tmp_path / "cache")
    return s


def fake_csv(n=600):
    head = ('iShares Russell 2000 ETF\nFund Holdings as of,"Nov 20, 2026"\nInception Date,"May 22, 2000"\n\n'
            "Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Notional Value,Quantity,Price,Location,Exchange,"
            "Currency,FX Rate,Market Currency,Accrual Date\n")
    rows = ['"XTSLA","BLK CSH FND","Cash","Money Market","1,000.00","0.5","1","1","1.00","United States","-","USD","1","USD","-"',
            '"MOG A","MOOG A","Industrials","Equity","257,115,450.75","0.35","1","1","334.47","United States","NYSE","USD","1","USD","-"',
            '"AAA1","AMEX CO","Energy","Equity","90,000,000.00","0.1","1","1","20.00","United States","Nyse Mkt Llc","USD","1","USD","-"',
            '"ZZZ","UNLISTED","Energy","Equity","1,000.00","0.1","1","1","2.00","United States","NO MARKET (E.G. UNLISTED)","USD","1","USD","-"']
    for i in range(n):
        mv = 200e6 - i * 300e3
        rows.append(f'"T{i:03d}","CO {i}","Tech","Equity","{mv:,.2f}","0.1","1","1","{10 + i % 50:.2f}","United States",'
                    f'"{"NASDAQ" if i % 2 else "NYSE"}","USD","1","USD","-"')
    return head + "\n".join(rows) + "\n"


def test_parse_holdings_equities_only_and_symbol_mapping():
    rows, as_of = R.parse_holdings(fake_csv())
    tick = {r["ticker"]: r for r in rows}
    assert as_of == "Nov 20, 2026" and "XTSLA" not in tick and "ZZZ" not in tick
    assert tick["MOG-A"]["tv"] == "NYSE:MOG.A" and tick["AAA1"]["tv"] == "AMEX:AAA1"
    assert tick["T001"]["mv"] == pytest.approx(199.7e6)
    with pytest.raises(ValueError):
        R.parse_holdings("<!DOCTYPE html><html>blocked</html>")
    with pytest.raises(ValueError):
        R.parse_holdings(fake_csv(50))            # truncated file is not a full index


def test_members_download_cache_and_fallbacks(S):
    rows, info = R.members(S, downloader=lambda url: fake_csv())
    assert info["source"].startswith("iShares") and len(rows) >= 600
    calls = []
    rows2, info2 = R.members(S, downloader=lambda url: calls.append(url))
    assert info2["source"] == "cache" and not calls                         # weekly cache, no download

    def boom(url):
        raise TimeoutError("offline")
    rows3, info3 = R.members(S, force=True, downloader=boom)
    assert info3["source"] == "cache (stale)" and "TimeoutError" in info3["note"] and len(rows3) == len(rows)
    R._members_cache(S).unlink()
    rows4, info4 = R.members(S, downloader=boom)
    assert info4["source"] == "shipped seed"   # C6: no members seed CSV shipped; the liquid-slice seed covers offline use


def _bars(dv_by_ticker):
    def dl(tickers, period):
        assert period == "1mo"
        out = {}
        for t in tickers:
            if t in dv_by_ticker:
                idx = pd.bdate_range(end="2026-11-20", periods=21)
                out[t] = pd.DataFrame({"Close": 10.0, "Volume": dv_by_ticker[t] * 1e6 / 10.0}, index=idx)
        return out
    return dl


def test_build_slice_filters_by_cap_and_dollar_volume(S):
    rows, _ = R.parse_holdings(fake_csv())
    caps = {r["ticker"]: (5e9 if i % 3 else 0.5e9) for i, r in enumerate(rows)}       # every 3rd is under $1B
    dv = {r["ticker"]: (50.0 - i * 0.05 if i % 4 else 2.0) for i, r in enumerate(rows)}  # every 4th trades < $10M
    S["pv_universe"].update(r2000_max_names=120, r2000_retry_wait_s=0)
    sl = R.build_slice(S, rows, caps_fetcher=lambda t: caps[t], bars_downloader=_bars(dv))
    assert len(sl["tickers"]) == 120 and sl["stats"]["members"] == len(rows)
    for t in sl["tickers"]:
        assert caps[t] >= 1e9 and dv[t] >= 10
    dvs = [sl["dollar_vol_m"][t] for t in sl["tickers"]]
    assert dvs == sorted(dvs, reverse=True)                                         # most liquid first
    assert all(":" in sl["tv"][t] for t in sl["tickers"])


def test_dollar_volume_retries_a_rate_limited_batch():
    calls = []

    def dl(tickers, period):
        calls.append(len(tickers))
        if len(calls) == 1:
            return {}                                     # first try: Yahoo rate limit
        return _bars({t: 20.0 for t in tickers})(tickers, period)
    out = R._dollar_volume([f"T{i}" for i in range(50)], downloader=dl, retry_wait=0)
    assert len(out) == 50 and calls == [50, 50]
    with pytest.raises(RuntimeError):
        R._dollar_volume([f"T{i}" for i in range(250)], downloader=lambda t, p: {}, retry_wait=0)


def test_load_slice_falls_back_and_seed_is_shipped(S):
    S["pv_universe"]["r2000_retry_wait_s"] = 0
    seed = R.load_seed_slice()
    assert 300 <= len(seed["tickers"]) <= 600 and all(":" in v for v in seed["tv"].values())

    def boom(url):
        raise OSError("no network")
    sl, info = R.load_slice(S, downloader=boom, caps_fetcher=lambda t: None, bars_downloader=lambda t, p: {})
    assert info["source"] in ("shipped seed", "cache (stale)") and len(sl["tickers"]) == len(seed["tickers"])
    assert "failed" in info["note"]
    sl2, info2 = R.load_slice(S, offline=True)
    assert len(sl2["tickers"]) == len(seed["tickers"])




def test_options_universe_from_shipped_tradingview_lists():
    S = load_settings()
    u = U.options_universe(S)
    assert 150 <= len(u) <= 260
    # C6: "My Positions" (INSM, TSCO, ...) now comes from the positions service, not a shipped file
    for t in ["SPY", "QQQ", "IWM", "DIA", "SMH", "XLF", "XLK", "XLE", "XLV", "XLI", "XLY", "NVDA", "AAPL"]:
        assert t in u, t
    assert not any(":" in t or t.startswith("#") for t in u)
    held = U.options_universe(S, held=["INSM", "spx"])
    assert held["INSM"] == ["My Positions"] and "SPX" in held
    assert "Index ETFs" in u["SMH"] and "INSM" not in u   # C6: held names join only via held=
    for name in ("Liquid 100", "Nasdaq 100"):
        assert len(U.read_symbol_file(U.OPTIONS_DIR / f"{name}.txt")) == 100


def test_pv_universe_size_with_default_lists_and_slice():
    S = load_settings()
    sl = R.load_seed_slice()
    c = U.pv_universe_counts(S, S["default_lists"], True, sl["tickers"])
    assert 500 <= c["total"] <= 750, c
    assert c["r2000_new"] > 300


def test_pipeline_adds_the_slice_offline_in_demo(S):
    from trading_hub.stocks import pipeline
    from trading_hub.stocks.demo import demo_frames
    sl = R.load_seed_slice()
    names = ["SPY", "QQQ", "IWM", "^VIX", sl["tickers"][0], sl["tickers"][1]]
    b = pipeline.run(S, "free", [], False, ["SPY"], {}, False, None, frames_override=demo_frames(names), demo=True,
                     journal=False, r2000=True)
    assert b["r2000"]["n"] == len(sl["tickers"])
    assert R.LIST_NAME in b["meta"][sl["tickers"][0]].lists


def test_options_pipeline_screens_only_the_options_universe(S):
    from trading_hub.stocks import options_pipeline as OP
    import pv_opt_synth as O
    frames = {"AAPL": O.fresh_breakout(), "SMALLCAP": O.fresh_breakout(), "OTHER": O.pullback(), "QQQ": O.hedge_bounce()}
    picks = pd.DataFrame([{"ticker": "SMALLCAP", "side": "LONG", "setup_name": "26w breakout", "washout_watch": "",
                           "dont_chase": "", "weekly_watch": ""}])
    b = {"analysed": {t: (f, None) for t, f in frames.items()}, "picks": picks, "regime": {"vix": {"level": 20}},
         "sizes": {}, "mode": "free"}
    pos = {"source": "none", "agg": {}, "rows": [], "accounts": [], "note": ""}
    out = OP.run(b, S, demo=True, positions=pos, universe={"AAPL": ["Liquid 100"], "QQQ": ["Index ETFs"]})
    screened = {s["ticker"] for s in out["states"]}
    assert screened == {"AAPL", "SMALLCAP", "QQQ"}                    # OTHER is neither in the list nor a PV long
    sm = next(s for s in out["states"] if s["ticker"] == "SMALLCAP")
    assert any("volume scan" in a for a in sm["also"])
    assert out["universe"]["n_universe"] == 2 and out["universe"]["n_pv_longs"] == 1
    S["options"]["universe_mode"] = "scan"
    out2 = OP.run(b, S, demo=True, positions=pos)
    assert {s["ticker"] for s in out2["states"]} == set(frames)


def test_missing_options_universe_bars_are_loaded_including_cash_indexes(S):
    from trading_hub.stocks import options_pipeline as OP
    import pv_opt_synth as O
    asked = []

    def loader(tickers, settings, mode):
        asked.extend(tickers)
        return {t: O.jumped() for t in tickers}
    b = {"analysed": {}, "picks": pd.DataFrame(), "regime": {}, "sizes": {}, "mode": "free"}
    pos = {"source": "none", "agg": {}, "rows": [], "accounts": [], "note": ""}
    out = OP.run(b, S, positions=pos, bars_loader=loader, universe={"NVDA": ["x"], "SPX": ["x"]},
                 loaders={"yahoo": lambda t, s, spot: {"ticker": t, "spot": spot, "expiries": {}, "notes": [],
                                                       "source": "fake", "earnings": None}})
    assert set(asked) == {"NVDA", "^SPX"}
    assert {s["ticker"] for s in out["states"]} == {"NVDA", "SPX"}


def test_tws_history_requests_are_paced(S):
    from trading_hub.stocks import data as D
    starts = []

    class Bar:
        def __init__(self):
            self.date, self.open, self.high, self.low, self.close, self.volume = pd.Timestamp("2026-11-20").date(), 1, 2, 0.5, 1.5, 9

    class FakeIB:
        async def qualifyContractsAsync(self, c):
            return [c]

        async def reqHistoricalDataAsync(self, c, **kw):
            starts.append(asyncio.get_running_loop().time())
            return [Bar()]

        def disconnect(self):
            pass

    class Stock:
        def __init__(self, *a):
            self.symbol = a[0]

    S["tws"].update(request_gap_s=0.05, concurrency=6)
    class Loop(asyncio.SelectorEventLoop):
        """Its clock jumps to the next timer, so a busy machine can't make two starts look closer than they were asked for."""
        now = 0.0

        def time(self):
            return self.now

        def _run_once(self):
            if not self._ready and self._scheduled:
                self.now = max(self.now, self._scheduled[0].when())
            super()._run_once()

    with asyncio.Runner(loop_factory=Loop) as r:
        out, errs = r.run(D._tws_fetch_async(S, FakeIB(), [f"T{i}" for i in range(8)], {}, None, (Stock, Stock)))
    assert len(out) == 8 and not errs
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert len(gaps) == 7 and min(gaps) >= 0.05 - 1e-9
