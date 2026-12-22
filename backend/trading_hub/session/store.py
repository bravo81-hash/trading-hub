"""Session log (SQLite): what was decided in each last-hour session, per US trading day (ET).

One row per (day, kind, key): marking a trade done and then skipped keeps the last word. `session_days` keeps the
first Check verdict and the book's Greeks when the session started, so step 4 can show the book before and after.
"""
from __future__ import annotations

import json
from datetime import datetime

from trading_hub.core import clock, db

db.migration("session:1", """
CREATE TABLE IF NOT EXISTS session_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    day      TEXT NOT NULL,
    ts       TEXT NOT NULL,
    kind     TEXT NOT NULL,
    key      TEXT NOT NULL,
    label    TEXT NOT NULL,
    status   TEXT NOT NULL,
    note     TEXT,
    account  TEXT,
    data     TEXT,
    UNIQUE (day, kind, key)
);
CREATE TABLE IF NOT EXISTS session_days (
    day        TEXT PRIMARY KEY,
    started    TEXT NOT NULL,
    verdict    TEXT,
    book_start TEXT,
    finished   TEXT
)
""")

KINDS = ("manage", "entry")
STATUSES = {"manage": ("done", "skipped", "open"), "entry": ("to_place", "placed", "passed", "dropped")}
NOTE_MAX = 500


class LogError(ValueError):
    """A log entry that can't be saved; the message says why."""


def today(now: datetime | None = None) -> str:
    return clock.us_date(now).isoformat()


def _ts(now: datetime | None) -> str:
    return clock.now_et(now).isoformat(timespec="seconds")


def put(con, lock, entry: dict, now: datetime | None = None) -> dict:
    kind, status = entry.get("kind"), entry.get("status")
    if kind not in KINDS:
        raise LogError(f"kind must be one of {', '.join(KINDS)}")
    if status not in STATUSES[kind]:
        raise LogError(f"status for {kind} must be one of {', '.join(STATUSES[kind])}")
    key, label = str(entry.get("key") or "").strip(), str(entry.get("label") or "").strip()
    if not key or not label:
        raise LogError("key and label are required")
    note = (entry.get("note") or "").strip()[:NOTE_MAX] or None
    if kind == "manage" and status == "skipped" and not note:
        raise LogError("a skipped trade needs a short note saying why")
    data = entry.get("data")
    row = (today(now), _ts(now), kind, key, label[:200], status, note, entry.get("account"), json.dumps(data) if data is not None else None)
    with lock:
        con.execute("INSERT INTO session_log (day, ts, kind, key, label, status, note, account, data) VALUES (?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT (day, kind, key) DO UPDATE SET ts=excluded.ts, label=excluded.label, status=excluded.status, "
                    "note=excluded.note, account=excluded.account, data=COALESCE(excluded.data, session_log.data)", row)
        con.commit()
    return _one(con, lock, row[0], kind, key)


def _row(r) -> dict:
    d = dict(r)
    d["data"] = json.loads(d["data"]) if d.get("data") else None
    return d


def _one(con, lock, day: str, kind: str, key: str) -> dict:
    with lock:
        r = con.execute("SELECT * FROM session_log WHERE day=? AND kind=? AND key=?", (day, kind, key)).fetchone()
    return _row(r)


def entries(con, lock, day: str) -> list[dict]:
    with lock:
        rows = con.execute("SELECT * FROM session_log WHERE day=? ORDER BY ts, id", (day,)).fetchall()
    return [_row(r) for r in rows]


def day_row(con, lock, day: str) -> dict | None:
    with lock:
        r = con.execute("SELECT * FROM session_days WHERE day=?", (day,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["verdict"] = json.loads(d["verdict"]) if d.get("verdict") else None
    d["book_start"] = json.loads(d["book_start"]) if d.get("book_start") else None
    return d


def start(con, lock, verdict: dict, book: dict | None, now: datetime | None = None) -> dict:
    """First Check of the day inside the window: keep its verdict and the book's Greeks. Later calls keep the first."""
    day = today(now)
    with lock:
        con.execute("INSERT OR IGNORE INTO session_days (day, started, verdict, book_start) VALUES (?,?,?,?)",
                    (day, _ts(now), json.dumps(verdict), json.dumps(book) if book else None))
        if book:  # the book wasn't priced at the first check: take the first priced one
            con.execute("UPDATE session_days SET book_start=? WHERE day=? AND book_start IS NULL", (json.dumps(book), day))
        con.commit()
    return day_row(con, lock, day)


def finish(con, lock, now: datetime | None = None) -> dict:
    day = today(now)
    with lock:
        n = con.execute("UPDATE session_days SET finished=? WHERE day=?", (_ts(now), day)).rowcount
        con.commit()
    if not n:
        raise LogError("no session started today: open Today → Go / no-go first")
    return day_row(con, lock, day)
