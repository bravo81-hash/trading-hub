"""BUG-8: a VIX-condition input that hasn't loaded must read as unknown, never "not active" (which let the
size call say "Full size" on missing data). Covers HYG, VVIX, VIX9D, RVX, SMA200 and a missing bucket dd5."""
import market_fixture as mf
import numpy as np
import pandas as pd
import pytest

from trading_hub.core import db
from trading_hub.market import vix_readiness as vr
from trading_hub.market.store import Store

NOW = pd.Timestamp("2026-11-30 12:00", tz="America/New_York").to_pydatetime()
ALL_IDS = [c[0] for c in vr.CONDITIONS]


@pytest.fixture
def store():
    s = Store(db.open_db(":memory:"))
    mf.load_store(s)
    return s


def rows_by_id(v):
    return {r["id"]: r for r in v["conditions"]}


def blank_last(monkeypatch, *cols):
    """Make the latest row of `cols` NaN: the data hasn't loaded yet today."""
    real = vr.frame

    def patched(store):
        df = real(store).copy()
        for c in cols:
            df.loc[df.index[-1], c] = np.nan
        return df
    monkeypatch.setattr(vr, "frame", patched)


def test_all_inputs_present_nothing_unknown(store):
    v = vr.vixcond_now(store, NOW)
    assert v["unknown"] == []
    assert all(isinstance(r["active"], bool) for r in v["conditions"])
    assert not v["size"].startswith("Unknown") and not any("why" in r for r in v["conditions"])


@pytest.mark.parametrize("col, ids", [
    ("hyg_r", ["hyg_crash"]),
    ("vvix", ["vvix_calm"]),
    ("v9d", ["front_inv"]),
    ("rvx_spread", ["rvx_narrow", "rvx_wide"]),
    ("sma200", ["below200"]),
])
def test_missing_input_is_none_not_false(store, monkeypatch, col, ids):
    blank_last(monkeypatch, col)
    v = vr.vixcond_now(store, NOW)
    rows = rows_by_id(v)
    for i in ids:
        assert rows[i]["active"] is None, i
        assert "can't check yet" in rows[i]["why"]
    others = [i for i in ALL_IDS if i not in ids]
    assert all(rows[i]["active"] is not None for i in others)


@pytest.mark.parametrize("col, cid, kind", [
    ("hyg_r", "hyg_crash", "sitout"), ("vvix", "vvix_calm", "caution"), ("v9d", "front_inv", "caution"),
    ("rvx_spread", "rvx_narrow", "caution"), ("sma200", "below200", "caution"),
])
def test_missing_sitout_or_caution_input_is_never_full_size(store, monkeypatch, col, cid, kind):
    blank_last(monkeypatch, col)
    v = vr.vixcond_now(store, NOW)
    assert cid in v["unknown"] and v["size"].startswith("Unknown: ")
    assert v["size"] != "Full size" and "can't be checked" in v["size"]
    assert v["size_why"].startswith("missing: ")


def test_missing_take_condition_only_does_not_block_sizing(monkeypatch):
    rows = [{"id": "rvx_wide", "kind": "take", "active": None}, {"id": "x", "kind": "caution", "active": False}]
    bucket = {"range": "15–20", "stats": {"dd5": 10.0}}
    assert vr.size_call(rows, bucket)[0] == "Full size"


def test_missing_whole_series_in_store(store):
    store.write("DELETE FROM bars_daily WHERE symbol LIKE 'HYG%'")
    store.write("DELETE FROM index_daily WHERE symbol IN ('VVIX','RVX')")
    v = vr.vixcond_now(store, NOW)
    rows = rows_by_id(v)
    for i in ("hyg_crash", "vvix_calm", "rvx_narrow", "rvx_wide"):
        assert rows[i]["active"] is None
    assert v["size"] == "Unknown: 3 condition(s) can't be checked"  # hyg_crash, vvix_calm, rvx_narrow (rvx_wide is a take)
    assert v["prefer"] is None


def test_active_sitout_still_stands_aside_with_other_inputs_missing():
    rows = [{"id": "vix40", "kind": "sitout", "active": True, "label": "a"}, {"id": "hyg_crash", "kind": "sitout", "active": None, "label": "b"}]
    size, why, unknown = vr.size_call(rows, {"range": "40+", "stats": {"dd5": 5.0}})
    assert size == "Stand aside" and unknown == ["hyg_crash"]


def test_bucket_without_dd5_is_unknown_not_zero():
    rows = [{"id": "a", "kind": "caution", "active": False, "label": "a"}]
    for stats in (None, {"n": 3}, {"dd5": None}):
        bucket = {"range": "15–20", "stats": stats}
        size, why, unknown = vr.size_call(rows, bucket)
        assert size == "Unknown: 1 condition(s) can't be checked" and unknown == ["bucket"], stats
        assert "15–20" in why and "no history" in bucket["why"]
    assert vr.size_call(rows, {"range": "15–20", "stats": {"dd5": 0.0}})[0] == "Full size"  # a real 0% is a real answer
    assert vr.size_call(rows, {"range": "25–30", "stats": {"dd5": 31.0}})[0] == "Half size"


