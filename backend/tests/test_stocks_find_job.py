"""5 Dec: Stocks tab "not loading". Find ideas is one hub job (scan, then structures) the page polls; the last
live ideas survive a hub restart; cheap Stocks reads do not queue behind heavy views."""
from __future__ import annotations

import asyncio

import pandas as pd

from trading_hub.api import stocks as API
from trading_hub.core import respcache
from trading_hub.stocks import service as SV
from trading_hub.stocks.data import FetchResult


def test_last_ideas_round_trip_drops_the_tws_reader(tmp_path):
    frames = {"NVDA": pd.DataFrame({"Close": [1.0, 2.0]})}
    box = {"scan": {"res": FetchResult(frames=frames, tws_port=lambda: None), "at": "x"},
           "structurer": {"rows": [{"ticker": "NVDA"}], "demo": False}}
    p = tmp_path / "last.pkl"
    assert SV.save_last(box, p)
    assert box["scan"]["res"].tws_port is not None      # the live copy keeps its reader
    fresh: dict = {}
    assert SV.load_last(fresh, p)
    assert fresh["restored"] is True
    assert fresh["scan"]["res"].tws_port is None
    assert fresh["scan"]["res"].frames["NVDA"]["Close"].tolist() == [1.0, 2.0]
    assert fresh["structurer"]["rows"] == [{"ticker": "NVDA"}]


def test_demo_runs_are_not_kept_and_a_full_box_is_not_overwritten(tmp_path):
    p = tmp_path / "last.pkl"
    assert not SV.save_last({"scan": {"res": None}, "structurer": {"demo": True}}, p)
    assert not p.exists()
    assert not SV.load_last({}, p)                       # nothing saved: nothing restored
    SV.save_last({"scan": {"res": None}, "structurer": {"rows": []}}, p)
    live = {"scan": {"live": True}}
    assert not SV.load_last(live, p) and live == {"scan": {"live": True}}


def test_find_job_runs_scan_then_structures_in_demo():
    API._job.clear()
    API._job.update(state="running", started=0)
    asyncio.run(API._run_find(API.FindIn(demo=True)))
    j = API.job_view()
    assert j["state"] == "done", j
    box = API._ctx()[3]
    assert box["scan"] and box["structurer"] and box["structurer"].get("demo")


def test_a_second_press_joins_the_running_job():
    API._job.clear()
    API._job.update(state="running", stage="scan", pct=0.4, started=1.0)
    j = asyncio.run(API.post_find(API.FindIn()))
    assert j["state"] == "running" and j["pct"] == 0.4      # not restarted
    API._job.clear()
    API._job.update(state="idle")


def test_job_is_never_cached_and_cheap_reads_skip_the_heavy_queue():
    assert "/api/stocks/job".startswith(respcache.NO_CACHE)
    assert "/api/stocks/held-plans" in respcache.LIGHT and "/api/stocks/ideas" in respcache.LIGHT
