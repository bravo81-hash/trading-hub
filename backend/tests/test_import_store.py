"""ONE import files saved by themselves: one per account and trade date, kept 7 days, never passed off as complete."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from test_positions_service import SETTINGS, StubIB, contract, kv  # noqa: F401  (kv is a fixture)
from trading_hub import state
from trading_hub.app import app
from trading_hub.core import security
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
    text = (folder / "ONE_import_MGN_20260820.csv").read_text(encoding="utf-8")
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
    assert len((folder / names(folder)[0]).read_text(encoding="utf-8").splitlines()) == 3


def test_saved_fills_tws_no_longer_reports_are_kept(run, folder):
    run([fill("e.1.01.01")])
    late = fill("e.2.01.01", 7400.0, "2026-08-20 20:10:00+00:00", side="SLD")
    run([late], now=NOW + timedelta(days=1))
    assert names(folder) == ["ONE_import_MGN_20260820_POSSIBLY_INCOMPLETE.csv"]
    assert "P07300000" in (folder / names(folder)[0]).read_text(encoding="utf-8")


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
    mine = {"X-Hub-Token": security.TOKEN}
    r = client.get(f"/api/positions/saved/{f['name']}", headers=mine)
    assert r.status_code == 200 and r.text.startswith("DateTime,Buy/Sell")
    for bad in ("settings.local.yaml", "..%5Csettings.local.yaml", "ONE_import_MGN_20260101.csv"):
        assert client.get(f"/api/positions/saved/{bad}", headers=mine).status_code == 404
    # third review, 23 Dec 2026: his fills go to the hub's own page only
    for url in (f"/api/positions/saved/{f['name']}", "/api/positions/import/MGN.csv"):
        assert client.get(url).status_code == 403 and client.get(url, headers={"X-Hub-Token": "x"}).status_code == 403
        assert client.get(url, headers={**mine, "Origin": "https://example.com"}).status_code == 403


# ------------------------------------------------------------------ 23 Dec 2026, third review, brief 7
def test_no_fills_after_a_failed_request_keeps_the_checked_file(run, folder):
    run([fill("e.1.01.01")])
    empty = [{"account": "MGN", "trade_date": "2026-08-20", "rows": 0, "status": "COMPLETE"}]
    kv = NS(get=lambda k: {}, put=lambda k, v: None)
    for errors, left in ((True, ["ONE_import_MGN_20260820.csv"]), (False, [])):     # really no fills (all busted): then it goes
        assert import_store.save(str(folder), files=empty, csv_for=None, all_fills=[], alias=str, kv=kv, captured_at=NOW.isoformat(),
                                 tz_name="Australia/Melbourne", ibkr_errors=errors) is None
        assert names(folder) == left


def test_a_different_strike_never_covers_a_saved_fill(run, folder):
    """The symbol in ONE's file is the whole contract, strike included."""
    run([fill("e.1.01.01")])
    run([fill("e.9.01.01", 7400.0, "2026-08-20 20:10:00+00:00")], now=NOW + timedelta(days=1))
    assert names(folder) == ["ONE_import_MGN_20260820_POSSIBLY_INCOMPLETE.csv"]
    assert "P07300000" in (folder / names(folder)[0]).read_text(encoding="utf-8")


def test_links_are_not_our_files(run, folder, tmp_path):
    secret = tmp_path / "settings.local.yaml"
    secret.write_text("a\nsecret")
    folder.mkdir()
    old, new = folder / "ONE_import_MGN_20200101.csv", folder / "ONE_import_MGN_20260819.csv"
    try:
        old.symlink_to(secret)
        new.symlink_to(secret)
    except OSError:
        pytest.skip("no links on this system")
    run([])
    assert import_store.listing(str(folder)) == [] and import_store.read(str(folder), new.name) is None
    assert old.is_symlink() and new.is_symlink() and secret.read_text(encoding="utf-8") == "a\nsecret"


def test_an_account_name_can_not_leave_the_folder_or_share_a_file():
    odd = ["../../x", "a/b", "a\\b", "a:b", "a b", "a_b", "a _b", "..", "…", "Ünï"]
    got = [import_store.label(x) for x in odd]
    assert len(set(got)) == len(odd) and all(import_store.re.fullmatch(r"[A-Za-z0-9_~-]+", x) for x in got)
    assert import_store.label("Account 1") == "Account_1" and import_store.label("MGN") == "MGN"


def test_listing_leaves_out_what_is_no_date_and_reads_a_file_once(run, folder, monkeypatch):
    run([fill("e.1.01.01")])
    (folder / "ONE_import_MGN_20261399.csv").write_text("x")
    first = import_store.listing(str(folder))
    monkeypatch.setattr(import_store, "_read", lambda p: pytest.fail("read again"))
    assert import_store.listing(str(folder)) == first and [f["name"] for f in first] == ["ONE_import_MGN_20260820.csv"]


