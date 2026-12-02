"""P2 backend foundation: db, freshness, POST token, single-instance lock, read-only TWS service."""
import asyncio
import subprocess
import sys
from datetime import datetime

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from trading_hub.core import clock, db, freshness, security
from trading_hub.core.single_instance import AlreadyRunning, InstanceLock
from trading_hub.core.tws import TwsService, port_mode

ET = clock.ET


# --- db ----------------------------------------------------------------------
def test_db_wal_and_migrations(tmp_path):
    con = db.open_db(tmp_path / "x.db")
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    keys = {r[0] for r in con.execute("SELECT key FROM schema_migrations")}
    assert "core:1" in keys
    assert db.migrate(con) == []  # idempotent


def test_db_failed_step_rolls_back(tmp_path):
    con = db.open_db(tmp_path / "x.db")
    db.migration("test:bad", "CREATE TABLE t_ok(x); CREATE TABLE broken(")
    try:
        with pytest.raises(Exception):
            db.migrate(con)
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name='t_ok'").fetchone()
        assert not con.execute("SELECT 1 FROM schema_migrations WHERE key='test:bad'").fetchone()
    finally:
        db._MIGRATIONS[:] = [m for m in db._MIGRATIONS if m.key != "test:bad"]


def test_duplicate_migration_key_rejected():
    with pytest.raises(ValueError):
        db.migration("core:1", "SELECT 1")


def test_db_path_relative_to_root(hub_root):
    assert db.db_path() == hub_root / "data" / "trading_hub.db"


# --- freshness ---------------------------------------------------------------
TUE_11 = datetime(2026, 12, 1, 11, 0, tzinfo=ET)
TUE_18 = datetime(2026, 12, 1, 18, 0, tzinfo=ET)


@pytest.fixture
def reg(tmp_path):
    freshness.register("unit", "Unit", max_age_min=10)
    return freshness.Registry(db.open_db(tmp_path / "f.db"))


def test_never_fetched_is_missing_not_ok(reg):
    assert reg.status("unit", TUE_11)["state"] == "missing"


def test_ok_then_stale_in_session(reg):
    reg.ok("unit", now=TUE_11)
    assert reg.status("unit", datetime(2026, 12, 1, 11, 5, tzinfo=ET))["state"] == "ok"
    st = reg.status("unit", datetime(2026, 12, 1, 11, 30, tzinfo=ET))
    assert st["state"] == "stale" and st["age_min"] == 30.0


def test_age_not_held_against_market_hours_source_after_close(reg):
    reg.ok("unit", now=datetime(2026, 12, 1, 15, 59, tzinfo=ET))
    assert reg.status("unit", TUE_18)["state"] == "ok"


def test_error_after_ok_is_failed_and_recovers(reg):
    reg.ok("unit", now=TUE_11)
    reg.failed("unit", "timeout", now=datetime(2026, 12, 1, 11, 1, tzinfo=ET))
    st = reg.status("unit", datetime(2026, 12, 1, 11, 2, tzinfo=ET))
    assert st["state"] == "failed" and st["error"] == "timeout"
    reg.ok("unit", now=datetime(2026, 12, 1, 11, 3, tzinfo=ET))
    assert reg.status("unit", datetime(2026, 12, 1, 11, 4, tzinfo=ET))["state"] == "ok"


def test_freshness_route_lists_tws_as_missing():
    from trading_hub.app import app
    rows = TestClient(app, base_url="http://localhost:8800").get("/api/freshness").json()
    tws = next(r for r in rows if r["source"] == "tws")
    assert tws["state"] == "missing" and tws["last_ok"] is None


# --- POST token (BUG-16) -----------------------------------------------------
def _token_app():
    a = FastAPI()

    @a.post("/do", dependencies=[Depends(security.require_token)])
    def do():
        return {"done": True}
    return TestClient(a, base_url="http://127.0.0.1:8800")


def test_post_needs_token():
    c = _token_app()
    assert c.post("/do").status_code == 403
    assert c.post("/do", headers={"X-Hub-Token": "nope"}).status_code == 403
    assert c.post("/do", headers={"X-Hub-Token": security.TOKEN}).json() == {"done": True}


def test_cross_origin_refused_even_with_token():
    c = _token_app()
    h = {"X-Hub-Token": security.TOKEN}
    assert c.post("/do", headers={**h, "Origin": "https://evil.example"}).status_code == 403
    assert c.post("/do", headers={**h, "Origin": "http://localhost:5173"}).status_code == 200
    assert c.post("/do", headers={**h, "Origin": "http://localhost.evil.example"}).status_code == 403


def test_shell_hands_out_token_and_aliases_only():
    from trading_hub.app import app
    body = TestClient(app, base_url="http://localhost:8800").get("/api/shell").json()
    assert body["token"] == security.TOKEN
    assert body["accounts"] == ["MGN", "SMSF"]
    assert "U0000000" not in str(body)


# --- single instance (N4) ----------------------------------------------------
def test_second_instance_refused(tmp_path):
    lock = tmp_path / "hub.lock"
    with InstanceLock(lock):
        code = f"from trading_hub.core.single_instance import InstanceLock, AlreadyRunning\n" \
               f"try:\n    InstanceLock(r'{lock}').acquire(); print('got')\n" \
               f"except AlreadyRunning: print('refused')"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip()
        assert out == "refused"
    InstanceLock(lock).acquire().release()  # free again after release


# --- TWS service ---------------------------------------------------------------
class _Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self

    def emit(self, *a):
        for h in self.handlers:
            h(*a)