def test_vixcond_now_surfaces_missing_bucket(store, monkeypatch):
    real = vr.history_stats

    def no_bucket(df, store=None, today=None):
        hs = real(df, store, today)
        hs = {**hs, "bucket": {k: None for k in hs["bucket"]}}
        return hs
    monkeypatch.setattr(vr, "history_stats", no_bucket)
    v = vr.vixcond_now(store, NOW)
    assert v["unknown"] == ["bucket"] and v["size"].startswith("Unknown: ")
    assert v["bucket"]["stats"] is None and "no history" in v["bucket"]["why"]


def test_readiness_never_full_size_on_missing_input(store, monkeypatch):
    blank_last(monkeypatch, "hyg_r")
    r = vr.readiness_now(store, NOW)
    assert r["size"].startswith("Unknown: ") and r["unknown"] == ["hyg_crash"]
    assert all(s["size"].startswith("Unknown: ") or s["size"] == "Stand aside" for s in r["strategies"])


def test_present_masks_cover_every_condition(store):
    df = vr.frame(store)
    assert set(vr.present(df)) == set(vr.masks(df)) == set(ALL_IDS) == set(vr.NEEDS)


def test_warnings_on_empty_db_is_missing_not_keyerror():
    empty = Store(db.open_db(":memory:"))
    assert vr.warnings_frame(empty).empty
    with pytest.raises(LookupError):
        vr.warnings_now(empty)


def test_rerecord_with_fewer_tenors_drops_old_tenor_rows():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from trading_hub.market import surface
    s = Store(db.open_db(":memory:"))
    t = datetime(2026, 11, 27, 15, 40, tzinfo=ZoneInfo("America/New_York"))
    rows = mf.chain()
    surface.fit_rows(rows, 6000.0)
    surface.save_snapshot(s, "SPX", 6000.0, rows, now=t)
    before = {r["tenor"] for r in s.query("SELECT tenor FROM tenor_daily WHERE symbol='SPX'")}
    few = [r for r in rows if r["dte"] <= 35]
    surface.save_snapshot(s, "SPX", 6000.0, few, now=t)
    after = {r["tenor"] for r in s.query("SELECT tenor FROM tenor_daily WHERE symbol='SPX'")}
    assert after and after < before


# ------------------------------------------------------------------ Codex on #7 (Claude takeover)
def test_yahoo_index_bars_fill_index_daily_and_repair_finished_sessions(monkeypatch):
    import sqlite3
    import threading

    from trading_hub.core import db
    from trading_hub.market import service
    from trading_hub.market.store import Store
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    s = Store(con, threading.RLock())
    s.put_index([("SPX", "2026-11-30", 6000.0)])  # a 15:50 ET snapshot stored as the close (11 Dec audit)
    rows = [("^GSPC", "2026-11-30", 1, 1, 1, 5990.0, 1), ("^GSPC", "2026-12-01", 1, 1, 1, 6010.0, 1),
            ("^RUT", "2026-12-01", 1, 1, 1, float("nan"), 1), ("SPY", "2026-12-01", 1, 1, 1, 600.0, 1)]
    monkeypatch.setattr(service.yfinance_src, "fetch_bars", lambda *a, **k: rows)
    assert service.refresh_yahoo(s) == 4
    assert s.series("SPX").to_dict() == {"2026-11-30": 5990.0, "2026-12-01": 6010.0}  # the settled close wins
    assert s.series("RUT").empty


def test_recorder_retries_only_the_missing_symbol():
    import asyncio
    import sqlite3
    import threading
    from datetime import datetime

    from trading_hub.core import db
    from trading_hub.core.clock import ET
    from trading_hub.market import surface
    from trading_hub.market.store import Store
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    s = Store(con, threading.RLock())
    now = datetime(2026, 12, 1, 15, 45, tzinfo=ET)
    s.write("INSERT INTO snaps (symbol, ts, date, spot, n_quotes, note) VALUES ('SPX', ?, '2026-12-01', 6000, 10, 'x')", (now.isoformat(),))
    assert surface.missing_today(s, now) == ["RUT"] and surface.record_due(s, now)

    class Chain:
        asked = []

        async def index_spot_and_params(self, sym, exch):
            Chain.asked.append(sym)
            raise RuntimeError("down")
    res = asyncio.run(surface.record_all(s, Chain(), now, only=surface.missing_today(s, now)))
    assert Chain.asked == ["RUT"] and "error" in res["RUT"] and "SPX" not in res


