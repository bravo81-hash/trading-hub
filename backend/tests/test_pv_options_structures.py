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
    return json.loads(FIX.read_text(encoding="utf-8"))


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


def test_insm_liquidity_gate_fails_wide_markets(raw, S):
    ch = chain(raw, S, "INSM")
    cp, _ = OB.csp(ch, cs_for("INSM"), S, "MGN")           # a lone put has no width: its bid-ask is judged on the credit
    assert cp.liquidity == "FAIL" and cp.friction_pct_credit > 25 and "of the credit" in cp.liquidity_note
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


def test_a_diagonals_breakeven_is_where_it_crosses_zero(raw, S):
    """BUG-244: it was the next point of the grid, up to 0.27% of the price too high."""
    st, _ = OB.diagonal(chain(raw, S, "NVDA"), cs_for("NVDA"), S, "MGN")
    L, Sh = st.legs
    be = st.breakevens[0]
    worth = OB.bs_price(be, L.strike, (L.dte - Sh.dte) / 365, 0.04, L.iv, "C") - max(be - Sh.strike, 0)
    assert worth == pytest.approx(st.net_mid, abs=0.02)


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


def test_zebra_unlimited_upside_and_extrinsic(raw, S):
    st, _ = OB.zebra(chain(raw, S, "NVDA"), cs_for("NVDA"), S, "MGN")
    assert [l.qty for l in st.legs] == [2, -1]
    assert st.max_profit is None and st.rr is None and st.max_loss == pytest.approx(st.net_mid)
    assert any("extrinsic" in n for n in st.notes)
    st, why = OB.zebra(chain(raw, S, "INSM"), cs_for("INSM"), S, "MGN")
    assert st is None and "liquid" in why


def pays(s, **limits):
    """These settings with a lower minimum pay, to look at a card the fixture's thin credits no longer reach."""
    s = copy.deepcopy(s)
    s["options"].update(limits)
    return s


def test_bull_put_is_the_wide_20_5_delta_spread(raw, S):
    """22 Dec 2026: sell ~20 delta, buy ~5 delta, near expiry (docs/research/STOCK_STRUCTURES.md)."""
    ch = chain(raw, S, "NVDA")
    st, why = OB.bull_put(ch, cs_for("NVDA"), S, "MGN")
    assert st is None and "under 12%" in why                                  # 2 Jan 2027: 12% of the width, was 10
    st, _ = OB.bull_put(ch, cs_for("NVDA"), pays(S, put_spread_min_credit_pct=10), "MGN")
    sp, lp = st.legs
    credit = -st.net_mid
    assert st.kind == "credit" and sp.qty == -1 and lp.qty == 1 and lp.strike < sp.strike < ch["spot"]
    assert 0.15 <= abs(sp.delta) <= 0.25 and 0.02 <= abs(lp.delta) <= 0.09 and 24 <= sp.dte <= 45
    assert st.max_profit == pytest.approx(credit) and st.max_loss == pytest.approx(st.width - credit)
    assert st.breakevens == [pytest.approx(sp.strike - credit, abs=0.01)]
    # these after-close quotes cost 30% of the credit to cross: under the 15%-of-width rule alone it would have passed
    assert st.friction_pct_width < 15 and st.friction_pct_credit > 25 and st.liquidity == "FAIL"
    st, why = OB.bull_put(chain(raw, S, "QQQ"), cs_for("QQQ"), S, "MGN")     # 8% of an 80-point width: too thin to sell
    assert st is None and "under 12% of the 80 width" in why


def test_cash_secured_put_card(raw, S):
    st, why = OB.csp(chain(raw, S, "QQQ"), cs_for("QQQ"), S, "MGN")
    assert st is None and "under 1.5%" in why                                 # 2 Jan 2027: 1.5% of the strike, was 1
    st, _ = OB.csp(chain(raw, S, "QQQ"), cs_for("QQQ"), pays(S, csp_min_credit_pct=1), "MGN")
    (p,) = st.legs
    credit = -st.net_mid
    assert p.qty == -1 and p.right == "P" and 0.15 <= abs(p.delta) <= 0.25
    assert st.max_profit == pytest.approx(credit) and st.max_loss == pytest.approx(p.strike - credit)     # assigned, then to zero
    assert st.liquidity == "PASS" and any("50% of the credit" in x for x in st.rules)
    assert OB.smsf_tag(copy.deepcopy(st), "Index / Liquid ETF", S).smsf == "Check"      # only the account's cash can say (stocks/cash.py)
    S2 = copy.deepcopy(S)
    S2["options"]["csp_min_credit_pct"] = 5
    st, why = OB.csp(chain(raw, S, "QQQ"), cs_for("QQQ"), S2, "MGN")
    assert st is None and "under 5%" in why


