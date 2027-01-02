# from: pv tests/test_v241.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_app_status_bar_has_the_iv_sweep_chip
"""v2.4.1: earnings short-leg CHECK only for credit / short-vega cards; automatic once-a-day IV sweep (mock clock)."""

import copy
import json
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from pv_compat import load_settings
from trading_hub.stocks import iv_auto as IVA
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_structures as OB
from test_pv_options_structures import FIX, chain, cs_for

ET = ZoneInfo("America/New_York")


def et(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=ET)


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIX.read_text(encoding="utf-8"))


@pytest.fixture
def S(tmp_path):
    s = copy.deepcopy(load_settings())
    s.setdefault("journal", {})["path"] = str(tmp_path / "j.sqlite")
    s["iv_sweep"] = {"auto": True, "start_et": "10:00", "end_et": "16:00", "pause_s": 1.0, "retries": 2, "backoff_s": 5.0}
    return s


# ---------------------------------------------------------------- 1. earnings CHECK only for premium sellers

def _through(ch, st):
    """Put the report on the short leg's expiry so the short leg is open through it."""
    ch = dict(ch)
    ch["earnings"] = min(l.expiry for l in st.legs if l.qty < 0)
    return ch


def test_bull_call_debit_spread_spanning_earnings_is_a_note_not_a_check(raw, S):
    ch = chain(raw, S, "QQQ")
    cs = cs_for("QQQ", state="Fresh Breakout")
    st0, _ = OB.bull_call(ch, cs, S, "MGN")
    assert st0 is not None and st0.net_mid > 0
    st, _ = OB.bull_call(_through(ch, st0), cs, S, "MGN")
    assert st.earnings_short is False and st.earnings_span is True
    assert not any("through earnings" in c for c in st.checks)
    assert any(n.startswith("Spans earnings") for n in st.notes)
    assert st.liquidity == st0.liquidity                      # earnings did not change the status


def test_bull_put_credit_spread_spanning_earnings_is_still_a_check(raw, S):
    S["options"].update(put_spread_min_credit_pct=10, csp_min_credit_pct=1)      # the fixture's credits are thin
    for build, t in ((OB.bull_put, "NVDA"), (OB.csp, "QQQ")):
        ch = chain(raw, S, t)
        cs = cs_for(t, state="Pullback to Support")
        st0, _ = build(ch, cs, S, "MGN")
        assert st0 is not None
        st, _ = build(_through(ch, st0), cs, S, "MGN")
        assert st.earnings_short is True and st.liquidity != "PASS"
        assert any("through earnings" in c for c in st.checks)


def _stc(key, net_mid=0.0, vega=0.0):
    return OB.Structure(key, key, "XYZ", [], 100.0, net_mid=net_mid, greeks={"vega": vega})


@pytest.mark.parametrize("key", ["bull_put", "csp", "diagonal"])
def test_named_credit_structures_sell_premium(key):
    assert OB.sells_premium(_stc(key, net_mid=+0.5, vega=+3))       # even if it happens to price as a debit


@pytest.mark.parametrize("key", ["bull_call", "zebra"])
def test_named_debit_structures_do_not(key):
    assert not OB.sells_premium(_stc(key, net_mid=-0.2, vega=-5))   # even with an odd net credit / short vega


def test_bear_iron_reversal_depends_on_its_net_price_and_vega():
    assert not OB.sells_premium(_stc("bear_ir", net_mid=+0.4, vega=+1))   # net debit, long vega: note only
    assert OB.sells_premium(_stc("bear_ir", net_mid=-0.3, vega=+1))       # net credit
    assert OB.sells_premium(_stc("bear_ir", net_mid=+0.1, vega=-2))       # net short vega
    assert OB.sells_premium(_stc("something_new", net_mid=+0.1, vega=-0.5))


def test_drop_mode_keeps_debit_cards_that_only_span_earnings(raw, S):
    S["options"]["earnings_short_leg"] = "drop"
    ch = chain(raw, S, "QQQ")
    ch["earnings"] = "2026-12-01"                                  # inside every expiry
    out = OB.propose(cs_for("QQQ", state="Fresh Breakout"), ch, {"regime": "Normal"}, "MGN", S)
    assert all(not s.earnings_short for s in out["top"])
    assert all(not OB.sells_premium(s) for s in out["top"])


