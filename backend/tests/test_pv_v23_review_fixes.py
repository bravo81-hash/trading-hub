# from: pv tests/test_v23_review_fixes.py (ported for C6: imports point at trading_hub.stocks)
"""v2.3: one test (or more) per finding of the Claude review of v2.2.1 that touches the structure builders."""

import copy
import json

import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_structures as OB
from test_pv_options_structures import FIX, chain, cs_for


@pytest.fixture(scope="module")
def S():
    return load_settings()


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIX.read_text(encoding="utf-8"))


def _widen(ch, factor):
    ch = copy.deepcopy(ch)
    for e in ch["expiries"].values():
        for side in ("calls", "puts"):
            for r in e[side]:
                half = (r["ask"] - r["bid"]) / 2 * factor
                r["bid"], r["ask"] = max(0.01, r["mid"] - half), r["mid"] + half
    return ch


def test_1_unknown_earnings_turns_every_card_into_a_check(raw, S):
    ch = chain(raw, S, "NVDA")
    ch["earnings_unknown"] = True
    out = OB.propose(cs_for("NVDA", state="Pullback to Support"), ch, {"regime": "Normal"}, "MGN", S)
    assert out["top"] and all(s.liquidity in ("CHECK", "FAIL") for s in out["top"])
    assert all(any("Earnings date unknown" in c for c in s.checks) for s in out["top"])


def test_2_diagonal_width_beats_the_natural_debit(raw, S):
    st, _ = OB.diagonal(chain(raw, S, "QQQ"), cs_for("QQQ", state="Fresh Breakout"), S, "MGN")
    assert st.zero_upside_risk and st.width > st.net_nat and any("Zero upside risk at the natural price" in n for n in st.notes)


def test_6_rich_iv_fresh_breakout_skips_the_diagonal_unless_front_month_is_richer(raw, S):
    ch = chain(raw, S, "QQQ")
    ch["term"] = {"near": 20.0, "mid": 22.0, "far": 24.0}             # contango: back month richer
    out = OB.propose(cs_for("QQQ", state="Fresh Breakout"), ch, {"regime": "Rich"}, "MGN", S)
    assert "diagonal" not in [s.key for s in out["top"]] and "bull_call" in [s.key for s in out["top"]]
    assert any(n == OB.NAMES["diagonal"] and "front month" in w for n, w in out["skipped"])
    ch["term"] = {"near": 30.0, "far": 24.0}
    out2 = OB.propose(cs_for("QQQ", state="Fresh Breakout"), ch, {"regime": "Rich"}, "MGN", S)
    assert out2["plan"][0] == OB.NAMES["diagonal"]


def test_8_bull_call_short_strike_first_and_width_capped(raw, S):
    ch = chain(raw, S, "QQQ")
    st, _ = OB.bull_call(ch, cs_for("QQQ", state="Fresh Breakout"), S, "MGN")
    exp = st.legs[0].expiry
    em = OB._em(ch, exp, ch["spot"])
    assert st.width <= 1.25 * em + 1e-9 and st.width < 60                 # v2.2.1 picked 645/752 (107 wide)
    assert 0.20 <= st.legs[1].delta <= 0.35 or abs(st.legs[1].strike - ch["spot"] - em) < 0.2 * em
    assert 0.25 <= st.net_mid / st.width <= 0.42


def test_9_stale_rows_are_left_out_of_strike_selection(raw, S):
    ch = chain(raw, S, "QQQ")
    exp = OB._exp_for(ch, "near")
    rows = ch["expiries"][exp]["puts"]
    bad = max((r for r in rows if r["strike"] < ch["spot"]), key=lambda r: r["strike"])
    bad.update(two_sided=False, stale=True)
    assert bad not in OB._rows(ch, exp, "P")
    for e in ch["expiries"].values():                                   # after hours: everything stale -> used, CHECK
        for side in ("calls", "puts"):
            for r in e[side]:
                r.update(two_sided=False, stale=True)
    st, _ = OB.bull_put(ch, cs_for("QQQ", state="Pullback to Support"), S, "MGN")
    assert st is None or st.liquidity in ("CHECK", "FAIL")


