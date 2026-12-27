# from: pv tests/test_options_data.py (ported for C6: imports point at trading_hub.stocks)
"""Option chain loaders (Yahoo parsing, read-only TWS snapshots), IV history and IV regime."""

import asyncio
import time
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_data as OD
from trading_hub.stocks.options_math import bs_price
from trading_hub.stocks.timeutil import ET


@pytest.fixture
def S(tmp_path):
    s = load_settings()
    s["journal"] = {"path": str(tmp_path / "journal.sqlite")}
    return s


ASOF = date(2026, 11, 23)


def test_pick_expiries_hits_each_bucket():
    exps = ["2026-11-27", "2026-12-18", "2026-12-24", "2027-01-15", "2027-02-19", "2027-03-19", "2027-06-17"]
    got = OD.pick_expiries(exps, ASOF, load_settings())
    assert got["near"][0] == "2026-12-24" and 24 <= got["near"][1] <= 45
    assert got["mid"][0] in ("2027-01-15", "2027-02-19") and 55 <= got["mid"][1] <= 95
    assert got["far"][0] == "2027-03-19" and got["far"][1] == 116
    assert OD.pick_expiries(["2026-11-27"], ASOF, load_settings()) == {}


def test_norm_row_mid_iv_and_zero_bid_flag(S):
    px = bs_price(100, 105, 60 / 365, 0.04, 0.35, "C")
    r = OD.norm_row(105, px - 0.05, px + 0.05, None, "C", 100, 60, S)
    assert r["two_sided"] and not r["stale"] and r["iv"] == pytest.approx(0.35, abs=0.005)
    assert r["greeks_src"] == "Black-Scholes" and 0.2 < r["delta"] < 0.5
    z = OD.norm_row(105, 0, 1.2, 0.9, "C", 100, 60, S, iv_hint=0.4)
    assert z["stale"] and z["mid_src"] == "last" and z["mid"] == 0.9
    t = OD.norm_row(105, 1.0, 1.2, None, "C", 100, 60, S, greeks={"iv": 0.33, "delta": 0.41, "theta": -0.03, "vega": 0.12})
    assert t["greeks_src"] == "TWS model" and t["delta"] == 0.41 and t["iv"] == 0.33


class FakeChain:
    def __init__(self, spot, dte):
        def df(right):
            rows = []
            for k in [spot * m for m in (0.7, 0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.2, 1.3)]:
                px = bs_price(spot, k, dte / 365, 0.04, 0.4, right)
                rows.append({"strike": float(k), "bid": round(px * 0.97, 2), "ask": round(px * 1.03 + 0.01, 2),
                             "lastPrice": px, "impliedVolatility": 0.4, "openInterest": 100, "volume": 10})
            rows[0]["bid"] = 0.0            # one zero-bid quote
            return pd.DataFrame(rows)
        self.calls, self.puts = df("C"), df("P")


class FakeYF:
    def __init__(self, spot=100.0, earnings=None):
        self.spot, self.earnings, self.asked = spot, earnings, []

    def Ticker(self, sym):
        self.asked.append(sym)
        yf = self
        return SimpleNamespace(fast_info={"last_price": yf.spot},
                               options=["2026-12-24", "2027-01-29", "2027-03-19"],
                               option_chain=lambda e: FakeChain(yf.spot, (date.fromisoformat(e) - ASOF).days),
                               calendar={"Earnings Date": [yf.earnings]} if yf.earnings else {})


def test_yahoo_chain_parsing_after_hours_and_earnings(S):
    yf = FakeYF(earnings=date(2099, 1, 2))
    sat = datetime(2026, 11, 21, 12, 0, tzinfo=ET)
    ch = OD.yahoo_chain("abc", S, asof=ASOF, yf_module=yf, now=sat)
    assert ch["ticker"] == "ABC" and len(ch["expiries"]) == 3 and ch["earnings"] == "2099-01-02"
    assert ch["after_hours"] and any(OD.AFTER_HOURS_NOTE in n for n in ch["notes"])
    assert ch["atm_iv"] == pytest.approx(40, abs=2)
    assert "Melbourne" in ch["fetched"] and "ET" in ch["fetched"]
    e = next(iter(ch["expiries"].values()))
    assert any(r["stale"] for r in e["calls"])
    assert OD.earnings_cross(ch, "2099-03-01") and OD.earnings_cross(ch, "2098-12-01") is None


