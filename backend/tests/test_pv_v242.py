# from: pv tests/test_v242.py (ported for C6: imports point at trading_hub.stocks)
"""v2.4.2: Claude's v2.4.1 re-review F/G/H and the diagonal earnings rule (mock clock throughout)."""

import copy
import json
import threading
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import weekly as CAL
from trading_hub.stocks import iv_auto as IVA
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_pipeline as OP
from trading_hub.stocks import options_structures as OB
from test_pv_options_structures import FIX, chain, cs_for

ET = ZoneInfo("America/New_York")
et = lambda s: datetime.fromisoformat(s).replace(tzinfo=ET)


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIX.read_text(encoding="utf-8"))


@pytest.fixture
def S(tmp_path):
    s = copy.deepcopy(load_settings())
    s.setdefault("journal", {})["path"] = str(tmp_path / "j.sqlite")
    s["iv_sweep"].update(auto=True, retry_after_s=0)
    return s


@pytest.fixture
def uni(monkeypatch):
    names = ["AAA", "BBB", "CCC", "DDD"]
    monkeypatch.setattr(IVA, "universe", lambda settings, bundle=None: (list(names), {}, {}))
    IVA._STATE.update(thread=None, day=None, running=False, done=0, total=0, error=None, finished_at=None)
    IVA._BUSY["n"] = 0
    return names


class Fetch:
    def __init__(self, results=None, raise_for=(), on_call=None):
        self.calls, self.results, self.raise_for, self.on_call = [], results or {}, set(raise_for), on_call

    def __call__(self, t, settings, spot):
        self.calls.append(t)
        if self.on_call:
            self.on_call(t)
        if t in self.raise_for:
            raise ConnectionError("429 throttled")
        return self.results.get(t, (30.0, "Yahoo BS (sweep)"))


NOON = lambda: et("2026-11-24 12:00")


# ---------------------------------------------------------------- F: only "no usable chain" is a failure

def test_F_only_no_usable_chain_is_recorded_as_failed(S, uni):
    f = Fetch(results={"AAA": (None, "no usable chain: no expiries"), "BBB": (None, "one-sided ATM quotes"),
                       "CCC": (None, "no spot")}, raise_for={"DDD"})
    r = IVA.run_sweep(S, "2026-11-24", uni, fetch=f, sleep=lambda s: None, clock=NOON)
    assert r["failed"] == 1 and r["retry_later"] == 3 and r["saved"] == 0
    p = IVA.progress(S, "2026-11-24", uni)
    assert p["missing"] == ["BBB", "CCC", "DDD"] and p["done"] == 1


def test_F_a_later_run_retries_throttled_and_one_sided_tickers(S, uni):
    IVA.run_sweep(S, "2026-11-24", uni, fetch=Fetch(results={"BBB": (None, "one-sided ATM quotes")}, raise_for={"CCC"}),
                  sleep=lambda s: None, clock=NOON)
    f2 = Fetch()
    IVA.maybe_start(S, now=NOON(), fetch=f2, sleep=lambda s: None, clock=NOON, start_thread=False)
    assert f2.calls == ["BBB", "CCC"]
    assert IVA.status(S, now=NOON())["text"] == "IV sweep: done 4/4"


def test_F_a_rerun_waits_for_the_cool_down_before_retrying(S, uni):
    S["iv_sweep"]["retry_after_s"] = 600
    f = Fetch(raise_for={"AAA"})
    IVA.maybe_start(S, now=NOON(), fetch=f, sleep=lambda s: None, clock=NOON, start_thread=False)
    f2 = Fetch()
    st = IVA.maybe_start(S, now=NOON(), fetch=f2, sleep=lambda s: None, clock=NOON, start_thread=False)
    assert f2.calls == [] and st["state"] == "partial"          # Streamlit reruns don't hammer Yahoo
    IVA._STATE["finished_at"] -= 601
    IVA.maybe_start(S, now=NOON(), fetch=f2, sleep=lambda s: None, clock=NOON, start_thread=False)
    assert f2.calls == ["AAA"]


