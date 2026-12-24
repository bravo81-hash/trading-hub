# from: pv tests/test_v243.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_app_chip_fragment_renders_in_demo
"""v2.4.3: the session clock knows early closes everywhere; the IV-sweep chip re-checks by itself (mock clock)."""

import copy
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import weekly as CAL
from trading_hub.stocks import iv_auto as IVA
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks import timeutil as TU
from test_pv_options_structures import FIX, chain, cs_for

ET = ZoneInfo("America/New_York")
et = lambda s: datetime.fromisoformat(s).replace(tzinfo=ET)


@pytest.fixture
def S(tmp_path):
    s = copy.deepcopy(load_settings())
    s.setdefault("journal", {})["path"] = str(tmp_path / "j.sqlite")
    s["iv_sweep"].update(auto=True, retry_after_s=0)
    return s


# ---------------------------------------------------------------- 1. session clock with early closes

def test_session_open_on_early_close_day_1259_vs_1301():
    assert TU.is_session_open(et("2026-11-27 12:59"))
    assert not TU.is_session_open(et("2026-11-27 13:01"))
    assert TU.is_session_open(et("2026-11-25 15:59")) and not TU.is_session_open(et("2026-11-25 16:00"))
    assert not TU.is_session_open(et("2026-11-26 12:00"))                   # Thanksgiving: closed


def test_session_fraction_maps_the_short_day_onto_the_profile():
    assert TU.session_fraction(et("2026-11-23 15:00")) == pytest.approx(0.70)
    assert 0.95 < TU.session_fraction(et("2026-11-27 12:59")) < 1.0
    assert TU.session_fraction(et("2026-11-27 13:01")) == 1.0
    assert TU.session_fraction(et("2026-11-27 11:15")) == pytest.approx(TU.session_fraction(et("2026-11-23 12:45")), abs=0.01)


def test_scan_window_note_knows_the_early_close():
    assert "Early-close day" in TU.scan_window_note(et("2026-11-27 11:00"))
    assert TU.scan_window_note(et("2026-11-27 13:01")).startswith("After the close")
    assert "holiday" in TU.scan_window_note(et("2026-11-26 11:00"))


def test_weekly_bar_finishes_at_the_early_close():
    fri = pd.Timestamp("2026-11-27")
    assert not CAL.week_is_finished(fri, et("2026-11-27 12:59"))
    assert CAL.week_is_finished(fri, et("2026-11-27 13:01"))


def _chain_at(raw, S, now):
    ch = chain(raw, S, "QQQ")
    ch["notes"] = []
    ch.pop("fetched", None)
    return OD._finish(ch, S, now=now)


def test_finalist_chain_is_after_hours_after_1300_on_early_close_day(raw, S):
    assert _chain_at(raw, S, et("2026-11-27 12:59"))["after_hours"] is False
    ch = _chain_at(raw, S, et("2026-11-27 13:01"))
    assert ch["after_hours"] is True and any("US market closed" in n for n in ch["notes"])


def test_liquidity_gate_never_passes_on_after_hours_chain(raw, S):
    ch = _chain_at(raw, S, et("2026-11-27 13:01"))
    st, _ = OB.bull_put(ch, cs_for("QQQ", state="Pullback to Support"), S, "MGN")
    assert st is None or st.liquidity != "PASS"


def test_iv_sweep_uses_the_same_session_clock():
    assert IVA.quotes_live("2026-11-27", et("2026-11-27 12:59"))
    assert not IVA.quotes_live("2026-11-27", et("2026-11-27 13:01"))


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIX.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 2. chip fragment re-checks by itself

def test_poll_interval(S):
    assert IVA.poll_interval(S, now=et("2026-11-24 09:00")) == 60          # pre-window: wait for 10:00
    assert IVA.poll_interval(S, now=et("2026-11-24 12:00")) == 60
    assert IVA.poll_interval(S, now=et("2026-11-24 12:00"), running=True) == 15
    assert IVA.poll_interval(S, now=et("2026-11-24 16:00")) is None        # after the window: no polling
    assert IVA.poll_interval(S, now=et("2026-11-27 13:00")) is None        # early close
    assert IVA.poll_interval(S, now=et("2026-11-28 12:00")) is None        # Saturday
    assert IVA.poll_interval(S, demo=True, now=et("2026-11-24 12:00")) is None
    S["iv_sweep"]["auto"] = False
    assert IVA.poll_interval(S, now=et("2026-11-24 12:00")) is None


@pytest.fixture
def uni(monkeypatch):
    names = ["AAA", "BBB"]
    monkeypatch.setattr(IVA, "universe", lambda settings, bundle=None: (list(names), {}, {}))
    IVA._STATE.update(thread=None, day=None, running=False, done=0, total=0, error=None, finished_at=None)
    return names


def test_tick_starts_nothing_outside_the_window(S, uni):
    calls = []
    st = IVA.tick(S, now=et("2026-11-24 09:59"), fetch=lambda t, s, p: calls.append(t) or (30.0, "Y"),
                  sleep=lambda s: None, start_thread=False)
    assert calls == [] and st["state"] == "pending"


def test_tick_retries_after_the_cool_down_without_a_page_touch(S, uni):
    S["iv_sweep"]["retry_after_s"] = 600
    noon = lambda: et("2026-11-24 12:00")
    first = []

    def throttled(t, s, p):
        first.append(t)
        raise ConnectionError("429")
    IVA.tick(S, now=noon(), fetch=throttled, sleep=lambda s: None, clock=noon, start_thread=False)
    assert first == ["AAA", "AAA", "AAA", "BBB", "BBB", "BBB"]
    again = []
    ok = lambda t, s, p: again.append(t) or (30.0, "Yahoo BS (sweep)")
    assert IVA.tick(S, now=noon(), fetch=ok, sleep=lambda s: None, clock=noon, start_thread=False)["state"] in ("pending", "partial")
    assert again == []                                                     # within the cool-down
    IVA._STATE["finished_at"] -= 601                                      # a fragment tick 10 min later
    st = IVA.tick(S, now=noon(), fetch=ok, sleep=lambda s: None, clock=noon, start_thread=False)
    assert again == ["AAA", "BBB"] and st["text"] == "IV sweep: done 2/2"


def test_tick_in_demo_or_auto_off_is_status_only(S, uni):
    assert IVA.tick(S, demo=True, now=et("2026-11-24 12:00"))["state"] == "off"