# ---------------------------------------------------------------- 2. automatic IV sweep (mock clock)

def test_window_is_10_to_16_et_on_trading_days_only(S):
    assert not IVA.in_window(S, et("2026-11-24 09:59"))
    assert IVA.in_window(S, et("2026-11-24 10:00"))
    assert IVA.in_window(S, et("2026-11-24 15:59"))
    assert not IVA.in_window(S, et("2026-11-24 16:00"))
    assert not IVA.in_window(S, et("2026-11-28 12:00"))                 # Saturday
    assert not IVA.in_window(S, et("2026-11-26 12:00"))                 # Thanksgiving
    assert IVA.sweep_day(et("2026-11-24 15:00")) == "2026-11-24"


def test_window_text_is_dst_aware_in_both_zones(S):
    assert IVA.window_text(S, et("2026-11-24 12:00")) == "10:00-16:00 ET = 02:00-08:00 AEDT"
    assert IVA.window_text(S, et("2026-07-06 12:00")) == "10:00-16:00 ET = 00:00-06:00 AEST"
    assert IVA.window_text(S, et("2026-03-10 12:00")) == "10:00-16:00 ET = 01:00-07:00 AEDT"   # US DST, AU not yet off


class Fetch:
    def __init__(self, bad=(), raise_n=0, gate=None):
        self.calls, self.bad, self.raise_n, self.gate = [], set(bad), raise_n, gate

    def __call__(self, t, settings, spot):
        self.calls.append(t)
        if self.gate is not None:
            self.gate.wait(5)
        if self.raise_n > 0:
            self.raise_n -= 1
            raise ConnectionError("throttled")
        return (None, "no expiries") if t in self.bad else (25.0 + len(t), "Yahoo BS (sweep)")


@pytest.fixture
def uni(monkeypatch):
    names = ["AAA", "BBB", "CCC", "DDD", "EEE"]
    monkeypatch.setattr(IVA, "universe", lambda settings, bundle=None: (list(names), {}, {}))
    IVA._STATE.update(thread=None, day=None, running=False, done=0, total=0, error=None, finished_at=None)
    return names


def test_outside_the_window_nothing_is_fetched_and_status_is_pending(S, uni):
    f = Fetch()
    ivs = IVA.maybe_start(S, now=et("2026-11-24 09:30"), fetch=f, sleep=lambda s: None, start_thread=False)
    assert f.calls == [] and ivs["state"] == "pending" and ivs["text"] == "IV sweep: pending"


def test_in_the_window_it_sweeps_once_with_a_pause_and_then_reports_done(S, uni):
    f, slept = Fetch(bad={"EEE"}), []
    now = et("2026-11-24 11:00")
    ivs = IVA.maybe_start(S, now=now, fetch=f, sleep=slept.append, clock=lambda: now, start_thread=False)
    assert f.calls == uni and slept == [1.0] * 5                        # rate limited: 1 s between tickers
    assert ivs["state"] == "done" and ivs["text"] == "IV sweep: done 5/5"
    assert OD.iv_on(S, "2026-11-24", "AAA", "Yahoo") == pytest.approx(28.0)
    again = Fetch()                                                      # second app start the same day: nothing to do
    IVA.maybe_start(S, now=et("2026-11-24 13:00"), fetch=again, sleep=lambda s: None, start_thread=False)
    assert again.calls == []
    nxt = IVA.status(S, now=et("2026-11-25 09:00"))                      # a new ET date starts over
    assert nxt["state"] == "pending" and nxt["done"] == 0