def test_11_a_chain_without_puts_does_not_drop_the_ticker(raw, S):
    ch = chain(raw, S, "QQQ")
    ch["expiries"][OB._exp_for(ch, "near")]["puts"] = []
    out = OB.propose(cs_for("QQQ", state="Pullback to Support"), ch, {"regime": "Normal"}, "MGN", S)
    assert [s.key for s in out["top"]] == ["bull_call"]
    assert {OB.NAMES["bull_put"], OB.NAMES["csp"]} <= {n for n, _ in out["skipped"]}


def test_11_a_crashing_builder_is_caught(raw, S, monkeypatch):
    def boom(*a):
        raise KeyError("strike")
    monkeypatch.setitem(OB.BUILDERS, "bull_put", boom)
    out = OB.propose(cs_for("QQQ", state="Pullback to Support"), chain(raw, S, "QQQ"), {"regime": "Normal"}, "MGN", S)
    assert out["top"] and any("builder error" in w for _, w in out["skipped"])


def test_15_bear_iron_reversal_shows_its_debit_and_uses_the_call_wing(raw, S):
    st, _ = OB.bear_ir(chain(raw, S, "NVDA"), cs_for("NVDA", state="Hedge Candidate"), S, "MGN")
    wc = st.legs[3].strike - st.legs[2].strike
    assert st.width == wc and "natural" in st.notes[-1]
    assert any("Not paid for" in c for c in st.checks)                   # NVDA: +0.95 natural on a 5-wide put spread


def test_answer4_soft_check_and_hard_fail(raw, S):
    """22 Dec 2026: the put spread is judged against its credit (a minimum to enter, lowered here for the fixture's thin credit; 25% round trip), not only its width."""
    S = copy.deepcopy(S)
    S["options"]["put_spread_min_credit_pct"] = 10
    ch, cs = chain(raw, S, "NVDA"), cs_for("NVDA", state="Pullback to Support")
    st, _ = OB.bull_put(ch, cs, S, "MGN")
    assert st.liquidity == "FAIL" and "of the credit (hard limit 25%)" in st.liquidity_note
    st2, _ = OB.bull_put(_widen(ch, 0.8), cs, S, "MGN")
    assert st2.liquidity == "CHECK" and "of the credit (soft limit 10%)" in st2.liquidity_note
    st3, _ = OB.bull_put(_widen(ch, 0.2), cs, S, "MGN")
    assert st3.liquidity == "PASS" and "of the credit" in st3.liquidity_note


def test_answer5_earnings_inside_near_expiry_means_no_premium_selling(raw, S):
    assert OB.plan("Pullback to Support", "Earnings", "Mega-Cap Liquid") == ["bull_call"] or \
        all(k not in OB.CREDIT_KEYS for k in OB.plan("Pullback to Support", "Earnings", "Mega-Cap Liquid"))
    out = OB.propose(cs_for("QQQ", state="Range / Chop"), chain(raw, S, "QQQ"), {"regime": "Earnings", "basis": "x"}, "MGN", S)
    # v2.4.2: credit structures stay out; the diagonal stays in and is judged by its short leg vs the report date
    assert all(s.key not in OB.CREDIT_KEYS for s in out["top"])
    ch = chain(raw, S, "NVDA")
    near = OB._exp_for(ch, "near")
    ch["earnings"] = near
    assert OD.near_earnings(ch) == near


def test_no_tradable_structure_line(raw, S):
    out = OB.propose(cs_for("INSM", state="Pullback to Support"), chain(raw, S, "INSM"), {"regime": "Normal"}, "MGN", S)
    assert out["no_trade"] and out["no_trade"].startswith("No tradable structure today")
    ok = OB.propose(cs_for("QQQ", state="Fresh Breakout"), chain(raw, S, "QQQ"), {"regime": "Normal"}, "MGN", S)
    assert ok["no_trade"] is None
