# from: pv tests/test_v250.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_finder_plan_and_rules_render
"""v2.5.0: the Diagonal finder's trade plan (structure, expiries, strikes, management, exits) and the plan on the Rules tab."""
import copy
from datetime import date
from pathlib import Path

import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_math as OM
from trading_hub.stocks import options_structures as OB

APP = Path(__file__).resolve().parents[1]
TODAY = date(2026, 11, 28)


@pytest.fixture
def S():
    return copy.deepcopy(load_settings())


def _cvx(**kw):
    d = dict(ticker="CVX", state="Pullback to Support", tier="Mega-Cap Liquid", close=209.5, ma20=212.0, ma50=208.5,
             ma200=193.8, wk_ema8=214.0, wk_ema21=206.2, rsi14=47.0, rsi_rising=True, atr10_60=0.94, low20_break5=False,
             ema8_21_gap=-0.8, hv20=22.0, hv60=21.0, support=205.0, adx14=18.0, atr_pctile=30.0, atr_n=250)
    d.update(kw)
    return d


def test_expiries_short_friday_and_january_leaps(S):
    ic = S["options"]["itm_diag"]
    se, sd, le, ld = OB.plan_expiries(TODAY, ic)
    assert se.weekday() == 4 and ic["short_dte"][0] <= sd <= ic["short_dte"][0] + 6
    assert le.month == 1 and le.weekday() == 4 and 15 <= le.day <= 21
    assert ic["leaps_dte"][0] <= ld <= ic["leaps_dte"][1]


def test_plan_hits_target_deltas_and_down_mode(S):
    p = OB.diag_plan(_cvx(), S, TODAY)
    assert p["ok"] and p["ready"] and p["mode"] == "down"
    L, Sh = p["legs"]
    lo, hi = S["options"]["itm_diag"]["long_delta"]
    assert lo - 0.03 <= L["Delta"] <= hi + 0.03
    d_lo, d_hi = S["options"]["itm_diag"]["dynamic_short_delta"]["down"]
    assert d_lo - 0.04 <= Sh["Delta"] <= d_hi + 0.04
    assert Sh["Strike"] > L["Strike"] and Sh["Strike"] < 209.5      # an ITM short above the LEAPS strike
    assert L["Strike"] % 5 == 0 and Sh["Strike"] % 2.5 == 0
    assert p["net_debit"] == pytest.approx(L["Est. price"] - Sh["Est. price"], abs=0.02)
    assert p["stop_usd"] == round(L["Est. price"] * 100 * 0.30)
    assert any("ex-dividend" in w for w in p["warnings"])
    assert any("Quick check" in x for x in p["entry"])
    assert any("roll down and out" in x for x in p["manage"]) and "205.00" in p["manage"][-1]


def test_up_mode_sells_shallower_short(S):
    dn = OB.diag_plan(_cvx(), S, TODAY)["legs"][1]["Delta"]
    up = OB.diag_plan(_cvx(ema8_21_gap=1.2), S, TODAY)
    assert up["mode"] == "up" and up["legs"][1]["Delta"] < dn


def test_not_ready_and_gate_warnings(S):
    p = OB.diag_plan(_cvx(rsi14=58.0, atr10_60=1.5), S, TODAY)
    assert p["ok"] and not p["ready"] and not p["gates_ok"]
    assert any("would not build today" in w for w in p["warnings"])


def test_plan_matches_bs(S):
    p = OB.diag_plan(_cvx(), S, TODAY)
    L = p["legs"][0]
    sig = p["vol_used"] / 100
    px = OM.bs_price(209.5, L["Strike"], L["DTE"] / 365, 0.04, sig, "C")
    assert px == pytest.approx(L["Est. price"], abs=0.05)


def test_itm_rules_without_ext_or_support(S):
    r = OB.itm_rules(S["options"]["itm_diag"], None, None)
    assert "None" not in " ".join(r) and r[-1].startswith("Set an invalidation")


