"""ONE import files saved by themselves: one per account and trade date, kept 7 days, never passed off as complete."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from test_positions_service import SETTINGS, StubIB, contract, kv  # noqa: F401  (kv is a fixture)
from trading_hub import state
from trading_hub.app import app
from trading_hub.positions import import_store, service

NOW = datetime(2026, 8, 20, 18, 0, tzinfo=timezone.utc)   # Thursday 14:00 ET
client = TestClient(app, base_url="http://localhost:8800")


def fill(exec_id, strike=7300.0, when="2026-08-20 15:00:00+00:00", acct="U1111111", shares=1.0, side="BOT"):
    return NS(contract=contract(strike),
              execution=NS(acctNumber=acct, execId=exec_id, time=when, side=side, shares=shares, price=6.0, orderId=1, permId=2),
              commissionReport=NS(execId=exec_id, commission=-1.29, currency="USD"), time=None)


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "ONE imports"


@pytest.fixture
def run(kv):  # noqa: F811
    def go(fills, now=NOW, long_qty=1.0, errors=()):
        import asyncio
        res = asyncio.run(service.run_cycle(StubIB(long_qty, fills), SETTINGS, kv, None, now=now, one_path=None))
        res["ibkr_errors"] = list(errors)
        assert service.save_imports(res, SETTINGS, kv) is None
        return res
    return go


def names(folder):
    return sorted(p.name for p in folder.glob("*")) if folder.exists() else []


def test_saves_one_dated_file_without_account_ids(run, folder):
    res = run([fill("e.1.01.01")])
    assert names(folder) == ["ONE_import_MGN_20260820.csv"]
    text = (folder / "ONE_import_MGN_20260820.csv").read_text()
    raw = res["_raw"]
    assert text == service.import_csv(raw, service.Aliases.for_snapshot(SETTINGS["accounts"], raw), "MGN", "Australia/Melbourne")
    assert "U1111111" not in text


def test_no_fills_no_file(run, folder):
    run([])
    assert names(folder) == []


def test_unchanged_file_is_not_rewritten(run, folder):
    run([fill("e.1.01.01")])
    p = folder / "ONE_import_MGN_20260820.csv"
    before = p.stat().st_mtime_ns
    run([fill("e.1.01.01")], now=NOW + timedelta(seconds=30))
    assert p.stat().st_mtime_ns == before


def test_unexplained_change_renames_and_a_late_fill_restores(run, folder):
    run([fill("e.1.01.01")])
    run([fill("e.1.01.01")], long_qty=2.0)
    assert names(folder) == ["ONE_import_MGN_20260820_POSSIBLY_INCOMPLETE.csv"]
    run([fill("e.1.01.01"), fill("e.2.01.01")], long_qty=2.0)
    assert names(folder) == ["ONE_import_MGN_20260820.csv"]


def test_failed_ibkr_request_does_not_downgrade_a_checked_file(run, folder):
    run([fill("e.1.01.01")])
    run([fill("e.1.01.01")], long_qty=2.0, errors=["reqPositions failed: timeout"])
    assert names(folder) == ["ONE_import_MGN_20260820.csv"]


def test_yesterday_stays_as_checked_when_the_hub_saw_all_of_it(run, folder):
    run([fill("e.1.01.01")])
    run([fill("e.1.01.01")], now=NOW + timedelta(days=1))
    assert names(folder) == ["ONE_import_MGN_20260820.csv"]


def test_fills_after_the_last_look_are_recovered_next_day(run, folder):
    run([fill("e.1.01.01")])
    late = fill("e.2.01.01", 7400.0, "2026-08-20 20:10:00+00:00", side="SLD")
    run([fill("e.1.01.01"), late], now=NOW + timedelta(days=1))
    assert names(folder) == ["ONE_import_MGN_20260820_NOT_CHECKED.csv"]
    assert len((folder / names(folder)[0]).read_text().splitlines()) == 3


def test_saved_fills_tws_no_longer_reports_are_kept(run, folder):
    run([fill("e.1.01.01")])
    late = fill("e.2.01.01", 7400.0, "2026-08-20 20:10:00+00:00", side="SLD")
    run([late], now=NOW + timedelta(days=1))
    assert names(folder) == ["ONE_import_MGN_20260820_POSSIBLY_INCOMPLETE.csv"]
    assert "P07300000" in (folder / names(folder)[0]).read_text()


def test_missed_day_with_unallocated_master_order_is_possibly_incomplete(run, folder):
    run([fill("e.1.01.01", acct="F9999999", shares=2.0), fill("e.1.01.02", acct="U1111111", shares=1.0)],
        now=NOW + timedelta(days=1))
    assert names(folder) and all(n.endswith("20260820_POSSIBLY_INCOMPLETE.csv") for n in names(folder))


def test_prunes_only_its_own_old_files(run, folder):
    folder.mkdir()
    for n in ("ONE_import_MGN_20260812.csv", "ONE_import_MGN_20260813.csv", "notes_20200101.csv", "ONE_import_MGN_20200101 (1).csv"):
        (folder / n).write_text("x")
    run([])
    assert names(folder) == ["ONE_import_MGN_20200101 (1).csv", "ONE_import_MGN_20260813.csv", "notes_20200101.csv"]


def test_a_locked_file_is_reported_not_raised(run, kv, monkeypatch):  # noqa: F811
    res = run([])
    res["import_files"] = [{"account": "MGN", "trade_date": "2026-08-20", "rows": 1, "status": "COMPLETE"}]
    def locked(*a):
        raise PermissionError("in use")
    monkeypatch.setattr(import_store.os, "replace", locked)
    assert "PermissionError" in service.save_imports(res, SETTINGS, kv)


def test_empty_setting_turns_it_off():
    assert service.config({"positions": {"one_import_dir": ""}})["one_import_dir"] is None


def test_api_lists_and_serves_saved_files_before_the_first_cycle(run, folder):
    run([fill("e.1.01.01")])
    body = client.get("/api/positions").json()
    assert body["result"] is None and state.get().extras.get("positions") is None
    [f] = body["saved_imports"]["files"]
    assert (f["account"], f["trade_date"], f["status"], f["rows"]) == ("MGN", "2026-08-20", "COMPLETE", 1)
    r = client.get(f"/api/positions/saved/{f['name']}")
    assert r.status_code == 200 and r.text.startswith("DateTime,Buy/Sell")
    for bad in ("settings.local.yaml", "..%5Csettings.local.yaml", "ONE_import_MGN_20260101.csv"):
        assert client.get(f"/api/positions/saved/{bad}").status_code == 404
