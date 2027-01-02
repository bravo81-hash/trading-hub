# from: pv tests/test_v24_rereview.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_B_summary_pass_only_no_one_sided_and_10_day_dedupe, test_E_hedge_and_finalist_rows_do_not_overwrite, test_E_v23_rows_are_migrated, test_C_v23_iv_history_is_migrated, test_journal_pl_is_labelled_a_hold_to_expiry_baseline
"""v2.4: one test (or more) per item A-E of the Claude re-review of v2.3, plus the hold-to-expiry label."""

import copy
import json

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_structures as OB
from test_pv_options_structures import FIX, chain, cs_for


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIX.read_text(encoding="utf-8"))


@pytest.fixture
def S(tmp_path):
    s = copy.deepcopy(load_settings())
    s.setdefault("journal", {})["path"] = str(tmp_path / "j.sqlite")
    return s


# ---------------------------------------------------------------- A: short legs through earnings

def test_A_far_expiry_short_leg_through_earnings_is_a_check(raw, S):
    ch = chain(raw, S, "QQQ")
    ch["earnings"] = "2027-01-10"                      # the reviewer's case: after the near expiry, before Jan 29
    assert OD.near_earnings(ch) is None                # so no "Earnings" regime ...
    no_near = {**ch, "expiries": {e: v for e, v in ch["expiries"].items() if v["bucket"] != "near"}}
    st, _ = OB.bear_ir(no_near, cs_for("QQQ", state="Hedge Candidate"), S, "MGN")     # shorts in the Jan 29 expiry
    assert OB.sells_premium(st) and st.earnings_short
    assert st.liquidity in ("CHECK", "FAIL") and any("through earnings" in c for c in st.checks)
    out = OB.propose(cs_for("QQQ", state="Pullback to Support"), ch, {"regime": "Normal"}, "MGN", S)
    for s in out["top"]:
        shorts_after = [l for l in s.legs if l.qty < 0 and l.expiry >= "2027-01-10"]
        if shorts_after and OB.sells_premium(s):              # v2.4.1: debit cards only get a "spans earnings" note
            assert s.liquidity != "PASS"
        elif shorts_after:
            assert s.earnings_span and not s.earnings_short


def test_A_long_legs_only_crossing_is_not_flagged(raw, S):
    ch = chain(raw, S, "QQQ")
    st0, _ = OB.diagonal(ch, cs_for("QQQ", state="Fresh Breakout"), S, "MGN")
    short_exp = min(l.expiry for l in st0.legs if l.qty < 0)
    ch["earnings"] = max(l.expiry for l in st0.legs)          # only the long (far) leg spans it
    st, _ = OB.diagonal(ch, cs_for("QQQ", state="Fresh Breakout"), S, "MGN")
    assert st.earnings_short is False and short_exp < ch["earnings"]


def test_A_drop_mode_removes_the_card(raw, S):
    S["options"].update(earnings_short_leg="drop", csp_min_credit_pct=1)
    ch = chain(raw, S, "QQQ")
    ch["earnings"] = "2026-12-01"                              # inside every expiry
    out = OB.propose(cs_for("QQQ", state="Pullback to Support"), ch, {"regime": "Normal"}, "MGN", S)
    assert all(not s.earnings_short for s in out["top"])
    assert any("through earnings" in w for _, w in out["skipped"])


# ---------------------------------------------------------------- B + E: paper record

def _row(date, ticker="XYZ", key="bull_put", state="Pullback to Support", liq="PASS", stale=False, pnl=None):
    legs = [{"qty": -1, "right": "P", "strike": 95.0, "expiry": "2026-01-30", "dte": 25, "stale": stale},
            {"qty": 1, "right": "P", "strike": 90.0, "expiry": "2026-01-30", "dte": 25, "stale": False}]
    st = {"key": key, "name": key, "liquidity": liq, "spot": 100.0, "net_mid": -1.1, "net_nat": -1.0,
          "max_loss": 4.0, "max_profit": 1.0, "legs": legs}
    return {"cs": {"date": date, "ticker": ticker, "state": state}, "top": [st], "chain": {"source": "test"}}








# ---------------------------------------------------------------- C: IV history by family

def test_C_sweep_and_tws_rows_live_side_by_side_and_rank_on_yahoo(S):
    for i in range(25):
        OD.save_iv(S, f"2026-10-{i + 1:02d}", "NVDA", 40.0 + i, 40, 45, "Yahoo BS (sweep)")
    OD.save_iv(S, "2026-10-26", "NVDA", 70.0, 40, 45, "Yahoo BS (sweep)")
    OD.save_iv(S, "2026-10-26", "NVDA", 55.0, 40, 45, "TWS (OPRA, read-only snapshot)")    # same day, other family
    assert OD.iv_on(S, "2026-10-26", "NVDA", "Yahoo") == 70.0 and OD.iv_on(S, "2026-10-26", "NVDA", "TWS") == 55.0
    rv, hist, note = OD.rank_inputs(S, "NVDA", "2026-10-26", 55.0, "TWS (OPRA, read-only snapshot)")
    assert rv == 70.0 and len(hist) == 25 and "Yahoo sweep" in note          # today's Yahoo value ranked
    r = OD.iv_regime(55.0, 40.0, hist, S, rank_iv=rv, rank_note=note)
    assert r["pctile"] == 100 and r["iv"] == 55.0 and "Yahoo" in r["basis"]
    rv2, _, note2 = OD.rank_inputs(S, "NVDA", "2026-10-27", 56.0, "TWS (OPRA, read-only snapshot)")
    assert rv2 == 56.0 and "TWS IV ranked against Yahoo" in note2
    again = OD.iv_sweep(["NVDA"], S, "2026-10-26", fetch=lambda t, s, spot: (1.0, "Yahoo BS (sweep)"))
    assert again["skipped"] == 1                                                # Yahoo row for the day exists




# ---------------------------------------------------------------- D: diagonal gate everywhere; hedge = bear_ir

def test_D_rich_iv_diagonal_gate_applies_to_every_state(raw, S):
    ch = chain(raw, S, "QQQ")
    ch["term"] = {"near": 20.0, "far": 24.0}
    for state in ("Jumped / Extended Today", "Range / Chop", "Fresh Breakout"):
        out = OB.propose(cs_for("QQQ", state=state), ch, {"regime": "Rich"}, "MGN", S)
        assert "diagonal" not in [s.key for s in out["top"]], state
        if "diagonal" in OB.plan(state, "Rich", "Index / Liquid ETF"):
            assert any(n == OB.NAMES["diagonal"] and "front month" in w for n, w in out["skipped"]), state


def test_D_hedge_panel_offers_only_the_bear_iron_reversal(raw, S):
    assert OB.plan("Hedge Candidate", "Normal", "Index / Liquid ETF") == ["bear_ir"]
    out = OB.propose(cs_for("QQQ", state="Range / Chop"), chain(raw, S, "QQQ"), {"regime": "Normal"}, "MGN", S,
                     state_override="Hedge Candidate")
    assert [s.key for s in out["top"]] in (["bear_ir"], [])