def test_yahoo_index_symbols_and_no_earnings_lookup_for_funds(S):
    yf = FakeYF(spot=6600, earnings=date(2099, 1, 2))
    ch = OD.yahoo_chain("SPX", S, asof=ASOF, yf_module=yf)
    assert yf.asked == ["^SPX"] and ch["earnings"] is None
    ch = OD.yahoo_chain("QQQ", S, asof=ASOF, yf_module=FakeYF(earnings=date(2099, 1, 2)))
    assert ch["earnings"] is None


# ---------------------------------------------------------------- TWS fake (read-only snapshots)

def _fake_chain(S, sym, spot, fake, stats):
    FakeIB, Index, Option, Stock = fake
    return OD._tws_chain_async(S, FakeIB(), sym, spot, ASOF, (Index, Option, Stock), stats)


def make_fake_ib(seen):
    class Contract:
        def __init__(self, sym, *a, **k):
            self.symbol, self.args, self.kw = sym, a, k
            self.secType = type(self).__name__.upper()[:3] if type(self).__name__ != "Option" else "OPT"
            self.conId = 0
            self.strike = a[1] if type(self).__name__ == "Option" else None
            self.right = a[2] if type(self).__name__ == "Option" else None

    class Stock(Contract):
        pass

    class Index(Contract):
        pass

    class Option(Contract):
        pass

    class FakeIB:
        def __init__(self):  # C6: the shared connection is already open; nothing here connects
            seen.update(open=0, max_open=0, reqs=[], cancels=0)

        def reqMarketDataType(self, t):
            seen["mdt"] = t

        async def qualifyContractsAsync(self, *cs):
            for c in cs:
                c.conId = 1
            return list(cs)

        def reqMktData(self, c, gl="", snapshot=False, regulatorySnapshot=False):
            seen["reqs"].append((snapshot, regulatorySnapshot))
            seen["open"] += 1
            seen["max_open"] = max(seen["max_open"], seen["open"])
            if c.secType != "OPT":
                return SimpleNamespace(bid=99.9, ask=100.1, last=100.0, close=99.0, modelGreeks=None)
            px = bs_price(100, c.strike, 31 / 365, 0.04, 0.3, c.right)
            mg = SimpleNamespace(impliedVol=0.3, delta=0.5 if c.right == "C" else -0.5, theta=-0.05, vega=0.1)
            return SimpleNamespace(bid=round(px * 0.98, 2), ask=round(px * 1.02 + 0.01, 2), last=None, close=None,
                                   modelGreeks=mg, volume=5)

        def cancelMktData(self, c):
            seen["cancels"] += 1
            seen["open"] -= 1

        async def reqSecDefOptParamsAsync(self, sym, fut, sec, con):
            return [SimpleNamespace(exchange="SMART", tradingClass=sym,
                                    expirations=["20261224", "20270129", "20270319", "20270618"],
                                    strikes=[float(k) for k in range(50, 160, 5)])]

        def disconnect(self):
            seen["disconnected"] = True

    return FakeIB, Index, Option, Stock


def test_tws_chain_is_readonly_snapshot_batched(S):
    seen, stats = {}, {}
    S["options"]["tws_snapshot_wait"] = 0.01
    ch = asyncio.run(_fake_chain(S, "NVDA", None, make_fake_ib(seen), stats))
    assert "clientId" not in seen and "disconnected" not in seen    # C6: shared client 50, never connects/disconnects
    assert seen["mdt"] == 2
    assert all(s is True and r is False for s, r in seen["reqs"])          # every request is a one-off snapshot
    assert stats["batches"] and max(stats["batches"]) <= 25 and stats["max_open"] <= 25
    assert seen["cancels"] == 0        # TWS ends a snapshot itself; a cancel would end another reader's stream
    assert ch["source"].startswith("TWS (OPRA, read-only snapshot)") and len(ch["expiries"]) == 3
    r = next(iter(ch["expiries"].values()))["calls"][0]
    assert r["greeks_src"] == "TWS model" and r["iv"] == 0.3
    n_k = len(OD._target_strikes([float(k) for k in range(50, 160, 5)], 100.0, S))
    assert 6 <= n_k <= 8 and sum(stats["batches"]) == 3 * n_k * 2          # 3 expiries x 6-8 strikes x C/P


