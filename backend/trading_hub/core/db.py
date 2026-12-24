"""The one SQLite file (WAL) and a tiny migration runner.

Every package registers its own schema steps with `migration(...)` at import time;
`connect()` applies any that the file hasn't seen yet. Steps are append-only: never
edit a released step, add a new one. Split statements on `;`, so don't put `;` inside
string literals or triggers in a step.
"""
from __future__ import annotations

import contextlib
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

from trading_hub import config


@dataclass(frozen=True)
class Migration:
    key: str  # "<package>:<n>", unique and stable, e.g. "core:1"
    sql: str


_MIGRATIONS: list[Migration] = []
_lock = threading.Lock()


def migration(key: str, sql: str) -> None:
    """Register a schema step. Called at import time by the package that owns the tables."""
    if any(m.key == key for m in _MIGRATIONS):
        raise ValueError(f"duplicate migration key {key}")
    _MIGRATIONS.append(Migration(key, sql))


migration("core:1", """
CREATE TABLE IF NOT EXISTS freshness (
    source      TEXT PRIMARY KEY,
    last_ok     TEXT,           -- ISO time, ET
    last_error  TEXT,
    error_at    TEXT,
    detail      TEXT
);
""")

# A source can be waiting on someone else (IBKR still building a Flex statement): amber, not failed.
migration("core:2", """
ALTER TABLE freshness ADD COLUMN pending_at TEXT;
ALTER TABLE freshness ADD COLUMN pending_note TEXT
""")

# 11 Dec 2026 (freshness audit): the date the data is for (last bar, statement through-date), next to the fetch time.
migration("core:3", """
ALTER TABLE freshness ADD COLUMN as_of TEXT
""")


class Connection(sqlite3.Connection):
    """The one connection every thread of the hub shares. A commit waits its turn: before, one made by a thread that didn't hold
    state.State.lock could land inside another thread's `with con:`, whose own commit then failed with "no transaction is
    active" (24 Dec 2026, live). `mutex` is only ever held for one transaction and is always the last lock taken, so it can't
    deadlock with State.lock: code inside a `with con:` must not go on to take another lock."""

    def __init__(self, *args, **kwargs):
        self.mutex = threading.RLock()
        super().__init__(*args, **kwargs)

    def commit(self):
        with self.mutex:
            super().commit()

    def rollback(self):
        with self.mutex:
            super().rollback()

    def __enter__(self):
        self.mutex.acquire()
        return super().__enter__()

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.mutex.release()


def db_path(settings: dict | None = None) -> Path:
    s = settings if settings is not None else config.load_settings()
    p = Path((s.get("data") or {}).get("db_path") or "data/trading_hub.db")
    return p if p.is_absolute() else config.root() / p


def open_db(path: Path | str | None = None) -> sqlite3.Connection:
    """Open the database in WAL mode with foreign keys on, and apply pending migrations."""
    p = Path(path) if path is not None else db_path()
    if str(p) != ":memory:":
        p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), timeout=10, check_same_thread=False, factory=Connection)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=10000")
    migrate(con)
    return con


def migrate(con: sqlite3.Connection) -> list[str]:
    """Apply registered steps not yet recorded in `schema_migrations`. Returns keys applied."""
    with _lock:
        con.execute("CREATE TABLE IF NOT EXISTS schema_migrations (key TEXT PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        done = {r[0] for r in con.execute("SELECT key FROM schema_migrations")}
        applied = []
        for m in _MIGRATIONS:
            if m.key in done:
                continue
            with getattr(con, "mutex", None) or contextlib.nullcontext():     # its BEGIN and COMMIT are one transaction too
                _apply(con, m)
            applied.append(m.key)
        return applied


def _apply(con: sqlite3.Connection, m: Migration) -> None:
    """One explicit transaction per step, DDL included, so a broken step leaves nothing behind.

    The sqlite3 module doesn't open a transaction for DDL on its own, and executescript()
    commits first, so BEGIN/COMMIT are issued by hand in autocommit mode.
    """
    if con.in_transaction:
        con.commit()
    old = con.isolation_level
    con.isolation_level = None
    try:
        con.execute("BEGIN")
        for stmt in (x.strip() for x in m.sql.split(";")):
            if stmt:
                con.execute(stmt)
        con.execute("INSERT INTO schema_migrations(key) VALUES (?)", (m.key,))
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.isolation_level = old
