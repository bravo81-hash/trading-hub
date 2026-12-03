"""C8 / D5 heads-up: event score, futures since the cash close, VX settlements, stress signals, feeds that fail loud."""
import json
import threading
from datetime import datetime, timezone

import market_fixture as mf
import pandas as pd
import pytest

from trading_hub.core import clock, db
from trading_hub.desk import heads
from trading_hub.market.store import Store

NOW = datetime(2026, 11, 25, 20, 0, tzinfo=clock.ET)  # Wednesday evening, after the close


@pytest.fixture
def st():
    return Store(db.open_db(":memory:"), threading.RLock())


def test_event_score_levels():
    t = NOW.astimezone(timezone.utc)
    soon = lambda h: heads._iso(t + pd.Timedelta(hours=h))  # noqa: E731
    feeds = {"macro": True, "earnings": True}
    assert heads.event_score(t, [], [], feeds)["level"] == "green"
    cpi = [{"date": soon(14), "kind": "CPI", "title": "CPI"}]
    r = heads.event_score(t, cpi, [], feeds)
    assert r["level"] == "red" and "CPI" in r["why"][0]
    earn = [{"when": soon(14), "weight": 6.0, "top": True, "sym": "NVDA"}]
    assert heads.event_score(t, [], earn, feeds)["level"] == "amber"
    down = heads.event_score(t, [], [], {"macro": False, "earnings": True})
    assert down["level"] == "unknown" and "macro calendar" in down["why"][0]  # a dead feed is never a calm reading


def test_futures_move_since_the_cash_close():
    close = heads.last_cash_close(NOW)
    assert close == datetime(2026, 11, 25, 16, 0, tzinfo=clock.ET)
    idx = pd.date_range(close - pd.Timedelta(minutes=30), periods=12, freq="5min")
    c = pd.Series([100.0] * 6 + [101.0] * 6, index=idx)
    m = heads.move_since(c, close)
    assert m["ref"] == 100.0 and m["chg"] == pytest.approx(1.0)
    assert heads.move_since(pd.Series(dtype=float), close)["chg"] is None


def test_vx_settlement_parse():
    csv = "Product,Symbol,Expiration Date,Price\nVX,VX/F7,2027-01-20,17.1\nVX,VX/Z6,2026-12-16,16.2\nVX,VX01/Z6,2026-12-02,15.0\n"
    rows = heads.parse_vx(csv)
    assert [r["sym"] for r in rows] == ["VX/Z6", "VX/F7"]


class R:
    def __init__(self, status=200, text="", js=None):
        self.status_code, self.text, self._js, self.content = status, text, js, b""

    def json(self):
        return self._js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_refresh_keeps_last_good_copy_and_records_why(st):
    def get(url, **kw):
        if "cboe" in url:
            return R(text="Product,Symbol,Expiration Date,Price\nVX,VX/Z6,2026-12-16,16.2\nVX,VX/F7,2027-01-20,17.1\n")
        return R(status=503)

    def post(url, **kw):
        return R(status=503)

    def download(syms):
        raise RuntimeError("no network")

    res = heads.refresh(st, NOW, get=get, post=post, download=download, daily=lambda s, p: None, holdings=lambda: ["NVDA"])
    assert "scan" in res["failed"] and "futures" in res["failed"] and "vx" not in res["failed"]
    assert heads._data(st, "vx")["spread"] == pytest.approx(0.9)
    box = json.loads(st.get_meta("heads:scan"))
    assert box["err"] and box.get("data") is None


def test_payload_with_dead_feeds_says_so(st):
    mf.load_store(st)
    p = heads.payload(st, NOW)
    assert p["score"]["level"] == "unknown"  # no earnings feed and no calendar: unknown, not green
    assert not p["feeds"]["scan"]["ok"] and p["overnight"]["futures"] == []
    assert p["stress"]["n"] is not None and p["stress"]["of"] <= 11
    assert "oil" in [s["id"] for s in p["stress"]["signals"] if s["on"] is None]  # no CL=F bars: no data, not off
    assert "heuristic" in p["validated"]


def test_gaps_now_for_the_risk_gap_view(st):
    st.set_meta("heads:futures", json.dumps({"ts": "2026-11-25T23:00:00Z", "data": {"close": "x", "rows": [
        {"sym": "ES", "index": "SPX", "chg": -0.8}, {"sym": "RTY", "index": "RUT", "chg": None}]}}))
    g = heads.gaps_now(st)
    assert g["chg"] == {"SPX": -0.8}
