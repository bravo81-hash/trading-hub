# from: pv tests/test_v22_integration.py (ported for C6: imports point at trading_hub.stocks)
# Dropped here (PV journal / snapshot / Streamlit / own-TWS-client / PV-repo file checks; moved to C1/C7/C9 or replaced by tests/test_no_order_code.py): test_ast_look_only_across_every_module, test_only_read_only_ib_calls_in_positions_module, test_scrub_replaces_account_shaped_strings, test_snapshot_is_privacy_safe_and_has_options_tab, test_options_tab_in_app_demo
"""v2.2 end-to-end: look-only AST guard, options pipeline in DEMO, privacy of the HTML snapshot, app tab."""

import ast
import json
import re
from pathlib import Path

import pytest

from pv_compat import load_settings
from trading_hub.stocks import options_pipeline as OP
from trading_hub.stocks import pipeline
from trading_hub.stocks import held as POS
from trading_hub.positions import structures

# from: pv tests/test_positions.py:21 (BOOK), as C1 canonical legs: account aliases only, never IDs
_L = [("Account 1", "NVDA", 2, "OPT", "C", 150, "20270219"), ("Account 1", "NVDA", -1, "OPT", "C", 170, "20270219"),
      ("SMSF", "NVDA", -1, "OPT", "P", 150, "20261218"), ("SMSF", "INSM", 1, "OPT", "C", 135, "20270319"),
      ("SMSF", "INSM", -1, "OPT", "C", 165, "20261218"), ("MGN", "AAL", 100, "STK", None, None, None),
      ("MGN", "AAL", -1, "OPT", "C", 14, "20261218"), ("MGN", "AAL", -1, "OPT", "P", 14, "20261218"),
      ("MGN", "TSCO", -1, "OPT", "P", 50, "20261218"), ("MGN", "ZERO", 0, "STK", None, None, None)]
LEGS = [{"account": a, "underlying": u, "qty": q, "secType": sec, "right": r, "strike": k, "expiry": e}
        for a, u, q, sec, r, k, e in _L]

APP = Path(__file__).resolve().parents[1]
NEW = {"options_math.py", "options_screen.py", "options_data.py", "options_structures.py", "options_pipeline.py", "positions.py", "options_journal.py"}
BANNED_CALLS = {"placeOrder", "cancelOrder", "reqGlobalCancel", "whatIfOrder", "whatIfOrderAsync", "bracketOrder",
                "MarketOrder", "LimitOrder", "StopOrder", "StopLimitOrder", "Order", "oneCancelsAll", "reqOpenOrders",
                "reqAllOpenOrders", "reqAutoOpenOrders", "reqCompletedOrders", "exerciseOptions", "placeOrderAsync"}
BANNED_IMPORTS = BANNED_CALLS | {"Trade", "OrderState"}


def _sources():
    return [p for p in APP.rglob("*.py") if ".venv" not in p.parts and "tests" not in p.parts]


def _name(node):
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else None)








@pytest.fixture(scope="module")
def demo():
    from trading_hub.stocks.demo import demo_frames
    S = load_settings()
    S["fa_accounts"] = {"U1112447": "SMSF"}
    names = ["NVDA", "AAPL", "MSFT", "AMZN", "INSM", "TSCO", "INTC", "AAL", "QQQ", "SPY", "IWM", "^VIX"]
    b = pipeline.run(S, "free", [], False, names[:-1], {}, False, None, frames_override=demo_frames(names), demo=True,
                     journal=False)
    rows = structures.rows_from_legs(LEGS)
    pos = {"source": "TWS (live, read-only)", "saved_at": "test", "accounts": sorted({r["account"] for r in rows}),
           "rows": rows, "agg": POS.aggregate(rows), "note": ""}
    return S, b, pos


def test_options_pipeline_demo_end_to_end(demo):
    S, b, pos = demo
    out = OP.run(b, S, "MGN", tickers=["NVDA", "INSM"], demo=True, positions=pos)
    assert out["n_screened"] >= 9 and out["rows"] and not out["errors"]   # C6: My Positions now from held positions
    tick = [r["cs"]["ticker"] for r in out["rows"]]
    # v2.4.4: rows are sorted PASS > CHECK > FAIL > none (stable), so manual lookups are present but no longer pinned first
    assert {"NVDA", "INSM"} <= set(tick)
    rk = [OP.STATUS_RANK.get(OP.row_status(r), 3) for r in out["rows"]]
    assert rk == sorted(rk)
    nv = next(r for r in out["rows"] if r["cs"]["ticker"] == "NVDA")
    assert nv["held"].startswith("Already held: 2 accounts") and "multiple structures" in nv["held"]
    assert nv["chain"]["source"].startswith("DEMO")
    for r in out["rows"]:
        for st in r["top"]:
            assert st["tv"].startswith("https://www.tradingview.com/chart/?symbol=")
            assert st["liquidity"] in ("PASS", "CHECK", "FAIL") and st["smsf"] in ("Allowed", "Blocked", "Check")
    hid = OP.run(b, S, "MGN", tickers=["NVDA"], demo=True, positions=pos, hide_held=True)
    assert "NVDA" in [r["cs"]["ticker"] for r in hid["rows"]]          # manual ticker always shown, badge kept
    assert not any(r["held"] and not r["manual"] for r in hid["rows"])
    only = OP.run(b, S, "SMSF", tickers=["NVDA"], only_tickers=True, demo=True, positions=pos)
    assert [r["cs"]["ticker"] for r in only["rows"]] == ["NVDA"]
    assert all(st["smsf"] != "Blocked" for r in only["rows"] for st in r["top"])




