"""Held positions by ticker (A12). Ported from pv_scanner_v2 tests/test_positions.py.

The structure, bias, aggregate and badge assertions are unchanged. PV's own TWS
read, cache and manual fallback tests are gone with that code; rows now come
from the C1 snapshot, whose accounts are already aliases.
"""
import json

from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.positions import service
from trading_hub.positions import structures as POS


def L(acct, sym, qty, sec="STK", right=None, strike=None, expiry=None):
    return {"account": acct, "underlying": sym, "secType": sec, "right": right, "strike": strike,
            "expiry": expiry, "qty": qty, "avg_price": 987.65}


BOOK = [
    L("MGN", "NVDA", 2, "OPT", "C", 150, "20270219"), L("MGN", "NVDA", -1, "OPT", "C", 170, "20270219"),   # ZEBRA
    L("SMSF", "NVDA", -1, "OPT", "P", 150, "20261218"),                                                   # CSP
    L("SMSF", "INSM", 1, "OPT", "C", 135, "20270319"), L("SMSF", "INSM", -1, "OPT", "C", 165, "20261218"),  # diagonal
    L("Account 1", "AAL", 100, "STK"), L("Account 1", "AAL", -1, "OPT", "C", 14, "20261218"),
    L("Account 1", "AAL", -1, "OPT", "P", 14, "20261218"),                                                # covered straddle
    L("Account 1", "TSCO", -1, "OPT", "P", 50, "20261218"),
    L("Account 1", "ZERO", 0, "STK"),
]


def test_rows_drop_flat_lines_and_costs():
    rows = POS.rows_from_legs(BOOK)
    assert not any(r["symbol"] == "ZERO" for r in rows)
    assert "987" not in json.dumps(rows)
    assert {r["expiry"] for r in rows if r["secType"] == "OPT"} >= {"2027-02-19"}


def test_zebra_plus_csp_is_a_multi_structure_overlap():
    n = POS.aggregate(POS.rows_from_legs(BOOK))["NVDA"]
    names = [x.split(" (")[0] for x in n["structures"]]
    assert "ZEBRA" in names and "cash-secured put" in names
    assert n["multi"] and len(n["accounts"]) == 2 and n["bias"] == "Long exposure"
    assert POS.badge(n) == "Already held: 2 accounts — long exposure · multiple structures"


def test_structure_detection():
    agg = POS.aggregate(POS.rows_from_legs(BOOK))
    assert [x.split(" (")[0] for x in agg["INSM"]["structures"]] == ["call diagonal"]
    assert len(agg["AAL"]["structures"]) == 1 and agg["AAL"]["structures"][0].startswith("covered straddle (≈ 2 short puts)")
    assert not agg["AAL"]["multi"] and agg["AAL"]["shares"] == 100
    assert [x.split(" (")[0] for x in agg["TSCO"]["structures"]] == ["cash-secured put"]
    v = POS.detect_structures([{"secType": "OPT", "right": "P", "strike": 100.0, "expiry": "2026-12-18", "qty": -1},
                               {"secType": "OPT", "right": "P", "strike": 95.0, "expiry": "2026-12-18", "qty": 1}])
    assert v == ["bull put spread"]


def test_unmapped_accounts_are_numbered_with_no_id_fragment():
    """Grok's note on #6: no part of an ID on the page. Stable: numbered by sorted ID."""
    snap = {"managed_accounts": ["U9876543", "U1000002", "U5550001", "F1112223"], "legs": [], "fills_today": []}
    a = service.Aliases.for_snapshot({"MGN": "U9876543"}, snap)
    labels = {i: a(i) for i in snap["managed_accounts"]}
    assert labels["U9876543"] == "MGN"
    assert labels == {"U9876543": "MGN", "F1112223": "Account 1", "U1000002": "Account 2", "U5550001": "Account 3"}


def test_placeholder_id_is_not_an_alias():
    a = service.Aliases({"MGN": "U0000000"}, ["U0000000"])
    assert a("U0000000") == "Account 1"


def test_held_endpoint_missing_then_ok():
    c = TestClient(app, base_url="http://localhost:8800")
    assert c.get("/api/positions/held").json()["status"] == "missing"
    st = state.get()
    st.extras["positions"] = {"captured_at": "2026-12-02T15:00:00+00:00",
                              "held": POS.aggregate(POS.rows_from_legs(BOOK))}
    body = c.get("/api/positions/held").json()
    assert body["status"] == "ok"
    assert body["tickers"]["NVDA"]["badge"].startswith("Already held: 2 accounts")


def test_equal_lots_are_call_spreads_not_zebras():
    """BUG-40: +2/-2 was named a ZEBRA plus a naked short call. Only longs in excess of the shorts above make a ZEBRA."""
    def names(*legs):
        return POS.detect_structures([{"secType": "OPT", "right": "C", "strike": k, "expiry": "2027-02-19", "qty": q}
                                      for q, k in legs])
    assert names((2, 280.0), (-2, 310.0)) == ["bull call spread"] * 2
    assert names((2, 280.0), (-1, 310.0), (-1, 320.0)) == ["bull call spread"] * 2
    assert names((2, 30.0), (-1, 35.0)) == ["ZEBRA"]
    assert names((8, 37.0), (-4, 43.0)) == ["ZEBRA"] * 4
    assert sorted(names((4, 45.0), (-3, 57.0))) == ["ZEBRA", "bull call spread", "bull call spread"]