def test_the_removed_structures_are_gone():
    """22 Dec 2026 (Bhavik: strip what is only noise): each lost money after costs in the replay on 78 stocks."""
    gone = {"asym_ir", "jade", "big_lizard", "iron_condor"}
    assert not gone & (set(OB.NAMES) | set(OB.BUILDERS))
    for state in ("Fresh Breakout", "Jumped / Extended Today", "Pullback to Support", "Range / Chop", "Hedge Candidate"):
        for regime in ("Cheap", "Normal", "Rich", "Earnings"):
            for tier in TIER.values():
                keys = OB.plan(state, regime, tier)
                assert keys and not gone & set(keys) and set(keys) <= set(OB.BUILDERS)
                # the cash-secured put rides behind the put spread, never in cheap volatility or into earnings
                if "csp" in keys:
                    assert keys[keys.index("csp") - 1] == "bull_put" and regime not in ("Cheap", "Earnings")


def test_the_cash_secured_put_is_an_extra_card(raw, S):
    out = OB.propose(cs_for("QQQ", state="Jumped / Extended Today"), chain(raw, S, "QQQ"), {"regime": "Normal"}, "MGN", pays(S, csp_min_credit_pct=1))
    keys = [x.key for x in out["top"]]
    assert keys[-1] == "csp" and len(keys) == 3 and "bull_call" in keys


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
    assert OB.plan("Range / Chop", "Normal", "Range-Bound Cyclical")[:2] == ["bull_put", "csp"]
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
    for build in (OB.bull_put, OB.csp):
        st, why = build(ch, cs_for("PIN", tier="High-Vol / Mid-Small / Scanner", support=45.0), S, "MGN")
        assert st is None and "under" in why
    c = cs_for("PIN", state="Fresh Breakout", tier="High-Vol / Mid-Small / Scanner", support=45.0)
    c.hv20 = 4.0
    out = OB.propose(c, OD.synthetic_chain("PIN", 46.0, 40, S), {"regime": "Normal"}, "MGN", S)
    assert out["top"] and any("takeover" in n for n in out["top"][0].notes)


def test_a_tested_card_says_so_first(S):
    """The screen shows the first four notes: the tested line was the last one of a card and could fall off."""
    seen = set()
    for state in ("Fresh Breakout", "Pullback to Support"):
        for card in OB.propose(cs_for("SPY", state=state), OD.synthetic_chain("SPY", 500.0, 20, S), {"regime": "Normal"}, "MGN", S)["top"]:
            if card.key in OB.TESTED:
                seen.add(card.key)
                assert card.notes[0] == OB.tested_note(card.key)
    assert {"bull_call", "bull_put"} & seen


def test_the_numbers_on_the_cards_are_the_replays_own():
    """23 Dec 2026: every tested figure on a card comes from the run that measured that exact card."""
    import re
    from pathlib import Path
    text = (Path(__file__).parents[2] / "research/structures_bt/card_exact.txt").read_text(encoding="utf-8")
    head = text[text.index("headline:"):text.index("tight quotes:")]
    for key, note in OB.TESTED.items():
        m = re.search(rf"^ *{key} +\d+ +[\d.]+ +(-?[\d.]+) +\[(-?[\d.]+), (-?[\d.]+)\] +(-?[\d.]+) +([\d.]+)", head, re.M)
        net, lo, hi, mid, won = (float(x) for x in m.groups())
        assert note.startswith(f"{won:.0f}% won")
        if net < 0:
            assert f"lost {-net:.1f}%" in note and f"made {mid:.1f}%" in note
        else:
            assert f"+{net:.1f}%" in note and f"{lo:+.1f} to {hi:+.1f}" in note
