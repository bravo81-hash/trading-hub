"""The hub taken to another computer, and ONE's report handed over the web (24 Dec 2026)."""
import json
import os
import sqlite3
from pathlib import Path

import pytest

from trading_hub import config
from trading_hub.core import db, security
from trading_hub.phone import crypt
from trading_hub.pnl import flex
from trading_hub.positions import one_reader, report_in, service
from trading_hub.system import move

PW = "four unrelated words here"


@pytest.fixture
def old(tmp_path, monkeypatch):
    root = tmp_path / "old"
    (root / "data" / "stocks").mkdir(parents=True)
    monkeypatch.setenv("TRADING_HUB_ROOT", str(root))
    monkeypatch.setattr(move, "ITER", 1000)
    kept = {}
    monkeypatch.setattr(crypt, "secret_get", lambda n: {"phone_key": "k-secret"}.get(n))
    monkeypatch.setattr(crypt, "secret_set", lambda n, v: kept.update({n: v}) or "keyring")
    (root / "settings.local.yaml").write_text("accounts: {MGN: U7654321}\npositions: {one_import_dir: 'C:\\Users\\x\\ONE'}\n", encoding="utf-8")
    con = db.open_db(root / "data" / "trading_hub.db")
    con.execute("CREATE TABLE mine(x)")
    con.execute("INSERT INTO mine VALUES (42)")
    con.commit()          # still open and in WAL mode, as with a running hub
    (root / "data" / "stocks" / "a.json").write_text("{}")
    for junk in ("hub.log", "hub.log.1", "trading_hub.lock", "old.db.bak-20261224", "phone_secrets.json"):
        (root / "data" / junk).write_text("junk")
    yield root, kept
    con.close()


def test_a_made_up_passphrase_is_long_and_never_the_same():
    a, b = move.passphrase(), move.passphrase()
    assert a != b and len(a) == 29 and move._key(a, b"0" * 16)


def test_everything_arrives_and_nothing_is_readable_on_the_way(old, tmp_path, monkeypatch):
    root, kept = old
    out = tmp_path / "hub.move"
    r = move.pack(out, PW)
    assert r["files"] == 1 and r["secrets"] == ["phone_key"] and "k-secret" not in str(r)
    raw = out.read_bytes()
    assert b"U7654321" not in raw and b"k-secret" not in raw and b"SQLite" not in raw
    with pytest.raises(move.MoveError):
        move.pack(out, PW)
    new = tmp_path / "new"
    new.mkdir()
    monkeypatch.setenv("TRADING_HUB_ROOT", str(new))
    with pytest.raises(move.MoveError, match="Wrong passphrase"):
        move.unpack(out, "another passphrase 1")
    assert not list(new.iterdir())
    r = move.unpack(out, PW)
    assert r["files"] == 1 and kept == {"phone_key": "k-secret"} and r["check"] == ["positions.one_import_dir"]
    assert sqlite3.connect(new / "data" / "trading_hub.db").execute("SELECT x FROM mine").fetchone() == (42,)
    assert config.load_settings()["accounts"]["MGN"] == "U7654321" and {p.name for p in (new / "data").iterdir()} - {"trading_hub.db-wal", "trading_hub.db-shm"} == {"stocks", "trading_hub.db"}
    with pytest.raises(move.MoveError, match="already has"):     # never over a hub that is there
        move.unpack(out, PW)


def test_one_report_and_the_statement_key_come_along(old, tmp_path, monkeypatch):
    """BUG-195, found with his real data on 29 Dec 2026: no trades without ONE's report, no IBKR statements without the query ID."""
    root, kept = old
    down = tmp_path / "Downloads"
    down.mkdir()
    for name, at in (("1 ONESummaryReport.csv", 1_000_000), ("2 ONESummaryReport.csv", 2_000_000), ("3 ONEDetailReport.csv", 1_500_000)):
        (down / name).write_bytes(BODY)
        os.utime(down / name, (at, at))
    (tmp_path / "flex.json").write_text('{"token": "t-secret", "query_id": 123456}')
    (root / "settings.local.yaml").write_text(json.dumps({"positions": {"one_export_dirs": [str(down)]},
                                                          "pnl": {"flex": {"key_file": str(tmp_path / "flex.json")}}}))
    (root / "settings.ui.yaml").write_text("pnl: {flex: {hour: 9}}\n")
    (tmp_path / "flex.json").rename(tmp_path / "gone.json")
    kept.pop("flex_token", None)
    assert "statements" in move.pack(tmp_path / "without.move", PW)["not_packed"][0]
    (tmp_path / "gone.json").rename(tmp_path / "flex.json")
    r = move.pack(tmp_path / "hub.move", PW)
    assert "not_packed" not in r
    assert r["one_reports"] == 2 and "t-secret" not in str(r) and "123456" not in str(r)
    new = tmp_path / "new"
    new.mkdir()
    monkeypatch.setenv("TRADING_HUB_ROOT", str(new))
    move.unpack(tmp_path / "hub.move", PW)
    got = {p.name: p.stat().st_mtime for p in (new / "data" / "one-reports").iterdir()}
    assert got == {"2 ONESummaryReport.csv": 2_000_000, "3 ONEDetailReport.csv": 1_500_000}
    (tmp_path / "flex.json").unlink()          # the other app's file stays behind
    monkeypatch.setattr(crypt, "secret_get", kept.get)
    s = config.load_settings()
    assert flex.key(s) == {"token": "t-secret", "query_id": "123456"} and s["pnl"]["flex"]["hour"] == 9