def test_F_yahoo_reasons_separate_no_chain_from_one_sided():
    class Df(pd.DataFrame):
        pass

    class Tk:
        def __init__(self, rows, exps=("2099-01-16",)):
            self.fast_info = {"last_price": 100.0}
            self.options = list(exps)
            self._rows = rows

        def option_chain(self, exp):
            df = pd.DataFrame(self._rows, columns=["strike", "bid", "ask", "lastPrice"])
            return type("OC", (), {"calls": df, "puts": df})()

    class YF:
        def __init__(self, tk):
            self.tk = tk

        def Ticker(self, t):
            return self.tk

    S = load_settings()
    assert OD.yahoo_atm_iv("X", S, yf_module=YF(Tk([], exps=())))[1].startswith("no usable chain")
    assert OD.yahoo_atm_iv("X", S, yf_module=YF(Tk([[300.0, 1.0, 1.1, 1.0]])))[1].startswith("no usable chain")
    iv, why = OD.yahoo_atm_iv("X", S, yf_module=YF(Tk([[100.0, 0.0, 3.0, 2.0]])))     # zero bid at the money
    assert iv is None and why == "one-sided ATM quotes" and not IVA.no_usable_chain(why)


# ---------------------------------------------------------------- G: early closes

@pytest.mark.parametrize("year,days", [
    (2026, {"2026-11-27", "2026-12-24"}),                 # July 3 2026 is the observed July 4 holiday (Friday)
    (2025, {"2025-07-03", "2025-11-28", "2025-12-24"}),
    (2024, {"2024-07-03", "2024-11-29", "2024-12-24"}),
    (2023, {"2023-07-03", "2023-11-24"}),                 # Dec 24 2023 is a Sunday
    (2027, {"2027-11-26"}),                               # Jul 3 Sat, Dec 24 Fri (observed Christmas)
    (2030, {"2030-07-03", "2030-11-29", "2030-12-24"}),
])
def test_G_early_closes_for_any_year(year, days):
    assert {d.strftime("%Y-%m-%d") for d in CAL.early_closes(year)} == days


def test_G_close_time():
    assert CAL.close_time("2026-11-27") == time(13, 0)
    assert CAL.close_time("2026-11-25") == time(16, 0)


def test_G_window_ends_at_13_on_early_close_days(S):
    assert IVA.in_window(S, et("2026-11-27 12:59"))
    assert not IVA.in_window(S, et("2026-11-27 13:00"))
    assert IVA.in_window(S, et("2026-11-25 15:30"))
    assert IVA.window_text(S, et("2026-11-27 11:00")) == "10:00-13:00 ET = 02:00-05:00 AEDT"


def test_G_no_iv_saved_from_quotes_after_the_close(S, uni):
    f = Fetch()
    clock = lambda: et("2026-11-27 12:59") if len(f.calls) < 2 else et("2026-11-27 13:00")
    r = IVA.run_sweep(S, "2026-11-27", uni, fetch=f, sleep=lambda s: None, clock=clock)
    assert f.calls == ["AAA", "BBB"] and r["saved"] == 1 and r["stopped"]
    assert OD.iv_on(S, "2026-11-27", "BBB", "Yahoo") is None
    assert IVA.progress(S, "2026-11-27", uni)["missing"] == ["BBB", "CCC", "DDD"]       # not marked failed either


def test_G_after_close_status_is_partial_not_failed(S, uni):
    st = IVA.status(S, now=et("2026-11-27 13:30"))
    assert st["state"] == "partial" and st["text"] == "IV sweep: partial 0/4"


# ---------------------------------------------------------------- H: pause during an options run; pause_s 2

def test_H_default_pause_is_two_seconds():
    assert load_settings()["iv_sweep"]["pause_s"] == 2.0


def test_H_sweep_waits_while_an_options_run_is_in_progress(S, uni):
    slept, f = [], Fetch()
    S["iv_sweep"].update(pause_s=2.0, busy_poll_s=5.0)
    ctx = IVA.options_run()
    ctx.__enter__()

    def sleep(s):
        slept.append(s)
        if len(slept) == 3:            # the options run finishes after three 5 s polls
            ctx.__exit__(None, None, None)

    r = IVA.run_sweep(S, "2026-11-24", ["AAA", "BBB"], fetch=f, sleep=sleep, clock=NOON)
    assert slept[:3] == [5.0, 5.0, 5.0] and r["busy_waits"] == 3
    assert slept[3:] == [2.0, 2.0] and r["saved"] == 2 and not IVA.options_busy()


