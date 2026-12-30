# from: pv tests/test_data_and_safety.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_tws_fetch_is_readonly_with_own_client_id, test_codebase_has_no_order_code, test_client_id_is_not_the_fly_apps, test_port_8502_and_instance_reuse_kept, test_nothing_shipped_contains_order_code
"""Data fallback order and the look-only guarantee."""

import re
from pathlib import Path

import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import data as D
import pv_synth as synth

APP = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings(tmp_path):
    s = load_settings()
    s["data"]["cache_dir"] = str(tmp_path / "cache")
    return s


def _ok(tickers):
    return {t: synth.frame([1, 2, 3], [1, 1, 1]) for t in tickers}


def test_no_tws_falls_back_to_yahoo(settings):
    res = D.load_universe(settings, ["AAA", "BBB"], fetchers={
        "probe": lambda s: None,
        "tws": lambda *a, **k: pytest.fail("TWS must not be called"),
        "yfinance": lambda s, t, force, prog: (_ok(t), {}),
        "stooq": lambda *a, **k: pytest.fail("Stooq not needed"),
    })
    assert res.primary == "Yahoo" and set(res.frames) == {"AAA", "BBB"}
    assert any("TWS not connected" in n for n in res.notes)


def test_tws_used_when_reachable_and_gaps_filled_by_yahoo(settings):
    res = D.load_universe(settings, ["AAA", "BBB"], fetchers={
        "probe": lambda s: 7497,
        "tws": lambda s, port, t, prog, **k: ({"AAA": synth.frame([1, 2], [1, 1])}, {"BBB": "no permission"}),
        "yfinance": lambda s, t, force, prog: (_ok(t), {}),
    })
    assert res.primary == "TWS" and res.tws_port == 7497
    assert res.source_by_ticker == {"AAA": "TWS", "BBB": "Yahoo"}


def test_tws_error_falls_back(settings):
    def boom(*a, **k):
        raise TimeoutError()
    res = D.load_universe(settings, ["AAA"], fetchers={
        "probe": lambda s: 7496, "tws": boom,
        "yfinance": lambda s, t, force, prog: (_ok(t), {}),
    })
    assert res.source_by_ticker == {"AAA": "Yahoo"}
    assert any("TimeoutError" in n for n in res.notes)


def test_stooq_is_skipped_without_api_key(settings):
    settings["data"]["stooq_apikey"] = ""
    D.write_cache(settings, "yfinance", "CCC", synth.frame([5, 6], [1, 1]))
    res = D.load_universe(settings, ["CCC"], mode="free", fetchers={
        "yfinance": lambda s, t, force, prog: ({}, {x: "down" for x in t}),
        "stooq": lambda *a, **k: pytest.fail("Stooq must be off without a key"),
    })
    assert res.source_by_ticker == {"CCC": "Yahoo cache"}


def test_yahoo_failure_goes_to_stooq_then_cache(settings):
    settings["data"]["stooq_apikey"] = "test-key"
    D.write_cache(settings, "yfinance", "CCC", synth.frame([5, 6], [1, 1]))
    res = D.load_universe(settings, ["AAA", "CCC"], mode="free", fetchers={
        "yfinance": lambda s, t, force, prog: ({}, {x: "down" for x in t}),
        "stooq": lambda s, t, prog: ({"AAA": synth.frame([1, 2], [1, 1])}, {"CCC": "blocked"}),
    })
    assert res.source_by_ticker == {"AAA": "Stooq", "CCC": "Yahoo cache"}
    assert res.missing == []


def test_tws_only_mode_does_not_use_free_data(settings):
    res = D.load_universe(settings, ["AAA"], mode="tws", fetchers={
        "probe": lambda s: None,
        "yfinance": lambda *a, **k: pytest.fail("free data must not be used in TWS-only mode"),
    })
    assert res.missing == ["AAA"]


def test_stooq_browser_check_is_detected(settings):
    settings["data"]["stooq_apikey"] = "test-key"

    class R:
        status_code = 200
        text = "<!DOCTYPE html><html>verify</html>"
    frames, errs = D.fetch_stooq(settings, ["AAA"], getter=lambda url, **kw: R())
    assert not frames and "browser check" in errs["AAA"]


def test_stooq_csv_parses(settings):
    settings["data"]["stooq_apikey"] = "test-key"

    class R:
        status_code = 200
        text = "Date,Open,High,Low,Close,Volume\n2026-11-19,1,2,0.5,1.5,100\n2026-11-20,1.5,2,1,1.8,200\n"
    frames, errs = D.fetch_stooq(settings, ["AAA"], getter=lambda url, **kw: R())
    assert frames["AAA"]["Close"].iloc[-1] == 1.8


def test_merge_tail_overwrites_partial_bar():
    old = synth.frame([1, 2, 3], [1, 1, 1])
    new = old.iloc[-1:].copy()
    new["Close"] = 9.0
    m = D.merge_tail(old, new)
    assert len(m) == 3 and m["Close"].iloc[-1] == 9.0