class FakeIB:
    def __init__(self, fail_with=None):
        self.calls, self.fail_with, self.connected = [], fail_with, False
        self.errorEvent, self.disconnectedEvent = _Event(), _Event()

    async def connectAsync(self, host, port, clientId, timeout, readonly):
        self.calls.append(dict(host=host, port=port, clientId=clientId, readonly=readonly))
        if self.fail_with:
            raise self.fail_with
        self.connected = True

    def isConnected(self):
        return self.connected

    def managedAccounts(self):
        return ["U1111111", "U2222222", "U9999999"]

    def disconnect(self):
        self.connected = False


S = {"tws": {"host": "127.0.0.1", "port": 7496, "read_client_id": 50, "staging_client_id": 77},
     "accounts": {"MGN": "U1111111", "SMSF": "U2222222"}}


def test_tws_connects_read_only_on_fixed_id():
    ib, oks = FakeIB(), []
    svc = TwsService(S, ib_factory=lambda: ib, on_ok=lambda: oks.append(1))
    assert asyncio.run(svc.connect_once()) is True
    assert ib.calls == [dict(host="127.0.0.1", port=7496, clientId=50, readonly=True)]
    pub = svc.status.public(S["accounts"])
    assert pub["connected"] and pub["mode"] == "live" and pub["readonly"]
    assert pub["accounts"] == ["MGN", "SMSF", "other"]  # IDs never leave the backend
    assert "U1111111" not in str(pub) and oks == [1]


def test_tws_refused_is_plain_english_and_no_random_id():
    ib, fails = FakeIB(fail_with=ConnectionRefusedError("refused")), []
    svc = TwsService(S, ib_factory=lambda: ib, on_fail=fails.append)
    assert asyncio.run(svc.connect_once()) is False
    assert asyncio.run(svc.connect_once()) is False
    assert {c["clientId"] for c in ib.calls} == {50}  # BUG-9: never a random fallback ID
    assert "Is TWS" in svc.status.last_error and svc.status.last_error_code == 502
    assert len(fails) == 2


def test_tws_client_id_clash_message():
    ib = FakeIB()
    svc = TwsService(S, ib_factory=lambda: ib)
    asyncio.run(svc.connect_once())
    ib.errorEvent.emit(-1, 326, "client id is already in use")
    assert not svc.status.connected and "Client ID 50 is already in use" in svc.status.last_error


def test_tws_disconnect_marks_down():
    ib = FakeIB()
    svc = TwsService(S, ib_factory=lambda: ib)
    asyncio.run(svc.connect_once())
    ib.disconnectedEvent.emit()
    assert svc.status.connected is False and svc.status.last_error


def test_read_and_staging_ids_must_differ():
    with pytest.raises(ValueError):
        TwsService({"tws": {"read_client_id": 77, "staging_client_id": 77}})


def test_run_reconnects_with_backoff_and_stops():
    class Flaky(FakeIB):
        async def connectAsync(self, *a, **k):
            await super().connectAsync(*a, **k)
            if len(self.calls) < 3:
                self.connected = False
                raise ConnectionRefusedError("down")

    ib = Flaky()
    s = {"tws": {**S["tws"], "reconnect_backoff_s": [0.01]}}

    async def go():
        svc = TwsService(s, ib_factory=lambda: ib)
        svc.start()
        for _ in range(100):
            if svc.status.connected:
                break
            await asyncio.sleep(0.01)
        await svc.stop()
        return svc
    svc = asyncio.run(go())
    assert len(ib.calls) == 3 and not ib.connected


@pytest.mark.parametrize("port,mode", [(7496, "live"), (7497, "paper"), (4001, "live"), (4002, "paper"), (1234, "unknown")])
def test_port_mode(port, mode):  # BUG-10: the top bar always knows live vs paper
    assert port_mode(port) == mode


def test_lifespan_starts_and_stops_cleanly(hub_root):
    from trading_hub.app import app
    with TestClient(app, base_url="http://localhost:8800") as c:
        assert c.get("/api/health").json() == {"ok": True}
        assert (hub_root / "data" / "trading_hub.db").exists()


def test_rebinding_host_refused():
    from trading_hub.app import app
    c = TestClient(app, base_url="http://evil.example")
    assert c.get("/api/shell").status_code == 403  # the token never leaves for a foreign Host


def test_ib_restored_brings_status_back_and_heartbeat_waits():
    ib, oks, fails = FakeIB(), [], []
    svc = TwsService(S, ib_factory=lambda: ib, on_ok=lambda: oks.append(1), on_fail=fails.append)
    asyncio.run(svc.connect_once())
    ib.errorEvent.emit(-1, 1100, "Connectivity between IB and TWS has been lost")
    assert svc.status.connected is False and svc.status.last_error_code == 1100
    n = len(oks)
    ib.errorEvent.emit(-1, 1102, "Connectivity restored - data maintained")
    assert svc.status.connected is True and svc.status.last_error is None and len(oks) == n + 1


def test_heartbeat_skipped_while_ibkr_lost():
    ib, oks = FakeIB(), []
    s = {"tws": {**S["tws"]}}

    async def go():
        svc = TwsService(s, ib_factory=lambda: ib, on_ok=lambda: oks.append(1))
        await svc.connect_once()
        ib.errorEvent.emit(-1, 2110, "TWS to server broken")
        n = len(oks)
        svc.start()
        await asyncio.sleep(0.05)   # run() sees isConnected() but status says lost: no heartbeat
        await svc.stop()
        return n
    n = asyncio.run(go())
    assert len(oks) == n
