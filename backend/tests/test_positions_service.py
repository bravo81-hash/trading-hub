"""C1 service and API: one cycle against a stubbed read-only TWS and a synthetic ONE report."""
import asyncio
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import db, security
from trading_hub.positions import flex_export, naming_check, one_reader, service, settlement

ONE_CSV = str(Path(__file__).parent / "fixtures" / "positions" / "ONESummaryReport_synthetic.csv")
NOW = datetime(2026, 8, 20, 18, 0, tzinfo=timezone.utc)
SETTINGS = {
    "accounts": {"MGN": "U1111111", "SMSF": "U2222222"},
    "positions": {"one_accounts": {"TESTGRP": "MGN"}, "flex_timezone": "Australia/Melbourne"},
}


def contract(strike, right="P", expiry="20260904"):
    return NS(conId=int(strike), secType="OPT", symbol="SPX", tradingClass="SPXW",
              lastTradeDateOrContractMonth=expiry, strike=strike, right=right, multiplier="100",
              localSymbol="", currency="USD", exchange="SMART", primaryExchange="")


class StubIB:
    """Only the read calls the cycle uses. No order method exists on it."""

    def __init__(self, long_qty=1.0, fills=()):
        self.long_qty, self._fills = long_qty, list(fills)

    def managedAccounts(self):
        return ["U1111111"]

    async def reqPositionsAsync(self):
        return [NS(account="U1111111", contract=contract(7400.0), position=-1.0, avgCost=1000.0),
                NS(account="U1111111", contract=contract(7300.0), position=self.long_qty, avgCost=600.0)]

    async def reqExecutionsAsync(self):
        return self._fills

    def fills(self):
        return []


def fill(exec_id, side, shares, strike, commission=-1.29):
    return NS(contract=contract(strike),
              execution=NS(acctNumber="U1111111", execId=exec_id, time="2026-08-20 15:00:00+00:00",
                           side=side, shares=shares, price=6.0, orderId=1, permId=2),
              commissionReport=NS(execId=exec_id if commission is not None else "",
                                  commission=commission if commission is not None else 0.0, currency="USD"),
              time=None)


@pytest.fixture
def kv(tmp_path):
    con = db.open_db(tmp_path / "t.db")
    yield service.Kv(con, threading.RLock())
    con.close()


def cycle(ib, kv, path=ONE_CSV):
    return asyncio.run(service.run_cycle(ib, SETTINGS, kv, None, now=NOW, one_path=path))


def test_matching_book_reconciles_and_never_leaks_account_ids(kv):
    res = cycle(StubIB(), kv)
    finds = res["recon"]["accounts"]["MGN"]
    assert {f["status"] for f in finds} == {"MATCH"}
    assert not any(f["actionable"] for f in finds)
    text = repr(service.public(res))
    assert "U1111111" not in text and "U2222222" not in text
    assert res["one"]["file"] == "ONESummaryReport_synthetic.csv"


def test_qty_mismatch_is_actionable(kv):
    res = cycle(StubIB(long_qty=2.0), kv)
    bad = [f for f in res["recon"]["accounts"]["MGN"] if f["status"] == "QTY_MISMATCH"]
    assert len(bad) == 1 and bad[0]["actionable"]


def test_missing_one_report_is_missing_not_clean(kv):
    settings = {**SETTINGS, "positions": {**SETTINGS["positions"], "one_export_dirs": ["/nonexistent"]}}
    res = asyncio.run(service.run_cycle(StubIB(), settings, kv, None, now=NOW))
    assert res["recon"] is None
    assert "No ONE" in res["one_error"]
    assert res["legs"]  # the IBKR side is still shown


def test_unexplained_position_change_marks_import_file_incomplete(kv):
    # first cycle: the long leg was bought today, fill present -> complete
    cycle(StubIB(fills=[fill("e.1.01.01", "BOT", 1.0, 7300.0)]), kv)
    # second cycle: one more long appears with no fill to explain it
    res = cycle(StubIB(long_qty=2.0, fills=[fill("e.1.01.01", "BOT", 1.0, 7300.0)]), kv)
    [f] = [x for x in res["import_files"] if x["account"] == "MGN"]
    assert f["status"] == flex_export.POSSIBLY_INCOMPLETE
    assert f["file_name"].endswith("_POSSIBLY_INCOMPLETE.csv")


def test_naming_check_reads_the_one_group_alias():
    legs = one_reader.read_summary_report(ONE_CSV, as_of=NOW.date())
    [row] = naming_check.report(legs, {"TESTGRP": "MGN"})
    assert row["account"] == "MGN"
    assert row["current"] == "MGN.SPX.TE.0904 - 1 LOT"


def test_settlement_basis_and_cash():
    assert settlement.settlement_basis("SPX") == "open"
    assert settlement.is_cash_settled("SPXW") and not settlement.is_cash_settled("IWM")


# ----------------------------------------------------------------------- API
client = TestClient(app, base_url="http://localhost:8800")


def test_get_is_missing_before_the_first_cycle():
    body = client.get("/api/positions").json()
    assert body["status"] == "missing" and body["result"] is None


def test_check_needs_the_token():
    assert client.post("/api/positions/check").status_code == 403


def test_check_without_tws_is_503():
    r = client.post("/api/positions/check", headers={"X-Hub-Token": security.TOKEN})
    assert r.status_code == 503


def test_import_file_served_and_refused_when_stale(monkeypatch, kv):
    st = state.get()
    st.settings = {**st.settings, **SETTINGS}
    res = cycle(StubIB(fills=[fill("e.1.01.01", "BOT", 1.0, 7300.0)]), kv)
    st.extras["positions"] = res
    # captured at NOW (Aug 2026): far older than 10 minutes -> refused
    assert client.get("/api/positions/import/MGN.csv", headers={"X-Hub-Token": security.TOKEN}).status_code == 409
    res["_raw"]["captured_at"] = datetime.now(timezone.utc).isoformat()
    r = client.get("/api/positions/import/MGN.csv", headers={"X-Hub-Token": security.TOKEN})
    assert r.status_code == 200
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("DateTime,Buy/Sell")
    assert "SPXW  260904P07300000" in lines[1]
    assert 'ONE_import_MGN_20260820.csv' in r.headers["content-disposition"]
    assert client.get("/api/positions/import/SMSF.csv", headers={"X-Hub-Token": security.TOKEN}).status_code == 404


def test_empty_commission_report_is_pending_not_zero(kv):
    """BUG-15: before IBKR's report, ib_async shows commission 0.0 with no execId."""
    res = cycle(StubIB(fills=[fill("e.1.01.01", "BOT", 1.0, 7300.0, commission=None)]), kv)
    assert res["fills_today"][0]["commission"] is None
    [f] = [x for x in res["import_files"] if x["account"] == "MGN"]
    assert f["commission_pending"] == 1


def test_ignored_one_group_is_left_out(kv):
    settings = {**SETTINGS, "positions": {"one_accounts": {}, "ignore_one_accounts": ["TESTGRP"]}}
    res = asyncio.run(service.run_cycle(StubIB(), settings, kv, None, now=NOW, one_path=ONE_CSV))
    assert res["recon"]["unmapped_one_groups"] == {}
    assert not any(f["status"] == "ONE_ONLY" for fs in res["recon"]["accounts"].values() for f in fs)