def test_spot_is_not_the_middle_of_a_wide_quote(S):
    """BUG-29: after hours LMT was quoted so wide that the middle sat 2% under its close, and the strikes followed it."""
    def t(**k):
        return SimpleNamespace(**{"bid": None, "ask": None, "last": None, "close": None, **k})
    assert OD.underlying_price(t(bid=99.9, ask=100.1, last=99.0)) == (pytest.approx(100.0), "TWS now")
    assert OD.underlying_price(t(bid=95.0, ask=101.0, last=100.5, close=99.0)) == (100.5, "TWS last trade")
    assert OD.underlying_price(t(bid=101.0, ask=100.0, last=100.5)) == (100.5, "TWS last trade")     # crossed
    assert OD.underlying_price(t(last=6600.0)) == (6600.0, "TWS last trade")                          # an index
    assert OD.underlying_price(t(bid=95.0, ask=101.0, close=99.0)) == (99.0, "TWS previous close")
    assert OD.underlying_price(t(bid=95.0, ask=101.0, last=float("nan"))) is None                     # no guess
    assert OD.underlying_price(t(bid=-1.0, ask=-1.0)) is None


def test_the_chain_waits_for_the_last_trade_and_says_where_spot_came_from(S):
    seen = {}
    S["options"]["tws_snapshot_wait"] = 1.0
    fake = make_fake_ib(seen)
    quote = SimpleNamespace(bid=95.0, ask=101.0, last=None, close=98.0, modelGreeks=None)
    inner = fake[0].reqMktData

    def late(self, c, *a, **k):
        if c.secType == "OPT":
            return inner(self, c, *a, **k)
        inner(self, c, *a, **k)
        asyncio.get_running_loop().call_later(0.1, setattr, quote, "last", 100.4)
        return quote
    fake[0].reqMktData = late
    ch = asyncio.run(_fake_chain(S, "LMT", 100.0, fake, {}))
    assert (ch["spot"], ch["spot_src"]) == (100.4, "TWS last trade")


def test_tws_batch_setting_can_not_exceed_25(S):
    seen, stats = {}, {}
    S["options"].update(tws_batch=80, tws_snapshot_wait=0.01)
    asyncio.run(_fake_chain(S, "SPX", 100.0, make_fake_ib(seen), stats))
    assert max(stats["batches"]) <= 25


def test_tws_chain_thread_wrapper(S):
    seen = {}
    S["options"]["tws_snapshot_wait"] = 0.01
    FakeIB, Index, Option, Stock = make_fake_ib(seen)

    class Reader:  # stands in for data.TwsReader (runs the coroutine on the shared connection's loop)
        ib = FakeIB()

        def run(self, coro, timeout):
            return asyncio.run(coro)
    ch = OD.tws_chain("AAPL", S, Reader(), 100.0, classes=(Index, Option, Stock))
    assert ch["ticker"] == "AAPL" and "disconnected" not in seen


def test_load_chain_falls_back_to_yahoo_and_demo(S):
    def boom(*a, **k):
        raise TimeoutError("no TWS")
    ch = OD.load_chain("NVDA", S, 100.0, 30, tws=7496,
                       loaders={"tws": boom, "yahoo": lambda t, s, spot: {"ticker": t, "notes": ["y"], "source": "Yahoo"}})
    assert ch["source"] == "Yahoo" and "TimeoutError" in ch["notes"][0]
    d = OD.load_chain("NVDA", S, 100.0, 30, demo=True)
    assert d["source"].startswith("DEMO") and len(d["expiries"]) == 3


