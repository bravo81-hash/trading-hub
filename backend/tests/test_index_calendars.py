"""F7 calendar scanner and H4 gates (index/calendars.py) on a recorded surface."""
import math
from datetime import date, datetime, timedelta

import numpy as np

from trading_hub.core import clock, db
from trading_hub.index import calendars as cal
from trading_hub.market.store import Store
from trading_hub.market.surface import save_snapshot

NOW = datetime(2026, 12, 2, 15, 40, tzinfo=clock.ET)
EXPS = {"20261218": 16, "20261224": 22, "20261231": 29, "20270115": 44}


def rows(F=6000.0):
    out = []
    for e, d in EXPS.items():
        T = d / 365
        for k in np.arange(5400.0, 6501.0, 25.0):
            m = math.log(k / F)
            iv = 0.14 + 0.0004 * d - 0.3 * m
            from trading_hub.review.backtest import put_price
            p = float(put_price(F, k, T, iv))
            for r in ("P", "C"):
                mid = p if r == "P" else p + F - k
                out.append({"expiry": e, "dte": d, "strike": float(k), "right": r, "bid": mid * 0.99, "ask": mid * 1.01,
                            "mid": mid, "iv": iv, "delta": -0.5 if r == "P" else 0.5, "fwd": F})
    return out


def store(vix=15.0, vix3m=18.0, up=True):
    s = Store(db.open_db(":memory:"))
    save_snapshot(s, "SPX", 6000.0, rows(), now=NOW)
    days = [(date(2026, 12, 1) - timedelta(days=i)).isoformat() for i in range(40)][::-1]
    s.put_index([(n, d, v) for d in days for n, v in (("VIX9D", vix - 1), ("VIX", vix), ("VIX3M", vix3m), ("VIX6M", 19.0), ("VIX1Y", 20.0))])
    s.put_index([("SPX", d, 5000 + (i if up else -i) * 10) for i, d in enumerate(days)])
    return s


def test_scan_pairs_and_spx_gates():
    out = cal.calendar_scan(store(), "SPX", now=NOW)
    assert "error" not in out and out["pairs"]
    p = out["pairs"][0]
    assert p["front"] == "20261218" and p["contango"] > 0 and p["fwd_vol"] > p["front_iv"]
    assert p["debit"] is not None and p["strike"] == 6000.0
    names = [g["name"] for g in out["gates"]]
    assert names == ["TimeEdge", "Triple Calendar"]
    te = out["gates"][0]
    assert [c["ok"] for c in te["checks"][:4]] == [True, True, True, True]  # contango, no backwardation, 0.90, trend
    rel = next(c for c in te["checks"] if c["label"].startswith("No CPI"))
    assert rel["ok"] is False and "payrolls" in rel["value"] and te["pass"] is False  # payrolls on Fri 4 Dec (known schedule)


def test_unknown_input_is_never_a_pass():
    checks = [cal._check("a", True, ""), cal._check("b", None, "")]
    assert cal._all(checks) is None and cal._all(checks + [cal._check("c", False, "")]) is False


def test_backwardation_and_downtrend_fail():
    g = cal.calendar_scan(store(vix=22.0, vix3m=20.0, up=False), "SPX", now=NOW)["gates"][0]
    assert g["pass"] is False
    assert [c["ok"] for c in g["checks"][1:4]] == [False, False, False]


def test_rut_timezone_and_missing_surface():
    assert "error" in cal.calendar_scan(Store(db.open_db(":memory:")), "RUT", now=NOW)


def test_pair_detail_and_curve():
    s = store()
    d = cal.pair_detail(s, "SPX", "20261218", "20261231")
    assert d["strike"] == 6000.0 and d["strikes"] and d["actual"][0]["v"] > 0
    c = cal.calendar_curve(s, "SPX", "20261218", "20261231")
    assert c["debit"] > 0 and not c["modelled"] and len(c["S"]) == 161 and len(c["stops"]) == 2
    assert "error" in cal.calendar_curve(s, "SPX", "20261218", "20300101")


def test_entry_day_note():
    note = cal._entry_note({"Monday": {"n": 3, "pnl": 500, "win_rate": 2 / 3}, "Friday": {"n": 2, "pnl": -300, "win_rate": 0.5}})
    assert "best Monday" in note and "worst Friday 2 trades −$300" in note