def test_interrupted_sweep_resumes_with_the_missing_tickers_only(S, uni):
    day = "2026-11-24"
    f1 = Fetch()
    r = IVA.run_sweep(S, day, uni, fetch=f1, sleep=lambda s: None, should_stop=lambda: len(f1.calls) >= 2,
                      clock=lambda: et("2026-11-24 11:00"))
    assert r["stopped"] and r["done"] == 2 and f1.calls == ["AAA", "BBB"]         # "PC switched off" after 2
    st = IVA.status(S, now=et("2026-11-24 11:30"))
    assert st["state"] == "partial" and st["text"] == "IV sweep: partial 2/5"
    f2 = Fetch()
    now = et("2026-11-24 14:00")
    ivs = IVA.maybe_start(S, now=now, fetch=f2, sleep=lambda s: None, clock=lambda: now, start_thread=False)
    assert f2.calls == ["CCC", "DDD", "EEE"] and ivs["text"] == "IV sweep: done 5/5"


def test_sweep_stops_when_the_window_closes(S, uni):
    f = Fetch()
    clock = lambda: et("2026-11-24 15:59") if len(f.calls) < 2 else et("2026-11-24 16:00")
    IVA.maybe_start(S, now=et("2026-11-24 15:58"), fetch=f, sleep=lambda s: None, clock=clock, start_thread=False)
    assert f.calls == ["AAA", "BBB"]           # BBB was fetched at 16:00: not saved (v2.4.2 G), stays missing
    assert IVA.progress(S, "2026-11-24", uni)["done"] == 1
    assert IVA.status(S, now=et("2026-11-24 16:05"))["text"] == "IV sweep: partial 1/5"


def test_throttling_backs_off_then_retries(S, uni):
    f, slept = Fetch(raise_n=2), []
    r = IVA.run_sweep(S, "2026-11-24", ["AAA"], fetch=f, sleep=slept.append, clock=lambda: et("2026-11-24 11:00"))
    assert f.calls == ["AAA"] * 3 and slept[:2] == [5.0, 10.0] and r["saved"] == 1


def test_a_ticker_with_no_usable_chain_is_recorded_and_not_retried_the_same_day(S, uni):
    noon = lambda: et("2026-11-24 12:00")
    f = Fetch(bad={"AAA"})
    r = IVA.run_sweep(S, "2026-11-24", ["AAA"], fetch=f, sleep=lambda s: None, clock=noon)
    assert r["failed"] == 1 and f.calls == ["AAA"]
    f2 = Fetch()
    IVA.run_sweep(S, "2026-11-24", ["AAA"], fetch=f2, sleep=lambda s: None, clock=noon)
    assert f2.calls == []


def test_background_thread_reports_running_then_done(S, uni):
    gate = threading.Event()
    f = Fetch(gate=gate)
    now = et("2026-11-24 12:00")
    ivs = IVA.maybe_start(S, now=now, fetch=f, sleep=lambda s: None, clock=lambda: now)
    assert ivs["state"] == "running" and ivs["text"].startswith("IV sweep: running ") and ivs["text"].endswith("/5")
    again = IVA.maybe_start(S, now=now, fetch=f, sleep=lambda s: None, clock=lambda: now)   # a rerun: no 2nd thread
    assert again["state"] == "running"
    gate.set()
    IVA._STATE["thread"].join(10)
    assert IVA.status(S, now=now)["text"] == "IV sweep: done 5/5"
    assert f.calls == uni


def test_auto_off_and_demo_never_fetch(S, uni):
    f = Fetch()
    S["iv_sweep"]["auto"] = False
    assert IVA.maybe_start(S, now=et("2026-11-24 12:00"), fetch=f, start_thread=False)["text"] == "IV sweep: off"
    S["iv_sweep"]["auto"] = True
    assert IVA.maybe_start(S, now=et("2026-11-24 12:00"), fetch=f, demo=True, start_thread=False)["state"] == "off"
    assert f.calls == []


def test_universe_is_the_options_universe_plus_pv_longs(S):
    import pandas as pd
    picks = pd.DataFrame({"ticker": ["ZZZQ", "AAPL"], "side": ["LONG", "BEAR"]})
    t, hv, spots = IVA.universe(S, {"picks": picks, "analysed": {}})
    assert "ZZZQ" in t and "AAPL" in t and "QQQ" in t and len(t) == len(set(t))


def test_settings_ship_the_toggle_on():
    assert load_settings()["iv_sweep"]["auto"] is True


