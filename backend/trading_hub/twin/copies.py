"""What a copy holds, how it is kept small, and how it is put back.

A copy is the whole database, the settings, the keys, and the small files of data/ (ONE's reports among them). Left out: what
each computer can fetch or work out again (downloaded price bars, the last ideas scan of 500 MB), logs and backups. The database is sent
whole once a day; in between only the 4 KB pages that changed since then, so his newest plan or ticket is a small upload."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import struct
import tarfile
import zlib
from contextlib import closing
from datetime import datetime
from pathlib import Path

import yaml

from trading_hub import config
from trading_hub.core import clock, db
from trading_hub.system import move

from . import role

log = logging.getLogger(__name__)
PAGE = 4096
BIG = 20 * 1024 * 1024
# where each program keeps what only this computer needs
OWN = re.compile(r"^data/(twin|left-behind)/|^data/twin\.json|^data/stocks/cache/(tws|yfinance|stooq)/|^data/stocks/last_ideas|\.pkl$")
# settings that belong to the computer, not to him
HERE = ("app.port", "app.private_names", "app.private_users", "tws.host", "tws.port", "tws.places", "data")
FOLDER = re.compile(r"^([A-Za-z]:[\\/]|\\\\|/Users/|/home/|/Volumes/|~)")
LEFT_KEEP = 5


def ideas(which: str) -> Path:
    """The last stock scan (stocks/carry.py): "z" goes out, "in" came in, "pkl" is the one this computer keeps for itself."""
    return config.root() / "data" / "stocks" / f"last_ideas.{which}"


# What he typed or decided, and the tickets: a change here is sent within seconds, everything else within minutes.
# {table: columns the hub itself keeps changing}
HIS = {"stage_tickets": (), "trade_plans": (), "risk_trade_plans": (), "own_alerts": ("since", "seen"), "phone_alert_cfg": (), "phone_push": ("last_ok", "last_error"),
       "phone_inbox": (), "risk_limit_changes": (), "risk_limit_trial": (), "cash_flows": (), "session_days": (), "session_log": (), "journal_notes": (),
       "journal_overrides": (), "journal_reviews": (), "journal_settings": (), "journal_tags": (), "journal_tickets": (), "market_calls": (),
       "process_day": (), "process_sizes": ()}
NAMES = {"stage_tickets": "tickets", "trade_plans": "trade plans", "risk_trade_plans": "exit plans", "own_alerts": "your alerts", "phone_alert_cfg": "phone alert settings",
         "phone_push": "phones for alerts", "phone_inbox": "phone notes", "risk_limit_changes": "limits", "risk_limit_trial": "limits you were trying",
         "cash_flows": "deposits and withdrawals", "session_days": "the session", "session_log": "session decisions", "market_calls": "market calls"}


# rewritten all the time and read again after a start: no loss
NOISE = {"freshness", "stage_heartbeat", "tws_where", "kept_readings", "phone_kept", "market_meta", "pnl_meta", "review_meta", "positions_kv", "schema_migrations"}


# ------------------------------------------------------------------ the database
def image(to: Path, source: Path | None = None) -> Path:
    """A consistent copy of the live database, also while the hub writes."""
    source = source or db.db_path()
    for p in (to, *(to.with_name(to.name + x) for x in ("-wal", "-shm", "-journal"))):
        p.unlink(missing_ok=True)
    with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True, timeout=30)) as a, closing(sqlite3.connect(to)) as b:
        a.backup(b)
    return to


def changed(old: bytes, new: bytes) -> list[int]:
    """Numbers of the pages of `new` that differ from `old`."""
    a, b, n = memoryview(old), memoryview(new), (len(new) + PAGE - 1) // PAGE
    return [i for i in range(n) if a[i * PAGE:(i + 1) * PAGE] != b[i * PAGE:(i + 1) * PAGE]]


def pack_pages(new: bytes, pages: list[int]) -> bytes:
    body = b"".join(new[i * PAGE:(i + 1) * PAGE] for i in pages)
    return zlib.compress(struct.pack(f">QI{len(pages)}I", len(new), len(pages), *pages) + body, 6)


def add_pages(base: bytes, packed: bytes) -> bytes:
    raw = zlib.decompress(packed)
    size, n = struct.unpack_from(">QI", raw)
    pages, at = struct.unpack_from(f">{n}I", raw, 12), 12 + 4 * n
    out = bytearray(base[:size].ljust(size, b"\0"))
    for i in pages:
        part = raw[at:at + min(PAGE, size - i * PAGE)]
        out[i * PAGE:i * PAGE + len(part)] = part
        at += len(part)
    return bytes(out)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def fingerprint(con: sqlite3.Connection) -> str:
    """Changes when something he typed or decided does (HIS), or a ticket moves on."""
    h = hashlib.sha256()
    there = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for t, skip in HIS.items():
        if t in there:
            cols = [r[1] for r in con.execute(f"PRAGMA table_info({t})") if r[1] not in skip]
            for row in con.execute(f"SELECT {', '.join(chr(34) + c + chr(34) for c in cols)} FROM {t} ORDER BY rowid"):
                h.update(repr(tuple(row)).encode())
    return h.hexdigest()


def differing(mine: Path, theirs: Path) -> dict[str, int]:
    """{table: rows in `mine` that `theirs` doesn't have}. What a computer had and never managed to send."""
    out = {}
    with closing(sqlite3.connect(mine)) as con:
        con.execute("ATTACH ? AS t", (str(theirs),))
        other = {r[0] for r in con.execute("SELECT name FROM t.sqlite_master WHERE type='table'")}
        for (name,) in con.execute("SELECT name FROM main.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            cols = ", ".join(f'"{r[1]}"' for r in con.execute(f"PRAGMA main.table_info({name})") if r[1] not in HIS.get(name, ()))
            if name not in other:
                n = con.execute(f"SELECT count(*) FROM main.{name}").fetchone()[0]
            else:
                try:
                    n = con.execute(f"SELECT count(*) FROM (SELECT {cols} FROM main.{name} EXCEPT SELECT {cols} FROM t.{name})").fetchone()[0]
                except sqlite3.OperationalError:     # another shape: count it all, say too much rather than too little
                    n = con.execute(f"SELECT count(*) FROM main.{name}").fetchone()[0]
            if n:
                out[name] = n
    return out


# ------------------------------------------------------------------ everything beside the database
def extras() -> tuple[bytes, str]:
    """(a tar of settings, keys and small files, its fingerprint)."""
    root, settings = config.root(), config.load_settings()
    items: list[tuple[str, bytes, float]] = []

    def add(name: str, p: Path) -> None:
        try:
            items.append((name, p.read_bytes(), p.stat().st_mtime))
        except FileNotFoundError:      # an old report the hub just removed
            pass
    for name in move.SETTINGS:
        add(name, root / name)
    for p in sorted((root / "data").rglob("*")):
        name = p.relative_to(root).as_posix()
        if p.is_file() and not p.is_symlink() and not move.SKIP.search(p.name) and not OWN.search(name) and p.stat().st_size <= BIG:
            add(name, p)
    for p in move._reports(settings):       # the ones ONE saved in Downloads
        if root / "data" not in p.parents:
            add(f"data/one-reports/{p.name}", p)
    keys = {n: v for n in move.SECRETS if n != "twin_key" and (v := move._secret(n))}
    if key := move._flex_elsewhere(settings):
        keys = {"flex_token": key["token"], **keys, move.QUERY: key["query_id"]}
    items.append(("secrets.json", json.dumps(keys, sort_keys=True).encode(), 0))
    h, buf = hashlib.sha256(), io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, raw, at in items:
            h.update(f"{name}\0{at}\0{len(raw)}\0".encode() + raw)
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(raw), at
            tar.addfile(info, io.BytesIO(raw))
    return zlib.compress(buf.getvalue(), 6), h.hexdigest()


def _leaves(d: dict, at: str = "") -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in d.items():
        out |= _leaves(v, f"{at}{k}.") if isinstance(v, dict) and v else {f"{at}{k}": v}
    return out


def _own(name: str, v) -> bool:
    """A setting of this computer: one of HERE, or one that names a folder."""
    return any(name == h or name.startswith(h + ".") for h in HERE) or any(isinstance(x, str) and FOLDER.match(x) for x in (v if isinstance(v, list) else [v]))


def merged(mine: dict, theirs: dict) -> dict:
    """The other computer's settings, with this computer's own ones (its TWS, its folders, its names) left as they are."""
    a, b = _leaves(mine), _leaves(theirs)
    keep = {k: v for k, v in a.items() if _own(k, v)}
    out: dict = {}
    for k, v in {**{k: v for k, v in b.items() if not _own(k, v)}, **keep}.items():
        *way, last = k.split(".")
        d = out
        for w in way:
            d = d.setdefault(w, {})
        d[last] = v
    return out


def _put_settings(name: str, raw: bytes) -> None:
    p = config.root() / name
    mine = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}
    new = merged(mine, yaml.safe_load(raw.decode("utf-8")) or {})
    if new == mine:
        return
    if p.exists():
        keep = role.folder() / f"{name}.before"
        shutil.copy2(p, keep)
        os.chmod(keep, 0o600)
    part = p.with_name(p.name + ".part")
    part.write_text(yaml.safe_dump(new, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.chmod(part, 0o600)
    os.replace(part, p)


def put_extras(packed: bytes) -> list[str]:
    """Settings, keys and files into their places. Returns the keys this computer couldn't keep."""
    root, lost = config.root().resolve(), []
    with tarfile.open(fileobj=io.BytesIO(zlib.decompress(packed)), mode="r") as tar:
        for m in tar.getmembers():
            raw = tar.extractfile(m).read()
            if m.name == "secrets.json":
                keys = json.loads(raw)
                if query := keys.pop(move.QUERY, None):
                    move._keep_query(root, query)
                lost = [n for n, v in keys.items() if n in move.SECRETS and move._secret(n) != v and move._keep(n, v).startswith("not kept")]
                continue
            if m.name in move.SETTINGS:
                _put_settings(m.name, raw)
                continue
            to = _place(root, m.name)
            if to.exists() and (to.stat().st_mtime > m.mtime + 2 and "one-reports" in m.name or to.read_bytes() == raw):
                continue
            to.parent.mkdir(parents=True, exist_ok=True)
            part = to.with_name(to.name + ".part")
            part.write_bytes(raw)
            os.utime(part, (m.mtime, m.mtime))
            os.replace(part, to)
    return lost


# ------------------------------------------------------------------ putting the database in place
def ready_tickets(path: Path, frm: str) -> int:
    """The copy may be a moment older than what the other computer did. So a ticket that was on its way to TWS is never sent
    from here, and new tickets get numbers well past the old ones: an order in TWS is known by its ticket's number."""
    why = f"The hub moved from {frm} while this ticket was on its way: look in TWS before you send it again"
    with closing(sqlite3.connect(path)) as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='stage_tickets'").fetchone():
            return 0
        rows = con.execute("SELECT id, combos, confirmed FROM stage_tickets WHERE status IN ('confirmed', 'staging')").fetchall()
        for tid, combos, confirmed in rows:
            # every combo counts as sent until TWS or he says otherwise, as staging's own `recover` does (BUG-55)
            res = {"status": "failed", "orders": [None] * len(json.loads(combos)), "messages": [why]}
            con.execute("UPDATE stage_tickets SET status='failed', staged=?, result=? WHERE id=?",
                        (confirmed or clock.now_et().isoformat(timespec="seconds"), json.dumps(res), tid))
        con.execute("UPDATE sqlite_sequence SET seq = seq + 100 WHERE name='stage_tickets'")
        # signs of life of the other computer's staging process and TWS: here they would say "ready" before anything runs (BUG-199)
        for t in ("stage_heartbeat", "tws_where"):
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone():
                con.execute(f"DELETE FROM {t}")
        con.commit()
        return len(rows)


def check(path: Path) -> None:
    with closing(sqlite3.connect(path)) as con:
        if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("the copy of the database failed its check")


def _place(root: Path, name: str) -> Path:
    """Where a file of the copy goes. One that would land outside data/, or on what is this computer's own, is refused."""
    to = (root / name).resolve()
    if root / "data" not in to.parents or OWN.search(name) or move.SKIP.search(to.name):
        raise ValueError(f"the copy holds a file that doesn't belong there: {name}")
    return to


def check_extras(packed: bytes) -> None:
    """Settings, keys and files: can every one be read and put in its place? Before the hub is taken, not after (BUG-230: only that the bytes could be read)."""
    root = config.root().resolve()
    try:
        with tarfile.open(fileobj=io.BytesIO(zlib.decompress(packed)), mode="r") as tar:
            for m in tar.getmembers():
                raw = tar.extractfile(m).read()
                if m.name == "secrets.json" or m.name in move.SETTINGS:
                    said = json.loads(raw) if m.name == "secrets.json" else yaml.safe_load(raw.decode("utf-8")) or {}
                    if not isinstance(said, dict):
                        raise ValueError(f"{m.name} can't be read")
                else:
                    _place(root, m.name)
    except (zlib.error, tarfile.TarError, AttributeError, OSError, yaml.YAMLError, json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ValueError(f"the copy of the settings and files failed its check ({type(e).__name__})") from e


def leave_behind(sent: Path | None) -> dict | None:
    """Before a newer copy takes the place of this computer's database: whatever it holds that never went out is kept in
    data/left-behind, and counted. None: everything had been sent."""
    live = db.db_path()
    if not live.exists():
        return None
    d = config.root() / "data" / "left-behind"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    now = image(d / "looking.db", live)
    known = sent is not None and sent.exists()
    rows = differing(now, sent) if known else {}
    if known and not set(rows) - NOISE:
        now.unlink()
        return None
    at = datetime.now().astimezone()
    out = d / f"hub-{at:%Y%m%d-%H%M%S}.db"
    os.replace(now, out)
    for old in sorted(d.glob("hub-*.db"))[:-LEFT_KEEP]:
        old.unlink(missing_ok=True)
    his = {NAMES.get(t, "journal" if t.startswith("journal") else t.replace("_", " ")): n for t, n in rows.items() if t in HIS}
    log.warning("kept %s: %s", out.name, rows or "the database of before the two computers were linked")
    return {"file": out.name, "at": at.isoformat(timespec="seconds"), "his": his, "rows": sum(n for t, n in rows.items() if t not in NOISE), "known": known}


def put_db(new: Path) -> None:
    live = db.db_path()
    live.parent.mkdir(parents=True, exist_ok=True)
    for x in ("-wal", "-shm"):
        live.with_name(live.name + x).unlink(missing_ok=True)
    os.replace(new, live)