def test_the_folder_shows_as_he_knows_it(run, folder, monkeypatch):
    from trading_hub.api import positions
    monkeypatch.setattr(positions.os.path, "expanduser", lambda p: str(folder.parent) if p == "~" else p)
    assert client.get("/api/positions").json()["saved_imports"]["folder"] == "~/ONE imports"
    monkeypatch.setattr(positions.os.path, "expanduser", lambda p: "/home/someone" if p == "~" else p)
    assert client.get("/api/positions").json()["saved_imports"]["folder"] == "ONE imports"


def test_the_waiting_pc_gets_the_files_the_mac_saved(tmp_path):
    """BUG-210: ONE runs on the PC, and since the hub moved to the Mac nothing new came into its folder."""
    from trading_hub.twin import imports
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    mac, pc, asked = tmp_path / "mac", tmp_path / "pc", []
    mac.mkdir()
    pc.mkdir()
    (mac / f"ONE_import_MGN_{day}_POSSIBLY_INCOMPLETE.csv").write_text("a\r\n1\r\n", newline="")
    (pc / "ONE_import_SMSF_20200101.csv").write_text("old")
    (pc / "his own.csv").write_text("x")
    (pc / f"ONE_import_Borg_{day}.csv").write_text("made here")
    waiting, readable = [False], [True]

    class R:
        def __init__(self, body):
            self.body, self.content = body, body.encode() if isinstance(body, str) else b""

        def json(self):
            return self.body

        def raise_for_status(self):
            pass

    def get(url, headers, timeout):
        path = url.removeprefix("https://mac.x.ts.net/api/")
        asked.append(path)
        if path == "health":
            return R({"waiting": waiting[0]})
        if path == "shell":
            return R({"token": "t"})
        if path == "positions/saved":
            return R({"files": import_store.listing(str(mac)), "read": readable[0]})
        assert headers == {"X-Hub-Token": "t"}
        return R(import_store.read(str(mac), path.rsplit("/", 1)[1]))
    bring = lambda: imports.bring("https://mac.x.ts.net/", str(pc), mine, get)  # noqa: E731
    names = lambda: sorted(p.name for p in pc.iterdir())  # noqa: E731
    mine: set[str] = set()
    assert bring() == 1 and (pc / f"ONE_import_MGN_{day}_POSSIBLY_INCOMPLETE.csv").read_bytes() == b"a\r\n1\r\n"
    assert names() == [f"ONE_import_Borg_{day}.csv", f"ONE_import_MGN_{day}_POSSIBLY_INCOMPLETE.csv", "his own.csv"]      # a week old goes, his own stays
    asked.clear()
    assert bring() == 0 and asked == ["health", "positions/saved"]       # nothing new: nothing fetched again
    (mac / f"ONE_import_MGN_{day}_POSSIBLY_INCOMPLETE.csv").unlink()
    (mac / f"ONE_import_MGN_{day}.csv").write_text("a\r\n1\r\n2\r\n", newline="")
    assert bring() == 1 and names() == [f"ONE_import_Borg_{day}.csv", f"ONE_import_MGN_{day}.csv", "his own.csv"]        # one name for one day
    (mac / f"ONE_import_MGN_{day}.csv").unlink()                          # every fill was busted: the hub took it back
    readable[0] = False                                                   # a folder the hub can't read lists nothing either (BUG-226)
    assert bring() == 0 and f"ONE_import_MGN_{day}.csv" in names()
    readable[0] = True
    assert bring() == 0 and names() == [f"ONE_import_Borg_{day}.csv", "his own.csv"]
    waiting[0] = True
    assert bring() == 0 and imports.bring("", str(pc), mine, get) == 0 and imports.bring("https://mac.x.ts.net/", None, mine, get) == 0
    for bad in ("../x.csv", "ONE_import_a/../../b_20261230.csv", "ONE_import_MGN_20269999.csv", "C:x.csv"):
        assert not import_store.put(pc, bad, "x", 1.0)


def test_the_list_says_on_which_computer_the_folder_is(tmp_path, monkeypatch):
    from trading_hub.twin import keeper, role
    assert client.get("/api/positions/saved").json()["on"] is None
    role.save(id="m", name="Mac", holding=True)
    monkeypatch.setattr(keeper, "current", type("K", (), {"other": {"name": "PC"}})())
    got = client.get("/api/positions/saved").json()
    assert (got["on"], got["also"]) == ("Mac", "PC")


def test_the_names_brought_outlive_a_restart(tmp_path, monkeypatch):
    """BUG-226: a file the hub took back while the waiting program was off stayed on the PC."""
    import threading

    from trading_hub.twin import imports, role
    monkeypatch.setenv("TRADING_HUB_ROOT", str(tmp_path))
    seen, over = [], threading.Event()

    def once(peer, folder, mine):
        seen.append(set(mine))
        mine.add("ONE_import_MGN_20261231.csv")
        over.set()
        return 0
    monkeypatch.setattr(imports, "bring", once)
    monkeypatch.setattr(over, "wait", lambda s: over.is_set())
    imports.loop(over)
    over.clear()
    imports.loop(over)
    assert seen == [set(), {"ONE_import_MGN_20261231.csv"}] and (role.folder() / "brought.json").exists()