def test_iv_history_and_regime(S):
    """v2.3 (answer 5, review #7): IV / max(HV20, HV60) with 0.95 / 1.30, then IV percentile, then IV Rank."""
    r = OD.iv_regime(30.0, 30.0, [], S)
    assert r["ratio"] == 1.0 and r["regime"] == "Normal" and "IV/HV20" in r["basis"]
    assert OD.iv_regime(28.0, 30.0, [], S)["regime"] == "Cheap"            # 0.93 < 0.95
    assert OD.iv_regime(38.0, 30.0, [], S)["regime"] == "Normal"           # 1.27: was Rich at 1.15
    assert OD.iv_regime(40.0, 30.0, [], S)["regime"] == "Rich"
    r60 = OD.iv_regime(40.0, 30.0, [], S, hv60=36.0)                       # vs the higher HV: 1.11
    assert r60["regime"] == "Normal" and "HV60" in r60["basis"] and r60["hv_ref"] == 36.0
    assert OD.iv_regime(None, 30.0, [], S)["regime"] == "Unknown"
    for i in range(19):
        OD.save_iv(S, f"2026-10-{i + 1:02d}", "nvda", 30.0 + i, 40.0, 45.0, "Yahoo")
    OD.save_iv(S, "2026-10-01", "NVDA", 30.0, 40.0, 45.0, "Yahoo")              # same day replaces, no duplicate
    OD.save_iv(S, "2026-10-25", "NVDA", 99.0, 40.0, 45.0, "DEMO (synthetic)")  # demo never saved
    h = OD.iv_series(S, "NVDA")
    assert len(h) == 19
    assert OD.iv_regime(48.0, 40.0, h, S)["pctile"] is None                   # 19 < 20: still the ratio
    OD.save_iv(S, "2026-10-20", "NVDA", 49.0, 40.0, 45.0, "Yahoo")
    h = OD.iv_series(S, "NVDA")
    assert OD.iv_last_date(S, "nvda") == "2026-10-20" and OD.iv_last_date(S, "AAPL") is None   # demo day not counted
    rr = OD.iv_regime(32.0, 40.0, h, S)
    assert rr["pctile"] is not None and rr["rank"] is None and rr["regime"] == "Cheap"
    assert "IV percentile" in rr["basis"] and "IV Rank" not in rr["basis"].split("(")[0]
    assert OD.iv_regime(60.0, 20.0, h, S)["regime"] == "Rich"
    rank = OD.iv_regime(50.0, 40.0, [30.0 + (i % 40) for i in range(130)], S)
    assert rank["rank"] is not None and "IV Rank" in rank["basis"]
    e = OD.iv_regime(60.0, 30.0, [], S, earnings_in_near="2026-12-05")
    assert e["regime"] == "Earnings" and "earnings" in e["basis"]


def test_iv_history_by_source_family(S):
    """v2.3 (review #7): TWS model IV and Yahoo Black-Scholes IV are kept apart."""
    OD.save_iv(S, "2026-11-01", "QQQ", 20.0, 18, 19, "TWS (OPRA, read-only snapshot)")
    OD.save_iv(S, "2026-11-02", "QQQ", 25.0, 18, 19, "Yahoo (delayed / last published)")
    assert OD.iv_series(S, "QQQ", "TWS") == [20.0] and OD.iv_series(S, "QQQ", "Yahoo") == [25.0]
    assert OD.iv_series(S, "SPY", "TWS") == []
    assert OD.source_family("Yahoo BS (sweep)") == "Yahoo"


def test_iv_sweep_saves_the_universe_once_a_day(S):
    got = OD.iv_sweep(["AAA", "BBB", "CCC"], S, "2026-11-24",
                      fetch=lambda t, s, spot: (None, "no expiries") if t == "CCC" else (30.0, "Yahoo BS (sweep)"))
    assert got["saved"] == 2 and len(got["failed"]) == 1
    again = OD.iv_sweep(["AAA", "BBB"], S, "2026-11-24", fetch=lambda t, s, spot: (31.0, "Yahoo BS (sweep)"))
    assert again["saved"] == 0 and again["skipped"] == 2


def test_atm_iv_ignores_stale_rows_and_term_structure(S):
    """v2.3 (review #9): a one-sided quote never sets the ATM IV (display-only fallback)."""
    rows = lambda two: [OD.norm_row(k, 1.0 if two else 0, 1.2, 1.1, "C", 100.0, 30, S) for k in (95.0, 100.0, 105.0)]
    ch = {"spot": 100.0, "ticker": "X", "notes": [],
          "expiries": {"2026-12-24": {"dte": 30, "bucket": "near", "calls": rows(False), "puts": []}}}
    ch = OD._finish(ch, S)
    assert ch["atm_iv"] is None and ch["atm_iv_stale"] is not None
    ch2 = {"spot": 100.0, "ticker": "X", "notes": [],
           "expiries": {"2026-12-24": {"dte": 30, "bucket": "near", "calls": rows(True), "puts": []}}}
    ch2 = OD._finish(ch2, S)
    assert ch2["atm_iv"] is not None and ch2["term"].get("near") == ch2["atm_iv"]


def test_pick_expiries_never_reuses_one(S):
    """v2.3 (review #12): expiries 52 and 100 days out used to give 'near' and 'mid' the same 52-day expiry."""
    from datetime import date
    asof = date(2026, 11, 24)
    exps = [(pd.Timestamp(asof) + pd.Timedelta(days=d)).date().isoformat() for d in (52, 100)]
    got = OD.pick_expiries(exps, asof, S)
    used = [v[0] for v in got.values()]
    assert len(used) == len(set(used))


