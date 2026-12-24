"""Vol helpers (E6): goldens generated from PV, FLY, OD and TM code on the same series."""
import json
import math
import random
from pathlib import Path

import pytest

from trading_hub.core import volmath as vm

GOLD = json.loads((Path(__file__).parent / "fixtures" / "p1_goldens.json").read_text(encoding="utf-8"))
SER = GOLD["series"]
CLOSE, HIGH, LOW = SER["close"], SER["high"], SER["low"]
TOL = dict(rel=1e-9)


# ---- goldens
def test_realised_vol_matches_pv_hist_vol():
    assert vm.realised_vol(CLOSE, 20) == pytest.approx(GOLD["pv_hv"][0], **TOL)
    assert vm.realised_vol(CLOSE, 60) == pytest.approx(GOLD["pv_hv"][1], **TOL)


def test_realised_vol_matches_fly_regime():
    assert vm.realised_vol(CLOSE, 10) == pytest.approx(GOLD["fly_rv"][0], **TOL)
    assert vm.realised_vol(CLOSE, 20) == pytest.approx(GOLD["fly_rv"][1], **TOL)


def test_atr_pct_matches_fly_regime():
    assert vm.atr_pct(HIGH, LOW, CLOSE, 14) == pytest.approx(GOLD["fly_atr"][0], **TOL)
    assert vm.atr_pct(None, None, CLOSE, 14) == pytest.approx(GOLD["fly_atr"][1], **TOL)  # close-to-close fallback


def test_percentile_zscore_forward_vol_match_od_and_fly():
    assert vm.percentile(CLOSE, CLOSE[-1]) == pytest.approx(GOLD["od_pct"])
    assert vm.percentile(CLOSE, CLOSE[-1]) == pytest.approx(GOLD["fly_pct"])
    assert vm.zscore(CLOSE, CLOSE[-1]) == pytest.approx(GOLD["od_z"], **TOL)
    assert vm.forward_vol(0.10, 15 / 365, 0.12, 22 / 365) == pytest.approx(GOLD["od_fwd"], **TOL)
    assert vm.interp_total_variance([(0.1, 0.2), (0.3, 0.25)], 0.2) == pytest.approx(GOLD["od_itv"], **TOL)


def test_rolling_matches_point_estimate():
    roll = vm.rolling_realised_vol(CLOSE, 20)
    assert len(roll) == len(CLOSE)
    assert roll[19] is None and roll[20] is not None
    assert roll[-1] == pytest.approx(vm.realised_vol(CLOSE, 20), **TOL)
    assert roll[40] == pytest.approx(vm.realised_vol(CLOSE[:41], 20), **TOL)


# ---- ported old-app unit tests
# from: PV tests/test_options_math.py:51
def test_hist_vol_annualised_percent():
    rnd = random.Random(1)
    lr = [rnd.gauss(0, 0.02) for _ in range(400)]
    close, p = [], 100.0
    for r in lr:
        p *= math.exp(r)
        close.append(p)
    assert vm.realised_vol(close, 252) == pytest.approx(0.02 * math.sqrt(252) * 100, rel=0.12)
    assert vm.realised_vol(close[:5], 20) is None


def test_realised_vol_min_returns_and_missing():
    assert vm.realised_vol(CLOSE[:8], 10) is None
    assert vm.realised_vol(CLOSE[:8], 10, min_returns=5) is not None   # FLY's lenient rule
    with_gaps = CLOSE[:30] + [None, float("nan")] + CLOSE[30:]
    assert vm.realised_vol(with_gaps, 20) == pytest.approx(vm.realised_vol(CLOSE, 20), **TOL)
    assert vm.realised_vol([], 20) is None
    roll = vm.rolling_realised_vol(with_gaps, 5)
    assert roll[31] is None and roll[34] is None   # windows touching a gap are missing, not zero


# from: TM tests/test_risk_metrics.py:187
def test_iv_rank_percentile_and_invalid_values():
    s = vm.iv_stats([.1, .2, -1, float("nan"), .4, .3, None, 1.7976931348623157e308])
    assert s["iv_rank"] == pytest.approx(200 / 3)
    assert s["iv_percentile"] == 50
    assert s["chg_pct"] == pytest.approx(-25)
    assert s["samples"] == 4
    assert vm.iv_rank([.2, .2, .2]) is None        # flat year: no rank, not 0
    assert vm.iv_percentile([.2]) is None
    assert vm.iv_stats([]) is None


# from: OD tests/test_volmath.py
def test_od_volmath_suite():
    assert abs(vm.forward_vol(0.2, 0.1, 0.2, 0.3) - 0.2) < 1e-12
    assert vm.forward_vol(0.10, 15 / 365, 0.12, 22 / 365) > 0.12
    assert vm.forward_vol(0.3, 0.2, 0.1, 0.3) is None      # negative forward variance
    assert vm.forward_vol(None, 0.1, 0.2, 0.3) is None
    pts = [(0.1, 0.2), (0.3, 0.25)]
    assert abs(vm.interp_total_variance(pts, 0.1) - 0.2) < 1e-12
    assert abs(vm.interp_total_variance(pts, 0.3) - 0.25) < 1e-12
    assert 0.2 < vm.interp_total_variance(pts, 0.2) < 0.25
    assert vm.interp_total_variance([], 0.2) is None
    assert abs(vm.interp_by_delta([(-0.5, 0.10), (-0.1, 0.20)], -0.3) - 0.15) < 1e-12
    assert vm.interp_by_delta([(-0.5, 0.10), (-0.1, 0.20)], -0.6) is None
    assert vm.zscore([1, 2, 3] * 10, 2) == 0
    assert vm.zscore([1, 2, 3], 2) is None
    assert vm.percentile([], 1) is None and vm.percentile([1, 2], None) is None


def test_true_range_and_atr_basics():
    tr = vm.true_range([11, 12, 10], [9, 10, 8], [10, 11, 9])
    assert tr == [2, 2, 3]
    assert vm.atr([11, 12, 10], [9, 10, 8], [10, 11, 9], period=2) == pytest.approx(2.5)  # 2 -> 2 -> 0.5*2 + 0.5*3
    assert vm.atr_pct(None, None, []) is None