def test_H_options_pipeline_run_holds_the_flag(monkeypatch):
    seen = []
    monkeypatch.setattr(OP, "_run", lambda *a, **k: seen.append(IVA.options_busy()) or {"ok": True})
    assert OP.run({}, {}) == {"ok": True} and seen == [True] and not IVA.options_busy()


def test_H_manual_iv_sweep_holds_the_flag(S):
    seen = []
    OD.iv_sweep(["AAA"], S, "2026-11-24", fetch=lambda t, s, spot: (seen.append(IVA.options_busy()) or (30.0, "Yahoo BS")))
    assert seen == [True] and not IVA.options_busy()


def test_H_stop_while_waiting_does_not_hang(S, uni):
    with IVA.options_run():
        r = IVA.run_sweep(S, "2026-11-24", uni, fetch=Fetch(), sleep=lambda s: None, clock=NOON,
                          should_stop=lambda: True)
    assert r["stopped"] and r["saved"] == 0


# ---------------------------------------------------------------- diagonal: CHECK only if its SHORT leg spans earnings

def test_diagonal_short_leg_through_earnings_is_a_check(raw, S):
    ch = chain(raw, S, "QQQ")
    cs = cs_for("QQQ", state="Fresh Breakout")
    st0, _ = OB.diagonal(ch, cs, S, "MGN")
    ch["earnings"] = min(l.expiry for l in st0.legs if l.qty < 0)
    st, _ = OB.diagonal(ch, cs, S, "MGN")
    assert st.earnings_short and st.liquidity != "PASS" and any("through earnings" in c for c in st.checks)


def test_diagonal_short_leg_expiring_before_earnings_is_fine(raw, S):
    ch = chain(raw, S, "QQQ")
    cs = cs_for("QQQ", state="Fresh Breakout")
    st0, _ = OB.diagonal(ch, cs, S, "MGN")
    short = min(l.expiry for l in st0.legs if l.qty < 0)
    ch["earnings"] = (pd.Timestamp(short) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    st, _ = OB.diagonal(ch, cs, S, "MGN")
    assert not st.earnings_short and not st.earnings_span and st.liquidity == st0.liquidity


def test_earnings_regime_keeps_the_diagonal_but_not_credit_structures():
    for state in ("Fresh Breakout", "Range / Chop", "Jumped / Extended Today", "Pullback to Support"):
        order = OB.plan(state, "Earnings", "Mega-Cap Liquid")
        assert not set(order) & OB.CREDIT_KEYS
    assert "diagonal" in OB.plan("Fresh Breakout", "Earnings", "Mega-Cap Liquid")


def test_earnings_regime_diagonal_is_check_or_dropped_when_its_short_leg_spans_the_report(raw, S):
    ch = chain(raw, S, "QQQ")
    near = OB._exp_for(ch, "near")
    ch["earnings"] = near                                     # inside the near expiry: the "Earnings" regime
    cs = cs_for("QQQ", state="Fresh Breakout")
    out = OB.propose(cs, ch, {"regime": "Earnings", "basis": "x"}, "MGN", S)
    for s in out["top"]:
        if s.key == "diagonal":
            assert min(l.expiry for l in s.legs if l.qty < 0) >= near and s.liquidity != "PASS"
        assert s.key not in OB.CREDIT_KEYS
    S["options"]["earnings_short_leg"] = "drop"
    out = OB.propose(cs, ch, {"regime": "Earnings", "basis": "x"}, "MGN", S)
    assert all(s.key != "diagonal" for s in out["top"])


def test_bull_call_and_zebra_stay_note_only():
    for k in ("bull_call", "zebra"):
        assert not OB.sells_premium(OB.Structure(k, k, "X", [], 100.0, net_mid=-0.1, greeks={"vega": -2}))