def test_recorder_rejects_a_chain_with_no_usable_quotes():
    import asyncio
    import sqlite3
    import threading
    from datetime import datetime

    from trading_hub.core import db
    from trading_hub.core.clock import ET
    from trading_hub.market import surface
    from trading_hub.market.store import Store
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    s = Store(con, threading.RLock())
    now = datetime(2026, 12, 1, 15, 45, tzinfo=ET)

    class Chain:
        async def index_spot_and_params(self, sym, exch):
            cls = surface.SYMBOLS[sym]["trading_class"]
            return 6000.0, [{"trading_class": cls, "expirations": ["20261218", "20270115"], "strikes": [5900.0, 6000.0, 6100.0]}]

        async def quotes(self, sym, grid):  # contracts qualified, but no bid/ask came back
            return [{"expiry": e, "strike": k, "right": r, "bid": None, "ask": None, "mid": None, "ib_iv": None} for e, k, r, _ in grid]

        def unlisted(self, sym, grid):
            return []
    res = asyncio.run(surface.record_all(s, Chain(), now, only=["SPX"]))
    assert "no usable quotes" in res["SPX"]["error"]
    assert "SPX" in surface.missing_today(s, now)  # nothing saved: the loop retries it


def test_recorder_rejects_a_chain_with_too_few_ivs_for_any_expiry(monkeypatch):
    import asyncio
    import sqlite3
    import threading
    from datetime import datetime

    from trading_hub.core import db
    from trading_hub.core.clock import ET
    from trading_hub.market import surface
    from trading_hub.market.store import Store
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    s = Store(con, threading.RLock())
    now = datetime(2026, 12, 1, 15, 45, tzinfo=ET)

    class Chain:
        async def index_spot_and_params(self, sym, exch):
            return 6000.0, [{"trading_class": "SPXW", "expirations": ["20261218"], "strikes": [5900.0, 6000.0, 6100.0]}]

        async def quotes(self, sym, grid):
            return [{"expiry": e, "strike": k, "right": r, "bid": 1.0, "ask": 1.2, "mid": 1.1, "ib_iv": None} for e, k, r, _ in grid]

        def unlisted(self, sym, grid):
            return []

    def one_iv(rows, spot):  # only one contract ends up with an IV
        for i, r in enumerate(rows):
            r.update(iv=0.2 if i == 0 else None, delta=None, fwd=spot)
    monkeypatch.setattr(surface, "fit_rows", one_iv)
    res = asyncio.run(surface.record_all(s, Chain(), now, only=["SPX"]))
    assert "enough quotes" in res["SPX"]["error"] and "SPX" in surface.missing_today(s, now)


def test_partial_yahoo_batch_keeps_the_source_failed(monkeypatch):
    import sqlite3
    import threading

    import pandas as pd

    from trading_hub.core import db, freshness
    from trading_hub.market import service
    from trading_hub.market.store import Store
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    s, fresh = Store(con, threading.RLock()), freshness.Registry(con)
    idx = pd.date_range("2026-11-30", periods=2)
    good = pd.DataFrame({"Open": [1.0, 1.0], "High": [1.0, 1.0], "Low": [1.0, 1.0], "Close": [1.0, 2.0], "Volume": [1, 1]}, index=idx)
    nan = good.assign(Close=float("nan"))

    def dl(symbols, period):
        return pd.concat({t: (nan if t == "HYG" else good) for t in symbols}, axis=1)
    out = service.refresh_all(s, fresh, get=lambda *a, **k: (_ for _ in ()).throw(ConnectionError()), download=dl, breadth=False)
    assert "HYG" in out["history"]["missing"] and fresh.status("yahoo")["state"] == "failed"


def test_regime_is_not_called_without_every_index():
    from trading_hub.market import regime
    idx = pd.date_range("2025-01-01", periods=260)
    c = [100.0 + i for i in range(260)]
    up = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": [1.0] * 260}, index=idx)
    vix = pd.DataFrame({"Close": [15.0] * 260}, index=idx)
    r = regime.regime_summary({"SPY": up, "QQQ": up, "^VIX": vix}, {}, [])
    assert r["label"] == "Incomplete" and "IWM" in r["lean"]


def test_fill_index_repairs_a_stale_snapshot_and_skips_todays_partial_bar():
    """11 Dec 2026: SPX 9 Dec was stored from a 15:50 ET pull (7208.17); the next pull carries the official close
    (7258.07) and must replace it. Today's bar during the session is still forming: not stored until the close."""
    import sqlite3
    import threading
    from datetime import datetime

    from trading_hub.core import db
    from trading_hub.core.clock import ET
    from trading_hub.market.store import Store
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    s = Store(con, threading.RLock())
    s.put_index([("SPX", "2026-12-09", 7208.17)])
    mid = datetime(2026, 12, 10, 14, 0, tzinfo=ET)
    assert s.fill_index([("SPX", "2026-12-09", 7258.07), ("SPX", "2026-12-10", 7100.0)], now=mid) == 1
    assert s.series("SPX").to_dict() == {"2026-12-09": 7258.07}
    after = datetime(2026, 12, 10, 16, 10, tzinfo=ET)
    assert s.fill_index([("SPX", "2026-12-10", 7120.5)], now=after) == 1
    assert s.series("SPX").to_dict()["2026-12-10"] == 7120.5
