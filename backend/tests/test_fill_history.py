"""Fills of the last days, kept so a trade made while the hub was off can still be matched to its idea (I6)."""
from datetime import timedelta

from test_import_store import fill, kv, run  # noqa: F401
from test_positions_service import NOW

from trading_hub.positions import fill_history


def _times(res):
    return [(f["account"], f["time"][:10], f["shares"]) for f in res["_fills_earlier"]]


def test_a_day_the_hub_was_off_comes_from_tws_and_is_kept(run, kv):  # noqa: F811
    res = run([fill("e.1.01.01")], now=NOW + timedelta(days=1))      # TWS still lists yesterday's fill
    assert _times(res) == [("MGN", "2026-08-20", 1.0)] and "execId" not in res["_fills_earlier"][0]
    again = run([], now=NOW + timedelta(days=1, minutes=5))          # and later it doesn't
    assert _times(again) == _times(res)
    assert "U1111111" not in str(kv.get(fill_history.KEY))


def test_a_day_the_hub_saw_is_kept_as_it_saw_it(run):  # noqa: F811
    run([fill("e.1.01.01")])
    res = run([fill("e.1.01.01")], now=NOW + timedelta(days=1))
    assert _times(res) == [("MGN", "2026-08-20", 1.0)]


def test_a_shorter_list_never_replaces_a_longer_one_and_old_days_go(run, kv):  # noqa: F811
    run([fill("e.1.01.01"), fill("e.2.01.01")], long_qty=2.0)
    late = fill("e.3.01.01", when=str(NOW + timedelta(hours=1)))
    res = run([late], now=NOW + timedelta(days=1))
    assert len(res["_fills_earlier"]) == 2
    res = run([], now=NOW + timedelta(days=fill_history.KEEP_DAYS + 1))
    assert res["_fills_earlier"] == [] and list(kv.get(fill_history.KEY)) == []


def test_a_correction_counts_once_and_a_busted_fill_not_at_all(run):  # noqa: F811
    fixed = fill("e.1.01.02")
    fixed.execution.price = 9.0
    res = run([fill("e.1.01.01"), fixed, fill("e.2.01.01"), fill("e.2.01.02", shares=0.0)], now=NOW + timedelta(days=1))
    assert [f["price"] for f in res["_fills_earlier"]] == [9.0]
