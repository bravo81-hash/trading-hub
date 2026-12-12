"""Warnings on held positions: 1%/month roll gate, earnings before a short leg expires, ex-dividend early assignment."""
from __future__ import annotations

from datetime import date

from trading_hub.stocks import held_checks as HC
from trading_hub.stocks.options_structures import Leg, Structure

TODAY = date(2026, 12, 11)


# ------------------------------------------------------------------ roll gate
def test_roll_gate_passes_at_one_percent_a_month():
    g = HC.roll_gate(credit=0.60, risk_per_share=20.0, months_added=1.0)     # 3% a month
    assert g["status"] == "ok" and g["pct_month"] == 3.0 and "roll pays" in g["text"]
    edge = HC.roll_gate(0.20, 20.0, 1.0)                                       # exactly 1%
    assert edge["status"] == "ok"


def test_roll_gate_fails_below_one_percent_and_says_close_or_hold():
    g = HC.roll_gate(0.30, 20.0, 2.0)                                          # 0.75% a month
    assert g["status"] == "fail" and g["pct_month"] == 0.75
    assert "roll doesn't pay; close or hold" in g["text"]
    debit = HC.roll_gate(-0.10, 20.0, 1.0)
    assert debit["status"] == "fail" and "debit" in debit["text"]


def test_roll_gate_missing_inputs_are_missing_not_pass():
    for args in ((None, 20, 1), (0.5, None, 1), (0.5, 20, None), (0.5, 0, 1), (0.5, 20, 0)):
        assert HC.roll_gate(*args)["status"] == "missing"


def test_months_between():
    assert round(HC.months_between("2026-12-18", "2027-01-15"), 2) == 0.92
    assert HC.months_between("2027-01-15", "2026-12-18") is None


def _leg(qty, k, exp, mid):
    return Leg(qty=qty, right="C", strike=k, expiry=exp, dte=30, bid=mid - 0.05, ask=mid + 0.05, mid=mid, iv=0.3,
               delta=0.7, theta=None, vega=None, stale=False)


def test_roll_proposal_uses_the_held_cards_new_short_and_net_debit():
    src = {"short_strike": 100.0, "short_expiry": "2026-12-18", "fill": 4.0, "leaps_strike": 80.0,
           "leaps_expiry": "2027-12-17", "leaps_fill": 24.0}
    chain = {"expiries": {"2026-12-18": {"dte": 7, "calls": [{"strike": 100.0, "mid": 2.10}]}}}
    card = Structure(key="itm_diag", name="ITM Diagonal (income)", ticker="X", spot=101.0,
                     legs=[_leg(1, 80.0, "2027-12-17", 23.0), _leg(-1, 100.0, "2027-01-15", 2.70)])
    g = HC.roll_proposal(src, chain, {"top": [card]})
    # credit 0.60 on 20.00 at risk over 0.92 months = 3.26% a month
    assert g["status"] == "ok" and g["credit"] == 0.6 and g["risk"] == 20.0 and 3.2 < g["pct_month"] < 3.3
    assert "sell 2027-01-15 100C" in g["proposal"]
    thin = Structure(key="itm_diag", name="", ticker="X", spot=101.0, legs=[_leg(-1, 100.0, "2027-01-15", 2.25)])
    assert HC.roll_proposal(src, chain, {"top": [thin]})["status"] == "fail"       # 0.15 / 20 / 0.92 = 0.8%


def test_roll_proposal_without_a_card_or_fills_is_missing():
    src = {"short_strike": 100.0, "short_expiry": "2026-12-18", "fill": None, "leaps_fill": None}
    assert HC.roll_proposal(src, {"expiries": {}}, {"top": []})["status"] == "missing"
    card = Structure(key="itm_diag", name="", ticker="X", spot=101.0, legs=[_leg(-1, 100.0, "2027-01-15", 2.7)])
    assert HC.roll_proposal(src, {"expiries": {}}, {"top": [card]})["status"] == "missing"


# ------------------------------------------------------------------ earnings
def test_earnings_before_expiry_warns_only_inside_the_window():
    assert HC.earnings_flag("2026-12-15", "2026-12-18", TODAY, "2026-12-18 100C")["kind"] == "earnings_before_expiry"
    assert HC.earnings_flag("2026-12-18", "2026-12-18", TODAY, "x") is not None        # on expiry day counts
    assert HC.earnings_flag("2027-01-20", "2026-12-18", TODAY, "x") is None
    assert HC.earnings_flag("2026-12-01", "2026-12-18", TODAY, "x") is None           # already reported
    assert HC.earnings_flag(None, "2026-12-18", TODAY, "x") is None


# ------------------------------------------------------------------ ex-dividend
DIV = {"ex_div": "2026-12-15", "amount": 0.50, "status": "confirmed"}