def test_wait_filled_needs_a_two_sided_quote():
    """v2.3 (review #4): model Greeks alone no longer count as filled."""
    from types import SimpleNamespace as NS
    greeks_only = NS(bid=float("nan"), ask=float("nan"), last=None, close=None, modelGreeks=NS(impliedVol=0.3))
    t0 = time.time()
    asyncio.run(OD._wait_filled([greeks_only], 0.6))
    assert time.time() - t0 >= 0.5                                             # kept waiting to the timeout
    two = NS(bid=1.0, ask=1.1, modelGreeks=None)
    t0 = time.time()
    asyncio.run(OD._wait_filled([two], 2.0))
    assert time.time() - t0 < 0.5
    idx = NS(bid=-1, ask=-1, last=6000.0, close=None)                          # index underlying: last is enough
    t0 = time.time()
    asyncio.run(OD._wait_filled([idx], 2.0, OD._spot_ready))
    assert time.time() - t0 < 0.5


def test_tws_strikes_by_delta_cover_both_sides(S):
    """v2.3 (review #13): ~12 strikes per expiry from 10 to 90 delta when HV is known."""
    ks = [float(k) for k in range(300, 1000, 5)]
    pick = OD._target_strikes(ks, 640.0, S, dte=37, sigma=0.22)
    assert 10 <= len(pick) <= 12 and min(pick) <= 640 * 0.93 and max(pick) >= 640 * 1.04


def test_tws_chain_fills_earnings_or_flags_unknown(S):
    ch = OD.load_chain("NVDA", S, 100.0, 30, tws=7496,
                       loaders={"tws": lambda t, s, p, spot: {"ticker": t, "notes": [], "source": "TWS", "earnings": None},
                                "earnings": lambda t: "2027-02-25"})
    assert ch["earnings"] == "2027-02-25" and ch["earnings_unknown"] is False
    ch2 = OD.load_chain("NVDA", S, 100.0, 30, tws=7496,
                        loaders={"tws": lambda t, s, p, spot: {"ticker": t, "notes": [], "source": "TWS", "earnings": None},
                                 "earnings": lambda t: None})
    assert ch2["earnings_unknown"] is True and any("unknown" in n for n in ch2["notes"])
    etf = OD.load_chain("SPY", S, 600.0, 15, tws=7496,
                        loaders={"tws": lambda t, s, p, spot: {"ticker": t, "notes": [], "source": "TWS", "earnings": None},
                                 "earnings": lambda t: None})
    assert etf["earnings_unknown"] is False


def test_tws_strikes_prefer_round_and_retry_unlisted(S):
    """v2.2.1: the secdef strike list is a union over expiries; odd strikes are often unlisted on monthlies."""
    ks = [float(k) for k in range(540, 760)]
    pick = OD._target_strikes(ks, 643.0, S)
    assert all(k % 5 == 0 for k in pick) and 640.0 in pick
    assert OD._alt_strike([600.0, 601.0, 603.0, 605.0], 603.0, set()) == 605.0
    assert OD._alt_strike([600.0, 605.0], 605.0, {600.0}) is None
    # small stocks keep the nearest strike
    assert OD._target_strikes([7.5, 8.0, 8.5, 9.0, 9.5, 10.0], 8.6, S)


def test_tws_unlisted_strikes_are_replaced(S):
    seen, stats = {}, {}
    S["options"]["tws_snapshot_wait"] = 0.01
    FakeIB, Index, Option, Stock = make_fake_ib(seen)

    class PickyIB(FakeIB):
        async def qualifyContractsAsync(self, *cs):
            out = []
            for c in cs:
                if c.secType == "OPT" and c.strike == 95.0 and c.right == "C":
                    continue                        # unlisted on this expiry
                c.conId = 1
                out.append(c)
            return out
    ch = asyncio.run(_fake_chain(S, "NVDA", None, (PickyIB, Index, Option, Stock), stats))
    assert stats["unlisted"] == 3 and stats["substituted"] == 3
    calls = next(iter(ch["expiries"].values()))["calls"]
    assert 95.0 not in [r["strike"] for r in calls] and len(calls) == len(next(iter(ch["expiries"].values()))["puts"])


def test_wait_filled_ends_on_its_deadline_and_takes_a_last_look():
    """23 Dec 2026: on a busy machine the last quarter-second sleep ran past the end, and a quote that came in meanwhile was
    missed (the flaky chain test)."""
    from types import SimpleNamespace as NS
    looks = []

    def ready(t):
        looks.append(1)
        return False
    t0 = time.time()
    asyncio.run(OD._wait_filled([NS()], 0.1, ready, poll=30.0))
    assert time.time() - t0 < 5 and len(looks) == 2                            # once at the start, once at the end
