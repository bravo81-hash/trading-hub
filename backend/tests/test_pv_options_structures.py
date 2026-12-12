# from: pv tests/test_options_structures.py (ported for C6: imports point at trading_hub.stocks)
"""Structure builders on real saved Yahoo chains (QQQ / NVDA / INSM, 23 Nov 2026 close) and synthetic chains."""

import copy
import json
from pathlib import Path

import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks.options_screen import ChartState

FIX = Path(__file__).parent / "fixtures" / "pv" / "chains_2026-11-23.json"
TIER = {"QQQ": "Index / Liquid ETF", "NVDA": "Mega-Cap Liquid", "INSM": "High-Vol / Mid-Small / Scanner"}
SUP = {"QQQ": 640.0, "NVDA": 157.0, "INSM": 142.0}


@pytest.fixture(scope="module")
def S():
    return load_settings()


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIX.read_text())


def cs_for(t, state="Jumped / Extended Today", tier=None, support=None, close=100.0):
    return ChartState(t, state, ["test"], tier or TIER.get(t, "Mega-Cap Liquid"), close, "2026-11-23", 1.0, None, None, None,
                      None, None, 30.0, 30.0, support if support is not None else SUP.get(t), None, 1000.0)


def chain(raw, S, t):
    return OD.from_raw_json(raw, t, S)


def test_fixture_chain_has_three_expiry_buckets(raw, S):
    ch = chain(raw, S, "QQQ")
    assert sorted(v["bucket"] for v in ch["expiries"].values()) == ["far", "mid", "near"]
    assert ch["after_hours"] and ch["atm_iv"] == pytest.approx(31.4, abs=1.0)
    for v in ch["expiries"].values():
        assert 24 <= v["dte"] <= 150 and v["calls"] and v["puts"]


def test_qqq_bull_call_debit_pass_and_math(raw, S):
    ch = chain(raw, S, "QQQ")
    st, why = OB.bull_call(ch, cs_for("QQQ"), S, "MGN")
    assert st and st.liquidity == "PASS" and st.kind == "debit"
    L, Sh = st.legs
    assert L.qty == 1 and Sh.qty == -1 and Sh.strike > L.strike
    assert 0.25 <= st.net_mid / st.width <= 0.42
    assert st.max_loss == pytest.approx(st.net_mid)
    assert st.max_profit == pytest.approx(st.width - st.net_mid)
    assert st.breakevens == [pytest.approx(L.strike + st.net_mid, abs=0.01)]
    assert st.rr >= 1.3 and st.friction_pct_width < 15
    assert st.tv == "https://www.tradingview.com/chart/?symbol=QQQ"
    assert any("HALF size" in n for n in st.notes)              # jumped today -> scale in


def test_qqq_asymmetric_iron_reversal_is_asymmetric(raw, S):
    st, why = OB.asym_ir(chain(raw, S, "QQQ"), cs_for("QQQ"), S, "MGN")
    assert st and st.liquidity == "PASS" and len(st.legs) == 4
    lc, sc, sp, lp = st.legs
    assert (sc.strike - lc.strike) >= 2 * (sp.strike - lp.strike)
    assert st.rr > 1.5 and st.max_profit > st.max_loss
    assert st.friction_pct_width <= 15


def test_four_leg_friction_rejection_and_thin_chain_skip(raw, S):
    st, why = OB.asym_ir(chain(raw, S, "NVDA"), cs_for("NVDA"), S, "MGN")
    assert st is None and "bid-ask" in why and "15%" in why
    st, why = OB.asym_ir(chain(raw, S, "INSM"), cs_for("INSM"), S, "MGN")
    assert st is None and why.startswith("a 4-leg structure on a thinner chain")


def test_insm_liquidity_gate_fails_wide_markets(raw, S):
    ch = chain(raw, S, "INSM")
    bp, _ = OB.bull_put(ch, cs_for("INSM"), S, "MGN")
    assert bp.liquidity == "FAIL" and bp.friction_pct_width > 15 and "Too wide" in bp.liquidity_note
    bc, _ = OB.bull_call(ch, cs_for("INSM"), S, "MGN")
    assert bc.liquidity == "FAIL"