def test_exdiv_warns_when_extrinsic_below_dividend_plus_5c():
    # spot 110, strike 100, mid 10.40 -> extrinsic 0.40 < 0.55
    f = HC.exdiv_flag(DIV, 100, "2026-12-18", 10.40, 110.0, TODAY, "2026-12-18 100C")
    assert f["kind"] == "exdiv_assign" and f["extrinsic"] == 0.4 and f["level"] == "warn"
    # extrinsic 0.60 >= 0.55: no warning
    assert HC.exdiv_flag(DIV, 100, "2026-12-18", 10.60, 110.0, TODAY, "x") is None


def test_exdiv_after_expiry_or_past_is_silent():
    assert HC.exdiv_flag({**DIV, "ex_div": "2026-12-21"}, 100, "2026-12-18", 10.1, 110.0, TODAY, "x") is None
    assert HC.exdiv_flag({**DIV, "ex_div": "2026-12-01"}, 100, "2026-12-18", 10.1, 110.0, TODAY, "x") is None
    assert HC.exdiv_flag({"status": "none"}, 100, "2026-12-18", 10.1, 110.0, TODAY, "x") is None


def test_exdiv_missing_amount_or_mark_is_missing_not_silent():
    assert HC.exdiv_flag({**DIV, "amount": None}, 100, "2026-12-18", 10.1, 110.0, TODAY, "x")["level"] == "missing"
    assert HC.exdiv_flag(DIV, 100, "2026-12-18", None, None, TODAY, "x")["level"] == "missing"
    assert HC.exdiv_flag({"status": "unknown"}, 100, "2026-12-18", 10.1, 110.0, TODAY, "x")["kind"] == "exdiv_unknown"


# ------------------------------------------------------------------ per ticker, from hub data
def test_leg_warnings_reads_structurer_events_and_ibkr_marks():
    legs = [{"symbol": "KO", "secType": "STK", "qty": 100, "account": "MGN"},
            {"symbol": "KO", "secType": "OPT", "right": "C", "strike": 60.0, "expiry": "2026-12-18", "qty": -1, "account": "MGN"}]
    structurer = {"rows": [{"cs": {"ticker": "KO"}, "chain": {"earnings": "2026-12-16", "earnings_unknown": False,
                                                            "dividend": {"ex_div": "2026-12-14", "amount": 0.51, "status": "confirmed"}}}]}
    risk = {"_feed": {"marks": [{"account": "MGN", "underlying": "KO", "right": "C", "strike": 60.0, "expiry": "20261218",
                                 "mid": 3.20, "spot": 63.0}]}}
    ev = HC.events_from_structurer(structurer)
    w = HC.leg_warnings("KO", legs, ev.get("KO"), {}, HC.marks_by_leg(risk), TODAY)
    kinds = {x["kind"] for x in w}
    assert kinds == {"earnings_before_expiry", "exdiv_assign"}


def test_leg_warnings_no_shorts_no_warnings_and_unknown_earnings_is_shown():
    assert HC.leg_warnings("KO", [{"symbol": "KO", "secType": "STK", "qty": 100}], None, {}, {}, TODAY) == []
    put = [{"symbol": "KO", "secType": "OPT", "right": "P", "strike": 55.0, "expiry": "2026-12-18", "qty": -1}]
    w = HC.leg_warnings("KO", put, None, {}, {}, TODAY)
    assert [x["kind"] for x in w] == ["earnings_unknown"]


def test_held_plans_carries_warnings_without_changing_status():
    import numpy as np
    import pandas as pd

    from trading_hub.stocks import exits as X
    c = pd.Series(np.linspace(50, 63, 260), index=pd.bdate_range("2025-12-01", periods=260))
    df = pd.DataFrame({"Open": c, "High": c + 0.5, "Low": c - 0.5, "Close": c, "Volume": 1e6})
    pos = {"status": "ok", "rows": [
        {"symbol": "KO", "secType": "STK", "qty": 100, "account": "MGN"},
        {"symbol": "KO", "secType": "OPT", "right": "C", "strike": 60.0, "expiry": "2026-12-18", "qty": -1, "account": "MGN"}],
        "agg": {"KO": {"structures": ["covered call"], "bias": "Long exposure", "accounts": ["MGN"]}}}
    structurer = {"rows": [{"cs": {"ticker": "KO"}, "chain": {"earnings": "2026-12-16", "earnings_unknown": False}}]}
    orig = X.bars_for
    X.bars_for = lambda *a, **k: df
    try:
        out = X.held_plans(pos, None, None, None, now=pd.Timestamp("2026-12-11 15:00", tz="America/New_York").to_pydatetime(),
                           structurer=structurer)
    finally:
        X.bars_for = orig
    row = out["rows"][0]
    assert row["status"] == "hold"
    assert [w["kind"] for w in row["warnings"]] == ["earnings_before_expiry"]
    assert out["counts"]["warn"] == 1
