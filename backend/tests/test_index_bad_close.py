"""Bad index prints (Grok's 6 Dec audit): flagged in index_suspect, kept in index_daily, left out of series()."""
import sqlite3

from trading_hub.core import db
from trading_hub.market.store import Store, find_bad_closes


def _store():
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    return Store(con)


def test_spike_that_reverts_is_flagged_and_kept():
    st = _store()
    st.put_index([("SPX", "2026-12-01", 6800.0), ("SPX", "2026-12-02", 68.0), ("SPX", "2026-12-03", 6810.0)])
    assert [s["date"] for s in st.suspects()] == ["2026-12-02"]
    assert st.query("SELECT close FROM index_daily WHERE symbol='SPX' AND date='2026-12-02'")[0]["close"] == 68.0
    assert list(st.series("SPX").index) == ["2026-12-01", "2026-12-03"]


def test_latest_day_jump_is_flagged_until_next_day_confirms_a_level_shift():
    rows = [("d1", 100.0), ("d2", 140.0)]
    assert [b["date"] for b in find_bad_closes(rows)] == ["d2"]
    # if the next close stays at the new level, it was a real move: nothing flagged
    assert find_bad_closes(rows + [("d3", 141.0)]) == []


def test_normal_moves_vol_indices_and_breadth_are_not_checked():
    st = _store()
    st.put_index([("SPX", "d1", 100.0), ("SPX", "d2", 80.0), ("SPX", "d3", 79.0)])  # -20%: a crash day, not a bad print
    st.put_index([("VIX", "d1", 15.0), ("VIX", "d2", 37.0), ("VIX", "d3", 17.0)])  # VIX can do this
    assert st.suspects() == []


def test_zero_or_negative_close_is_flagged_and_flags_refresh_when_corrected():
    st = _store()
    st.put_index([("RUT", "d1", 2400.0), ("RUT", "d2", 0.0), ("RUT", "d3", 2410.0)])
    assert [s["date"] for s in st.suspects()] == ["d2"]
    st.put_index([("RUT", "d2", 2405.0)])  # a corrected close replaces it: the flag goes away
    assert st.suspects() == []


def test_shell_shows_an_unconfirmed_newest_day_jump(monkeypatch):
    from fastapi.testclient import TestClient

    from trading_hub import state
    from trading_hub.app import app

    st = state.get()
    s = Store(st.con, st.lock)
    s.put_index([("XSP", "2026-12-03", 680.0), ("XSP", "2026-12-04", 500.0)])  # -26.5%, nothing after it yet
    body = TestClient(app, base_url="http://localhost:8800").get("/api/shell").json()
    u = [x for x in body["unconfirmed_closes"] if x["symbol"] == "XSP"]
    assert u and u[0]["date"] == "2026-12-04" and u[0]["change_pct"] == -26.47
    s.put_index([("XSP", "2026-12-05", 505.0)])  # the next close stays down: a real move, no longer flagged
    body = TestClient(app, base_url="http://localhost:8800").get("/api/shell").json()
    assert not [x for x in body["unconfirmed_closes"] if x["symbol"] == "XSP"]
