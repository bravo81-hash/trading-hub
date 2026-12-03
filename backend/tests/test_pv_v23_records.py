# from: pv tests/test_v23_records.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_options_journal_records_and_scores_at_natural, test_options_journal_leaves_calendars_unscored, test_grade_letters_wait_for_30_finished_calls_per_grade
"""v2.3: position pairing (SPX/RUT noise), the structurer paper record, grade gating, pipeline hedge panel / journal."""

import copy
import json

import numpy as np
import pandas as pd
import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_pipeline as OP
from trading_hub.stocks import held as POS
from test_pv_v22_integration import demo  # noqa: F401  (fixture)


def _opt(right, strike, qty, exp="2026-12-18"):
    return {"secType": "OPT", "right": right, "strike": float(strike), "expiry": exp, "qty": qty}


def test_unequal_quantities_split_into_units():
    v = POS.detect_structures([_opt("P", 100, -3), _opt("P", 95, 2)])
    assert sorted(v) == sorted(["bull put spread", "bull put spread", "cash-secured put"])


def test_verticals_pair_the_nearest_strikes():
    v = POS.detect_structures([_opt("P", 5000, -1), _opt("P", 4990, 1), _opt("P", 4500, -1), _opt("P", 4490, 1)])
    assert v == ["bull put spread", "bull put spread"]


def test_big_index_book_compacts():
    legs = [_opt("P", 4000 + 10 * k, 1) for k in range(9)] + [_opt("C", 6000, -2), _opt("C", 6050, 2)]
    names = POS.detect_structures(legs)
    c = POS.compact(names)
    assert "long put ×9" in c and len(c) <= 3


@pytest.fixture
def S(tmp_path):
    s = copy.deepcopy(load_settings())
    s.setdefault("journal", {})["path"] = str(tmp_path / "j.sqlite")
    return s


def _result(spot=100.0, legs=None, date="2026-01-05", key="bull_put", net_nat=-1.0, max_loss=4.0):
    legs = legs or [{"qty": -1, "right": "P", "strike": 95.0, "expiry": "2026-01-30", "dte": 25},
                    {"qty": 1, "right": "P", "strike": 90.0, "expiry": "2026-01-30", "dte": 25}]
    st = {"key": key, "name": key, "liquidity": "PASS", "spot": spot, "net_mid": net_nat + 0.1, "net_nat": net_nat,
          "max_loss": max_loss, "max_profit": 1.0, "legs": legs}
    return {"account": "MGN", "rows": [{"cs": {"date": date, "ticker": "XYZ", "state": "Pullback to Support"},
                                        "top": [st], "chain": {"source": "test"}}]}


def _frame(start="2026-01-02", n=60, px=100.0, end_px=None):
    idx = pd.bdate_range(start, periods=n)
    c = np.full(n, px)
    if end_px is not None:
        c[10:] = end_px
    return pd.DataFrame({"Close": c}, index=idx)








def test_pipeline_exposes_hedges_no_trade_and_skips_journal_in_demo(demo):  # noqa: F811
    S, b, pos = demo
    out = OP.run(b, S, "MGN", tickers=["NVDA"], demo=True, positions=pos)
    assert "hedges" in out and all("no_trade" in r for r in out["rows"])
    assert "journal" not in out                                             # demo is never logged
    assert all(not (x["state"] == "Hedge Candidate") for x in out["states"])
    for h in out["hedges"]:
        assert h["cs"]["state"] == "Hedge Candidate" and h["hedge_reasons"]
    pub = OP.public_payload(out)
    assert "hedges" in pub and all("no_trade" in r for r in pub["rows"])
    blob = json.dumps(pub, default=str)
    assert "U1112447" not in blob