def test_diagonal_zero_upside_risk_rule(raw, S):
    st, _ = OB.diagonal(chain(raw, S, "NVDA"), cs_for("NVDA"), S, "MGN")
    L, Sh = st.legs
    assert st.zero_upside_risk and (Sh.strike - L.strike) > st.net_mid and st.estimated
    assert L.dte > Sh.dte and L.delta >= 0.62
    # make the long call so expensive that no short keeps width > debit -> rejected
    ch = OD.synthetic_chain("XYZ", 100.0, 30, S)
    far = OB._exp_for(ch, "far")
    for r in ch["expiries"][far]["calls"]:
        r["mid"] = r["mid"] + 60
    st, why = OB.diagonal(ch, cs_for("XYZ", support=95), S, "MGN")
    assert st is None and "upside risk" in why


def test_smsf_rules_for_diagonals(raw, S):
    q, _ = OB.diagonal(chain(raw, S, "QQQ"), cs_for("QQQ"), S, "MGN")
    assert OB.smsf_tag(copy.deepcopy(q), "Index / Liquid ETF", S).smsf == "Allowed"     # v2.4.5: ETFs allowed
    n, _ = OB.diagonal(chain(raw, S, "NVDA"), cs_for("NVDA"), S, "MGN")
    assert OB.smsf_tag(n, "Mega-Cap Liquid", S).smsf == "Allowed"
    far = copy.deepcopy(n)
    far.legs[0].dte = 400
    assert OB.smsf_tag(copy.deepcopy(far), "Mega-Cap Liquid", S).smsf == "Allowed"         # far-dated allowed
    spx = copy.deepcopy(q); spx.ticker = "SPX"
    assert OB.smsf_tag(spx, "Index / Liquid ETF", S).smsf == "Blocked"                     # cash index stays blocked
    S2 = copy.deepcopy(S); S2["options"]["smsf_far_dated_diagonals"] = "block"
    assert OB.smsf_tag(far, "Mega-Cap Liquid", S2).smsf == "Blocked"
    bc, _ = OB.bull_call(chain(raw, S, "QQQ"), cs_for("QQQ"), S, "MGN")
    assert OB.smsf_tag(bc, "Index / Liquid ETF", S).smsf == "Allowed"


def test_smsf_mode_skips_blocked_structures(raw, S):
    ch = chain(raw, S, "QQQ")
    c = cs_for("QQQ", state="Range / Chop")              # plan: diagonal, bull_put
    iv = {"regime": "Normal"}
    m = OB.propose(c, ch, iv, "MGN", S)
    assert "diagonal" in [s.key for s in m["top"]]
    s = OB.propose(c, ch, iv, "SMSF", S)
    assert "diagonal" in [x.key for x in s["top"]]                      # v2.4.5: allowed on ETFs by default
    S2 = copy.deepcopy(S); S2["options"]["smsf_far_dated_diagonals"] = "block"; S2["options"]["smsf_max_diagonal_dte"] = 30
    s = OB.propose(c, ch, iv, "SMSF", S2)
    assert all(x.key != "diagonal" for x in s["top"])
    assert any("SMSF" in why for _, why in s["skipped"])


def test_jade_lizard_upside_check(raw, S):
    st, _ = OB.jade(chain(raw, S, "QQQ"), cs_for("QQQ"), S, "MGN")
    sp, lp, sc, lc = st.legs
    assert st.zero_upside_risk is True and -st.net_mid >= lc.strike - sc.strike
    assert any(n.startswith("Zero upside risk") for n in st.notes)
    st2, _ = OB.jade(chain(raw, S, "NVDA"), cs_for("NVDA"), S, "MGN")
    assert st2.zero_upside_risk is False and any("UPSIDE RISK" in n for n in st2.notes)


