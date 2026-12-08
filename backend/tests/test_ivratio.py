"""8 Dec 2026: front/back IV ratio for held time spreads."""
import sqlite3
import threading

import pytest

from trading_hub.core import db
from trading_hub.market.store import Store
from trading_hub.risk import ivratio


@pytest.fixture
def store():
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    return Store(con, threading.RLock())


def snap(store, day, rows, sym="SPX"):
    sid = store.write("INSERT INTO snaps (symbol, ts, date, spot, n_quotes, note) VALUES (?,?,?,?,?,?)",
                      (sym, f"{day}T19:40:00+00:00", day, 6000, len(rows), "t"))
    store.write("INSERT INTO quotes (snap_id, expiry, dte, strike, right, iv) VALUES (?,?,?,?,?,?)",
                [(sid, e, 0, k, r, iv) for e, k, r, iv in rows], many=True)


def cal(front_iv=0.16, back_iv=0.18, opened="2026-12-01"):
    return {"id": "t1", "name": "SPX put cal", "account": "MGN", "underlying": "SPX", "opened": opened, "legs": [
        {"qty": -1, "strike": 6000, "right": "P", "expiry": "2026-12-18", "mark": {"iv": front_iv}},
        {"qty": 1, "strike": 6000, "right": "P", "expiry": "2027-01-15", "mark": {"iv": back_iv}}]}


def grid(f, b):
    return [("20261218", k, "P", f) for k in (5950, 6050)] + [("20270115", k, "P", b) for k in (5950, 6050)]


def test_not_a_time_spread():
    fly = {"legs": [{"qty": 1, "strike": 5900, "right": "P", "expiry": "2026-12-18"},
                    {"qty": -2, "strike": 6000, "right": "P", "expiry": "2026-12-18"},
                    {"qty": 1, "strike": 6100, "right": "P", "expiry": "2026-12-18"}]}
    assert ivratio.split(fly) is None


def test_ratio_falling_helps_a_long_calendar(store):
    snap(store, "2026-12-01", grid(0.18, 0.18))     # entry: ratio 1.00
    snap(store, "2026-12-04", grid(0.17, 0.18))
    r = ivratio.read(cal(0.16, 0.18), store, "2026-12-08")
    assert r["kind"] == "long" and r["entry"]["ratio"] == 1.0 and len(r["points"]) == 2
    assert r["now"]["live"] and r["now"]["ratio"] == pytest.approx(16 / 18, abs=1e-4)
    assert r["state"] == "helping" and r["change"] < 0


def test_ratio_rising_hurts_even_when_both_ivs_rise(store):
    snap(store, "2026-12-01", grid(0.16, 0.18))
    r = ivratio.read(cal(0.24, 0.20), store, "2026-12-08")   # both up, front much more
    assert r["state"] == "hurting"


def test_reverse_calendar_flips_the_reading(store):
    snap(store, "2026-12-01", grid(0.18, 0.18))
    t = cal(0.16, 0.18)
    for lg in t["legs"]:
        lg["qty"] = -lg["qty"]
    r = ivratio.read(t, store, "2026-12-08")
    assert r["kind"] == "short" and r["state"] == "hurting"


def test_skipped_expiry_is_variance_interpolated(store):
    rows = [("20261211", k, "P", 0.16) for k in (5950, 6050)] + [("20261224", k, "P", 0.20) for k in (5950, 6050)] \
        + [("20270115", k, "P", 0.18) for k in (5950, 6050)]
    snap(store, "2026-12-04", rows)
    pts, skipped = ivratio.history(store, "SPX", ivratio.split(cal()), "2026-12-01")
    assert skipped == 0 and 16 < pts[0]["front"] < 20


def test_missing_history_is_missing_not_flat(store):
    r = ivratio.read({**cal(), "underlying": "AAPL"}, store, "2026-12-08")
    assert r["points"] == [] and r["state"] is None and "SPX and RUT only" in r["why"]
    t = cal()
    t["legs"][0]["mark"] = {"iv": None}
    snap(store, "2026-12-01", grid(0.18, 0.18))
    r = ivratio.read(t, store, "2026-12-08")
    assert r["now"]["live"] is False and r["state"] == "flat"   # no live mark: the last recorded day stands in


def test_strikes_outside_the_recorded_grid_skip_the_day(store):
    snap(store, "2026-12-01", [("20261218", 5000, "P", 0.2), ("20261218", 5100, "P", 0.2),
                               ("20270115", 5000, "P", 0.2), ("20270115", 5100, "P", 0.2)])
    pts, skipped = ivratio.history(store, "SPX", ivratio.split(cal()), "2026-12-01")
    assert pts == [] and skipped == 1