def test_a_cut_or_changed_file_is_refused(old, tmp_path, monkeypatch):
    monkeypatch.setattr(move, "CHUNK", 512)
    out = tmp_path / "hub.move"
    move.pack(out, PW)
    raw = out.read_bytes()
    head, size = len(move.MAGIC) + 24, 4 + 512 + 16
    assert len(raw) > head + 2 * size
    monkeypatch.setenv("TRADING_HUB_ROOT", str(tmp_path / "new"))
    swapped = raw[:head] + raw[head + size:head + 2 * size] + raw[head:head + size] + raw[head + 2 * size:]
    for bad in (raw[:head + size], raw[:-9], raw[:head + 9] + bytes([raw[head + 9] ^ 1]) + raw[head + 10:], swapped, raw[:head], b"PK" + raw):
        p = tmp_path / "bad"
        p.write_bytes(bad)
        with pytest.raises(move.MoveError):
            move.unpack(p, PW)
    monkeypatch.setenv("TRADING_HUB_ROOT", str(old[0]))
    with pytest.raises(move.MoveError, match="12 characters"):
        move.pack(tmp_path / "short", "short")


NAME = "20261224-ONESummaryReport.csv"
BODY = b"Account,TradeId\nx,1\n"


@pytest.mark.parametrize("enc", ["utf-16", "utf-16-le", "utf-16-be"])       # with its mark at the start and without
def test_a_report_saved_as_utf_16_can_be_read(hub_root, enc):
    assert report_in.save(NAME, BODY.decode().encode(enc), 1_000_000).read_bytes() == BODY
    with pytest.raises(ValueError, match="damaged"):
        report_in.save(NAME, BODY.decode().encode(enc) + b"x", 1_000_000)


def test_a_report_from_the_pc_is_the_one_that_is_read(hub_root, tmp_path):
    old_ = report_in.save("a " + NAME, BODY, 1_000_000)
    new = report_in.save("C:\\Users\\x\\Downloads\\" + NAME, BODY, 2_000_000)
    assert new.name == NAME and new.parent == Path(hub_root) / "data" / "one-reports" and os.path.getmtime(new) == 2_000_000
    cfg = service.config({"positions": {"one_export_dirs": [str(tmp_path / "none")]}})
    assert one_reader.find_default_csv(cfg["one_export_dirs"]) == str(new) and old_.exists()
    late = report_in.save("late " + NAME, BODY, 9e12)          # a clock far ahead counts as now
    assert os.path.getmtime(late) < 9e11
    for name, body in (("x.csv", BODY), (NAME + ".exe", BODY), (NAME, b""), (NAME, b"hello"), ("../" + "<b>" + NAME, BODY)):
        with pytest.raises(ValueError):
            report_in.save(name, body)
    for k in range(report_in.KEEP + 5):
        report_in.save(f"{k} {NAME}", BODY, 3_000_000 + k)
    assert len(list(report_in.folder().glob("*.csv"))) == report_in.KEEP


def test_the_route_wants_the_token(hub_root):
    from fastapi.testclient import TestClient
    from trading_hub.app import app
    c = TestClient(app, base_url="http://localhost")
    url = f"/api/positions/one-report?name={NAME}&modified=2000000"
    assert c.post(url, content=BODY).status_code == 403
    h = {"x-hub-token": security.TOKEN}
    assert c.post(url, content=BODY, headers=h).json() == {"status": "ok", "file": NAME, "read": False}     # no TWS here
    assert c.post(url.replace("ONES", "X"), content=BODY, headers=h).status_code == 422