def test_zebra_unlimited_upside_and_extrinsic(raw, S):
    st, _ = OB.zebra(chain(raw, S, "NVDA"), cs_for("NVDA"), S, "MGN")
    assert [l.qty for l in st.legs] == [2, -1]
    assert st.max_profit is None and st.rr is None and st.max_loss == pytest.approx(st.net_mid)
    assert any("extrinsic" in n for n in st.notes)
    st, why = OB.zebra(chain(raw, S, "INSM"), cs_for("INSM"), S, "MGN")
    assert st is None and "liquid" in why


def test_bull_put_credit_math(raw, S):
    st, _ = OB.bull_put(chain(raw, S, "QQQ"), cs_for("QQQ"), S, "MGN")
    sp, lp = st.legs
    credit = -st.net_mid
    assert st.kind == "credit" and sp.qty == -1 and lp.strike < sp.strike <= SUP["QQQ"]
    assert st.max_profit == pytest.approx(credit) and st.max_loss == pytest.approx(st.width - credit)
    assert st.breakevens == [pytest.approx(sp.strike - credit, abs=0.01)]


def test_bear_iron_reversal_hedge_shape(raw, S):
    ch = chain(raw, S, "QQQ")
    st, _ = OB.bear_ir(ch, cs_for("QQQ", state="Hedge Candidate"), S, "MGN")
    lp, sp, sc, lc = st.legs
    spot = ch["spot"]
    assert sp.strike < lp.strike < spot < sc.strike < lc.strike
    assert st.liquidity == "PASS" and abs(st.net_mid) < 1.0           # roughly zero cost
    a, b, v = st.flat_zone
    assert a <= spot <= b and v == pytest.approx(-st.net_mid)
    assert st.max_profit == pytest.approx(lp.strike - sp.strike - st.net_mid)


def test_payoff_curve_matches_expiry_math(raw, S):
    st, _ = OB.bull_call(chain(raw, S, "QQQ"), cs_for("QQQ"), S, "MGN")
    xs, ys = OB.payoff_curve(st.to_dict(), S)
    assert ys[0] == pytest.approx(-st.max_loss * 100, abs=0.5)
    assert ys[-1] == pytest.approx(st.max_profit * 100, abs=0.5)
    assert len(xs) == len(ys) == 121


def test_plan_matrix_and_no_setup_explanation(raw, S):
    assert OB.plan("Hedge Candidate", "Normal", "Index / Liquid ETF")[0] == "bear_ir"
    assert OB.plan("Fresh Breakout", "Rich", "Mega-Cap Liquid")[0] == "diagonal"
    assert OB.plan("Fresh Breakout", "Cheap", "Mega-Cap Liquid")[0] == "bull_call"
    assert OB.plan("Range / Chop", "Normal", "Range-Bound Cyclical")[0] == "bull_put"
    assert OB.plan("Downtrend / Avoid", "Cheap", "Mega-Cap Liquid") == []
    out = OB.propose(cs_for("NVDA", state="Downtrend / Avoid"), chain(raw, S, "NVDA"), {"regime": "Cheap"}, "MGN", S)
    assert out["top"] == [] and out["skipped"][0][0] == "All bullish structures"


def test_propose_ranks_by_liquidity_and_adds_fda_and_earnings(raw, S):
    ch = chain(raw, S, "INSM")
    ch["earnings"] = "2027-01-05"
    out = OB.propose(cs_for("INSM", state="Fresh Breakout"), ch, {"regime": "Cheap"}, "MGN", S)
    assert 1 <= len(out["top"]) <= 2
    ranks = [{"PASS": 0, "CHECK": 1, "FAIL": 2}[s.liquidity] for s in out["top"]]
    assert ranks == sorted(ranks)
    assert all(any("FDA" in n for n in s.notes) for s in out["top"])
    later = [s for s in out["top"] if s.expiry.split(" / ")[-1] >= "2027-01-05"]
    assert later and all(s.earnings and "2027-01-05" in s.earnings for s in later)
    q = OB.propose(cs_for("QQQ", state="Hedge Candidate"), chain(raw, S, "QQQ"), {"regime": "Normal"}, "MGN", S)
    assert not any("FDA" in n for s in q["top"] for n in s.notes)