def test_cache_roundtrip(settings):
    df = synth.frame([1, 2, 3], [1, 2, 3])
    D.write_cache(settings, "yfinance", "^VIX", df)
    back = D.read_cache(settings, "yfinance", "^VIX")
    assert list(back["Close"]) == [1, 2, 3]



def test_an_unreadable_older_parquet_does_not_hide_the_csv(settings):
    """BUG-28 (22 Dec 2026): parquet files from a time pyarrow was installed made 600 cached names look uncached."""
    import os
    old = D._cache_path(settings, "yfinance", "AAA")
    old.write_bytes(b"PAR1 not readable here")
    os.utime(old, (1_000_000_000, 1_000_000_000))
    csv = old.with_suffix(".csv")
    synth.frame([1, 2, 3], [1, 1, 1]).to_csv(csv)
    assert list(D.read_cache(settings, "yfinance", "AAA")["Close"]) == [1, 2, 3]
    assert D.cache_age_days(settings, "yfinance", "AAA") < 1            # the CSV's age, not the old parquet's
    # a tail download keeps the full-refresh clock on the file it writes
    import time
    was = time.time() - 3 * 86400
    os.utime(csv, (was, was))
    asked = []

    def dl(chunk, period):
        asked.append(period)
        return {"AAA": synth.frame([3, 4], [1, 1])}
    frames, errs = D.fetch_yfinance(settings, ["AAA"], downloader=dl)
    assert asked == ["1mo"] and not errs and frames["AAA"]["Close"].iloc[-1] == 4
    assert 2.9 < D.cache_age_days(settings, "yfinance", "AAA") < 3.1



def test_a_split_downloads_the_whole_history_again(settings):
    """A one-month tail in post-split prices must not be glued onto a history in the old ones."""
    whole = synth.frame([100 + i for i in range(40)], [1] * 40)
    D.write_cache(settings, "yfinance", "AAA", whole)
    after = whole.assign(**{c: whole[c] / 4 for c in ("Open", "High", "Low", "Close")})
    asked = []

    def dl(chunk, period):
        asked.append(period)
        return {"AAA": after.iloc[-20:] if period == "1mo" else after}
    frames, errs = D.fetch_yfinance(settings, ["AAA"], downloader=dl)
    assert asked == ["1mo", "10y"] and not errs
    assert frames["AAA"]["Close"].pct_change().abs().max() < 0.05
    assert not D.rescaled(whole, whole.iloc[-20:]) and not D.rescaled(None, whole) and D.rescaled(whole, after)


FORBIDDEN = [r"placeOrder", r"cancelOrder", r"reqGlobalCancel", r"whatIfOrder", r"bracketOrder",
             r"\bMarketOrder\b", r"\bLimitOrder\b", r"\bStopOrder\b", r"\bOrder\(", r"transmit\s*=",
             r"reqOpenOrders", r"oneCancelsAll"]










# C6: replaces PV's test_tws_fetch_is_readonly_with_own_client_id. The hub never connects here: bars come over
# the app's one read-only connection (core/tws.py, client 50); the guard in tests/test_no_order_code.py covers order code.
def test_tws_fetch_uses_the_shared_connection_and_never_connects(settings):
    seen = {}

    class Bar:
        def __init__(self, d):
            self.date, self.open, self.high, self.low, self.close, self.volume = d, 1, 2, 0.5, 1.5, 100

    class FakeIB:
        def __getattr__(self, name):  # connect / connectAsync / disconnect would land here
            seen.setdefault("other", []).append(name)
            raise AssertionError(f"unexpected IB call {name}")

        async def qualifyContractsAsync(self, c):
            return [c]

        async def reqHistoricalDataAsync(self, c, **kw):
            seen["what"] = kw["whatToShow"]
            return [Bar(pd.Timestamp("2026-11-19").date()), Bar(pd.Timestamp("2026-11-20").date())]

    class Stock:
        def __init__(self, sym, ex, cur):
            self.symbol = sym

    class Index(Stock):
        pass

    import asyncio
    out, errs = asyncio.run(D._tws_fetch_async(settings, FakeIB(), ["BRK-B", "^VIX"], {}, None, (Index, Stock)))
    assert "other" not in seen and seen["what"] == "TRADES"
    assert set(out) == {"BRK-B", "^VIX"} and not errs
    assert D._tws_symbol("BRK-B") == "BRK B"


def test_tws_reader_refuses_to_block_its_own_loop():
    import asyncio

    async def main():
        r = D.TwsReader(ib=object(), loop=asyncio.get_running_loop())

        async def coro():
            return 1
        with pytest.raises(RuntimeError):
            r.run(coro(), 1)
    asyncio.run(main())


def test_stocks_package_never_opens_its_own_tws_connection():
    import ast as _ast
    from pathlib import Path as _P
    root = _P(D.__file__).resolve().parent
    for p in root.rglob("*.py"):
        tree = _ast.parse(p.read_text(encoding="utf-8"))
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Attribute):
                assert node.attr not in ("connect", "connectAsync", "disconnect"), f"{p.name}:{node.lineno}"
            if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name):
                assert node.func.id != "IB", f"{p.name}:{node.lineno}: IB()"


