"""core/smsf.py: every SMSF case from PV (options_structures.smsf_tag) and FLY (strategies / orders guards)."""
from datetime import date

import pytest

from trading_hub.core import smsf

FRONT, BACK = "20270115", "20270219"


def cal(right="C", front=FRONT, back=BACK, **kw):
    return [{"qty": -1, "right": right, "expiry": front, **kw}, {"qty": 1, "right": right, "expiry": back}]


# FLY: call calendars/diagonals on SPX are rejected in the SMSF; put calendars are allowed
@pytest.mark.parametrize("und", ["SPX", "SPXW", "RUT", "RUTW", "XSP", "NDX", "VIX"])
def test_call_calendar_on_cash_index_blocked(und):
    assert smsf.check(und, cal("C"))["status"] == smsf.BLOCKED


def test_put_calendar_on_index_allowed():
    assert smsf.check("SPX", cal("P"))["status"] == smsf.ALLOWED


def test_short_call_after_long_call_is_not_a_time_spread():
    legs = [{"qty": 1, "right": "C", "expiry": FRONT}, {"qty": -1, "right": "C", "expiry": BACK}]
    assert smsf.check("SPX", legs)["status"] == smsf.ALLOWED


def test_same_expiry_fly_plus_call_vertical_allowed():  # FLY's SMSF variant, staged as one BAG
    legs = [{"qty": 1, "right": "P", "expiry": FRONT}, {"qty": -2, "right": "P", "expiry": FRONT},
            {"qty": 1, "right": "P", "expiry": FRONT}, {"qty": -1, "right": "C", "expiry": FRONT},
            {"qty": 1, "right": "C", "expiry": FRONT}]
    assert smsf.check("SPX", legs)["status"] == smsf.ALLOWED


# PV: single stock / ETF call diagonals are allowed, unless the far-dated setting blocks them
@pytest.mark.parametrize("und", ["INSM", "SPY", "SPXL", "VIXY", "SPXU"])
def test_stock_and_etf_call_diagonal_allowed(und):
    assert smsf.check(und, cal("C"))["status"] == smsf.ALLOWED


def test_far_dated_block_setting():
    s = {"options": {"smsf_far_dated_diagonals": "block", "smsf_max_diagonal_dte": 180}}
    legs = [{"qty": -1, "right": "C", "expiry": FRONT, "dte": 30}, {"qty": 1, "right": "C", "expiry": "20280121", "dte": 400}]
    assert smsf.check("SPY", legs, s)["status"] == smsf.BLOCKED
    legs[1]["dte"] = 120
    assert smsf.check("SPY", legs, s)["status"] == smsf.ALLOWED


def test_far_dated_block_uses_et_today_when_no_dte():
    s = {"options": {"smsf_far_dated_diagonals": "block"}}
    assert smsf.check("SPY", cal("C", back="20280121"), s, today=date(2026, 12, 2))["status"] == smsf.BLOCKED


def test_far_dated_block_without_dte_is_check_not_pass():  # missing is never shown as PASS
    s = {"options": {"smsf_far_dated_diagonals": "block"}}
    assert smsf.check("SPY", cal("C"), s)["status"] == smsf.CHECK


@pytest.mark.parametrize("kind", ["asym_ir", "jade", "bear_ir", "iron_condor"])
def test_pv_same_expiry_combos_are_check(kind):
    legs = [{"qty": -1, "right": "P", "expiry": FRONT}, {"qty": 1, "right": "P", "expiry": FRONT}]
    assert smsf.check("AAPL", legs, kind=kind)["status"] == smsf.CHECK


def test_custom_cash_index_list():
    s = {"options": {"smsf_cash_indexes": ["SPX"]}}
    assert smsf.check("RUT", cal("C"), s)["status"] == smsf.ALLOWED


def test_guard_raises_only_for_smsf():
    smsf.guard("MGN", "SPX", cal("C"))
    with pytest.raises(ValueError, match="cash-settled"):
        smsf.guard("SMSF", "SPX", cal("C"))
    smsf.guard("SMSF", "SPX", cal("P"))


def test_iso_and_date_expiries():
    legs = [{"qty": -1, "right": "C", "expiry": "2027-01-15"}, {"qty": 1, "right": "C", "expiry": date(2027, 2, 19)}]
    assert smsf.check("SPX", legs)["status"] == smsf.BLOCKED