def test_bull_put_rejects_a_pinned_credit(S):
    ch = OD.synthetic_chain("PIN", 46.0, 30, S)           # takeover-pinned stock: puts bid at almost nothing
    for e in ch["expiries"].values():
        for r in e["puts"]:
            r.update(mid=round(0.002 * r["strike"], 4), bid=round(0.0018 * r["strike"], 4), ask=round(0.0022 * r["strike"], 4))
    st, why = OB.bull_put(ch, cs_for("PIN", tier="High-Vol / Mid-Small / Scanner", support=45.0), S, "MGN")
    assert st is None and "under 20%" in why
    c = cs_for("PIN", state="Fresh Breakout", tier="High-Vol / Mid-Small / Scanner", support=45.0)
    c.hv20 = 4.0
    out = OB.propose(c, OD.synthetic_chain("PIN", 46.0, 40, S), {"regime": "Normal"}, "MGN", S)
    assert out["top"] and any("takeover" in n for n in out["top"][0].notes)


def test_jade_lizard_70_30_shape_and_top_of_range_note(raw, S):
    """5 Dec 2026 (tastylive 70-30 rule, heuristic): of the call wings the natural credit covers, the one whose call
    spread pays closest to a third of its width; a note when the chart is at the top of its range."""
    ch = chain(raw, S, "QQQ")
    st, _ = OB.jade(ch, cs_for("QQQ", state="Pullback to Support"), S, "MGN")
    sp, lp, sc, lc = st.legs
    mode = OB._zr_mode(S)
    assert st.zero_upside_risk is True
    assert any(n.startswith("70-30 shape") for n in st.notes)
    assert not any("top of its range" in n for n in st.notes)
    share = float(next(n for n in st.notes if n.startswith("70-30 shape")).split("pays ")[1].split("%")[0]) / 100
    # no other covered wing is closer to a third
    exp = next(e for e, v in ch["expiries"].items() if v["dte"] == sc.dte)
    calls = OB._rows(ch, exp, "C")
    Sc = next(r for r in calls if r["strike"] == sc.strike)
    put_cr = -(st.net_nat) - (OB._px(Sc, -1, mode) - OB._px(next(r for r in calls if r["strike"] == lc.strike), 1, mode))
    for r in calls:
        if r["strike"] <= sc.strike:
            continue
        w = r["strike"] - sc.strike
        c = OB._px(Sc, -1, mode) - OB._px(r, 1, mode)
        if put_cr + c >= w:
            assert abs(share - 1 / 3) <= abs(c / w - 1 / 3) + 0.006
    st2, _ = OB.jade(ch, cs_for("QQQ", state="Fresh Breakout"), S, "MGN")
    assert any("top of its range" in n for n in st2.notes)


def test_jade_has_credit_stop_and_dte_note(raw, S):
    """6 Dec 2026 (Ross Young / tastylive, judgement): a 3x-credit stop line and the 45-60 DTE note."""
    st, _ = OB.jade(chain(raw, S, "QQQ"), cs_for("QQQ", state="Pullback to Support"), S, "MGN")
    assert any(r.startswith("Stop: close at a loss of 3x the credit") for r in st.rules)
    assert any("Built at 39-60 DTE" in r and "VIX/VIX3M under 0.90" in r for r in st.rules)