def _decimal_ib(days, closes):
    from decimal import Decimal
    from types import SimpleNamespace as NS

    class IB:
        async def qualifyContractsAsync(self, c):
            return [c]

        async def reqHistoricalDataAsync(self, c, **kw):
            return [NS(date=d.date(), open=Decimal(str(x)), high=Decimal(str(x + 1)), low=Decimal(str(x - 1)), close=Decimal(str(x)), volume=Decimal("100")) for d, x in zip(days, closes)]
    return IB()


def test_tws_bars_in_decimals_are_glued_onto_the_saved_ones(settings):
    """BUG-217: ib_async 3.1 sends a bar's prices as Decimal. Compared with the saved floats that raised, and every TWS name fell back to old files."""
    import asyncio

    import numpy as np
    old = synth.frame([100 + i for i in range(80)], [1] * 80)
    D.write_cache(settings, "tws", "AAA", old)
    days = [*old.index[-5:], old.index[-1] + pd.Timedelta(days=3)]
    ib = _decimal_ib(days, [*old["Close"].iloc[-5:], 181.5])

    class Tws:
        def __init__(self):
            self.ib = ib

        def run(self, coro, budget):
            return asyncio.run(coro)

    class C:
        def __init__(self, *a):
            pass
    frames, errs = D.fetch_tws(settings, Tws(), ["AAA"], classes=(C, C))
    assert not errs and frames["AAA"].index[-1] == days[-1] and frames["AAA"]["Close"].iloc[-1] == 181.5
    assert len(frames["AAA"]) == 81 and all(frames["AAA"][c].dtype == np.float64 for c in ("Open", "High", "Low", "Close"))


def test_the_other_readers_of_tws_bars_take_decimals():
    from decimal import Decimal
    from types import SimpleNamespace as NS

    from trading_hub.positions import settlement
    from trading_hub.risk import metrics
    days = pd.bdate_range(end="2026-12-14", periods=60)
    bars = [NS(date=d.date(), open=Decimal("0.2"), high=Decimal("0.4"), low=Decimal("0.1"), close=Decimal("0.2") + Decimal(i) / 1000) for i, d in enumerate(days)]
    rec = metrics.iv_record(bars, None)
    assert "error" not in rec and isinstance(rec["iv"], float)
    got = settlement.pick_print(bars, {"20261211"}, "20261214")
    assert got
    assert all(isinstance(x[k], float) for x in got.values() for k in ("open", "high", "low", "close"))


def test_saved_bars_come_from_the_source_with_the_newest(settings):
    """BUG-217: a TWS file of last week won over today's Yahoo file, because TWS stood first."""
    df = synth.frame([100 + i for i in range(80)], [1] * 80)
    D.write_cache(settings, "tws", "AAA", df.iloc[:-6])
    D.write_cache(settings, "yfinance", "AAA", df)
    res = D.load_universe(settings, ["AAA"], mode="free", fetchers={"yfinance": lambda s, t, force, prog: ({}, {x: "down" for x in t})})
    assert res.source_by_ticker == {"AAA": "Yahoo cache"} and res.frames["AAA"].index[-1] == df.index[-1]


def test_a_lost_yahoo_batch_is_asked_for_once_more(settings):
    asked = []

    def dl(chunk, period):
        asked.append(list(chunk))
        if len(asked) == 2:
            raise OSError("unable to open database file")
        return {t: synth.frame([1, 2, 3], [1, 1, 1]) for t in chunk if t != "T79"}
    frames, errs = D.fetch_yfinance(settings, [f"T{i}" for i in range(80)], downloader=dl)
    assert [len(x) for x in asked] == [40, 40, 20, 20] and set(errs) == {"T79"} and len(frames) == 79      # the second batch again, in two; never a third time
    asked.clear()
    down = D.fetch_yfinance(settings, ["AAA", "BBB"], downloader=lambda c, p: asked.append(c) or {})
    assert len(asked) == 1 and set(down[1]) == {"AAA", "BBB"}      # Yahoo gave nothing at all: not worth asking again


def test_a_scan_says_how_many_charts_are_old():
    from types import SimpleNamespace as NS

    from trading_hub.stocks import service
    df = synth.frame([1, 2, 3], [1, 1, 1])
    b = {"last_bar": df.index[-1], "res": NS(frames={"AAA": df, "BBB": df.iloc[:-1], "^VIX": df.iloc[:-2]}, notes=["TWS bars failed (x); using free data."])}
    assert service.old_charts(b) == {"n": 1, "of": 2, "why": "TWS bars failed (x); using free data."}
    assert service.old_charts({**b, "demo": True}) is None and service.old_charts(None) is None
    assert service.old_charts({**b, "res": NS(frames={"AAA": df}, notes=[])}) is None
