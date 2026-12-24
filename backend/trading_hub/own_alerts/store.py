"""His own alerts in the database (own_alerts). Aliases only, never an account ID.

status: on (watching), off (paused), met (came true, waiting for him), done (he dealt with it)."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta

from trading_hub.core.db import migration

migration("own_alerts:1", """
CREATE TABLE IF NOT EXISTS own_alerts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    demo       INTEGER NOT NULL DEFAULT 0,  -- made on the demo book: shown with it only, never sent
    symbol     TEXT NOT NULL,
    account    TEXT,                        -- alias, NULL without a trade
    trade_key  TEXT,                        -- risk/plans.trade_key, NULL for a ticker he holds nothing in
    trade_name TEXT,
    clauses    TEXT NOT NULL,               -- JSON, own_alerts/rules.clean
    hold       INTEGER NOT NULL,            -- minutes everything has to stay true
    any_time   INTEGER NOT NULL,            -- 1: also outside his alert hours
    note       TEXT,
    plan       TEXT,                        -- JSON {name, lots, legs, base}: the change he planned
    status     TEXT NOT NULL,
    since      TEXT,
    seen       TEXT,
    met_at     TEXT,
    met        TEXT,                        -- JSON: what each condition read when it came true
    created    TEXT NOT NULL,
    changed    TEXT NOT NULL
)
""")

STATUS = ("on", "off", "met", "done")
KEEP_DAYS = 90
_JSON = ("clauses", "plan", "met")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, con: sqlite3.Connection, lock: threading.RLock):
        self.con, self.lock = con, lock

    @staticmethod
    def _row(r) -> dict:
        d = dict(r)
        return {**d, **{k: json.loads(d[k]) if d[k] else None for k in _JSON}, "any_time": bool(d["any_time"]), "demo": bool(d["demo"])}

    def all(self, demo: bool, only: str | None = None) -> list[dict]:
        with self.lock:
            rows = self.con.execute("SELECT * FROM own_alerts WHERE demo=? AND (? IS NULL OR status=?) ORDER BY id DESC", (int(demo), only, only)).fetchall()
        return [self._row(r) for r in rows]

    def get(self, aid: int) -> dict | None:
        with self.lock:
            r = self.con.execute("SELECT * FROM own_alerts WHERE id=?", (aid,)).fetchone()
        return self._row(r) if r else None

    def save(self, a: dict, aid: int | None = None) -> int:
        """A new alert, or one he changed: either way it starts watching from now, with nothing counted yet."""
        cols = {"demo": int(a["demo"]), "symbol": a["symbol"], "account": a["account"], "trade_key": a["trade_key"], "trade_name": a["trade_name"], "clauses": json.dumps(a["clauses"]),
                "hold": a["hold"], "any_time": int(a["any_time"]), "note": a["note"], "plan": json.dumps(a["plan"]) if a["plan"] else None, "status": "on",
                "since": None, "seen": None, "met_at": None, "met": None, "changed": _now()}
        with self.lock:
            if aid is None:
                cols["created"] = cols["changed"]
                aid = self.con.execute(f"INSERT INTO own_alerts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values())).lastrowid
            else:
                self.con.execute(f"UPDATE own_alerts SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), aid))
            self.con.commit()
        return aid

    def count(self, aid: int, since: datetime | None, seen: datetime | None) -> None:
        with self.lock:
            self.con.execute("UPDATE own_alerts SET since=?, seen=? WHERE id=? AND status='on'", (since and since.isoformat(), seen and seen.isoformat(), aid))
            self.con.commit()

    def came_true(self, aid: int, at: datetime, met: list[str]) -> bool:
        with self.lock:
            n = self.con.execute("UPDATE own_alerts SET status='met', met_at=?, met=?, changed=? WHERE id=? AND status='on'", (at.isoformat(timespec="seconds"), json.dumps(met), _now(), aid)).rowcount
            self.con.commit()
        return n > 0

    def set(self, aid: int, status: str) -> bool:
        """Watch again (`on` starts from nothing), pause, or put away."""
        if status not in ("on", "off", "done"):
            raise ValueError("on, off or done")
        with self.lock:
            n = self.con.execute(f"UPDATE own_alerts SET status=?, changed=?, since=NULL, seen=NULL{', met_at=NULL, met=NULL' if status == 'on' else ''} WHERE id=?", (status, _now(), aid)).rowcount
            self.con.commit()
        return n > 0

    def delete(self, aid: int) -> bool:
        with self.lock:
            n = self.con.execute("DELETE FROM own_alerts WHERE id=?", (aid,)).rowcount
            self.con.commit()
        return n > 0

    def sweep(self) -> None:
        with self.lock:
            self.con.execute("DELETE FROM own_alerts WHERE status='done' AND changed < ?", ((datetime.now(UTC) - timedelta(days=KEEP_DAYS)).isoformat(),))
            self.con.commit()