def test_jade_prefers_a_39_60_dte_expiry_else_the_near_bucket(raw, S):
    """12 Dec 2026 (new-strategies Step 2): 39-60 DTE nearest 45 when the chain has it, else the 24-45 DTE near expiry."""
    import copy
    ch = chain(raw, S, "QQQ")
    near = next(e for e, v in ch["expiries"].items() if v["bucket"] == "near")
    win = [v["dte"] for v in ch["expiries"].values() if 39 <= v["dte"] <= 60]
    st, _ = OB.jade(ch, cs_for("QQQ", state="Pullback to Support"), S, "MGN")
    assert st is not None
    if not win:
        assert st.legs[0].expiry == near
    ch2 = copy.deepcopy(ch)
    ch2["expiries"][near]["dte"] = 47           # the near expiry now sits in the window
    other = next(e for e, v in ch2["expiries"].items() if v["bucket"] == "mid")
    ch2["expiries"][other]["dte"] = 58          # also in the window, further from 45
    st2, _ = OB.jade(ch2, cs_for("QQQ", state="Pullback to Support"), S, "MGN")
    assert st2.legs[0].expiry == near and st2.legs[0].dte == 47


def test_big_lizard_shape_zero_upside_and_verdict(raw, S):
    """6 Dec 2026: short ATM straddle + long OTM call (credit >= call wing) + a put wing; defined risk; verdict attached."""
    ch = chain(raw, S, "QQQ")
    st, why = OB.big_lizard(ch, cs_for("QQQ", state="Pullback to Support"), S, "MGN")
    if st is None:
        pytest.skip(f"fixture quotes build no Big Lizard: {why}")
    sp, lp, sc, lc = st.legs
    assert sp.qty == -1 and sc.qty == -1 and sp.strike == sc.strike and sp.right == "P" and sc.right == "C"
    assert lp.qty == 1 and lp.strike < sp.strike and lc.qty == 1 and lc.strike > sc.strike
    assert abs(sp.strike - ch["spot"]) <= min(abs(r["strike"] - ch["spot"]) for r in OB._rows(ch, next(
        e for e, v in ch["expiries"].items() if v["dte"] == sp.dte), "C")) + 1e-9
    assert st.zero_upside_risk is True and st.max_profit is not None and st.max_loss > 0      # defined risk both ways
    assert _payoff_above(st) >= 0                                                              # no upside loss at mid
    assert st.extra["verdict"].startswith("Not recommended")
    assert any(r.startswith("Stop: close at a loss of 3x") for r in st.rules)
    OB.smsf_tag(st, "Index / Liquid ETF", S)
    assert st.smsf == "Check"          # same-expiry 4-leg combo, like the jade (Grok review, PR 70)


def _payoff_above(st):
    far = max(l.strike for l in st.legs) * 2
    return OB._payoff(st.legs, far) - st.net_mid


def test_big_lizard_is_an_extra_card_in_rich_iv_only(raw, S):
    assert "big_lizard" in OB.plan("Pullback to Support", "Rich", "Index / Liquid ETF")
    assert "big_lizard" in OB.plan("Range / Chop", "Rich", "Index / Liquid ETF")
    for st_, rg in (("Pullback to Support", "Normal"), ("Range / Chop", "Cheap"), ("Fresh Breakout", "Rich")):
        assert "big_lizard" not in OB.plan(st_, rg, "Index / Liquid ETF")
    assert "big_lizard" not in OB.plan("Pullback to Support", "Earnings", "Index / Liquid ETF")
    out = OB.propose(cs_for("QQQ", state="Pullback to Support"), chain(raw, S, "QQQ"), {"regime": "Rich"}, "MGN", S)
    keys = [s.key for s in out["top"]]
    if "big_lizard" in keys:
        assert keys[-1] == "big_lizard" and len([k for k in keys if k != "big_lizard"]) <= 2


def test_ideas_never_suggest_the_big_lizard():
    from trading_hub.stocks import ideas
    card = {"key": "big_lizard", "name": "Defined-Risk Big Lizard", "liquidity": "PASS", "extra": {"verdict": "Not recommended"}}
    out = ideas.build(None, {"rows": [{"cs": {"ticker": "QQQ", "state": "Range / Chop"}, "top": [card]}]})
    r = out["rows"][0]
    assert r["best"] is None and r["alts"][0]["caution"] == "Not recommended"
