"""Freshness of every data source, for the status-bar chips and each panel's age label.

A source reports `ok(name)` after a good fetch and `failed(name, why)` after a bad one.
`pending(name, note)` means "asked, the other side isn't ready yet" (IBKR still building a Flex statement):
amber, never red. `status()` turns that into ok / stale / pending / failed / missing. Missing means "never fetched":
the UI shows it as missing, never as fresh (CLAUDE.md non-negotiable).
"""
from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from trading_hub.core import clock


@dataclass(frozen=True)
class Source:
    name: str
    label: str
    max_age: timedelta  # older than this during the US session = stale
    market_hours_only: bool = True  # outside the session, age isn't held against it
    optional: bool = False  # 11 Dec: never fetched is fine (a manual tool, e.g. the Review backtest): "optional", not "never"


_SOURCES: dict[str, Source] = {}


def register(name: str, label: str, max_age_min: float, market_hours_only: bool = True, optional: bool = False) -> Source:
    s = Source(name, label, timedelta(minutes=max_age_min), market_hours_only, optional)
    _SOURCES[name] = s
    return s


register("tws", "TWS", 2, market_hours_only=False)


def sources() -> dict[str, Source]:
    return dict(_SOURCES)


_LAST_BUMP: dict[str, tuple[float, bool]] = {}
BUMP_EVERY_S = 60.0  # a source that keeps reporting the same state invalidates kept answers at most this often


def _changed(name: str, ok: bool = True) -> None:
    """Kept GET answers (core.respcache) are stale once a data source reports. TWS heartbeats don't count.
    Polled sources (positions, risk marks, P&L) report on every read, which bumped the cache every few seconds in
    market hours and left the heavy pages uncached (Index board 11-13 s per load on 4 Dec). So a source bumps at once
    when its state flips (ok/failed) or on its first report, otherwise at most every BUMP_EVERY_S."""
    if name == "tws":
        return
    import time
    from trading_hub.core import respcache
    t = time.monotonic()
    last = _LAST_BUMP.get(name)
    if last is None or last[1] != ok or t - last[0] >= BUMP_EVERY_S:
        _LAST_BUMP[name] = (t, ok)
        respcache.bump()


class Registry:
    """Freshness state, persisted in the `freshness` table so a restart doesn't read as fresh."""

    def __init__(self, con: sqlite3.Connection, lock: threading.RLock | None = None):
        self.con = con
        # The connection is shared by the event loop and FastAPI's thread pool.
        self.lock = lock or threading.RLock()

    def ok(self, name: str, detail: str | None = None, now: datetime | None = None, as_of: str | None = None) -> None:
        """A good fetch. `as_of` (11 Dec) is the date (or time) the data itself is for, e.g. the last bar's date: the chips
        and the Data sources panel show it next to the fetch time, so a fresh fetch of day-old data doesn't read as live."""
        _changed(name)
        t = clock.now_et(now).isoformat()
        with self.lock, self.con:
            self.con.execute(
                "INSERT INTO freshness(source, last_ok, detail, as_of) VALUES (?,?,?,?) "
                "ON CONFLICT(source) DO UPDATE SET last_ok=excluded.last_ok, detail=excluded.detail, "
                "as_of=COALESCE(excluded.as_of, freshness.as_of), pending_at=NULL, pending_note=NULL",
                (name, t, detail, None if as_of is None else str(as_of)),
            )

    def failed(self, name: str, error: str, now: datetime | None = None) -> None:
        _changed(name, ok=False)
        t = clock.now_et(now).isoformat()
        with self.lock, self.con:
            self.con.execute(
                "INSERT INTO freshness(source, last_error, error_at) VALUES (?,?,?) "
                "ON CONFLICT(source) DO UPDATE SET last_error=excluded.last_error, error_at=excluded.error_at, "
                "pending_at=NULL, pending_note=NULL",
                (name, error[:500], t),
            )

    def pending(self, name: str, note: str, now: datetime | None = None) -> None:
        """Asked, but the other side isn't ready (not an error). Cleared by the next ok() or failed()."""
        _changed(name, ok=True)
        t = clock.now_et(now).isoformat()
        with self.lock, self.con:
            self.con.execute(
                "INSERT INTO freshness(source, pending_at, pending_note) VALUES (?,?,?) "
                "ON CONFLICT(source) DO UPDATE SET pending_at=excluded.pending_at, pending_note=excluded.pending_note",
                (name, t, note[:500]),
            )

    def status(self, name: str, now: datetime | None = None) -> dict:
        src = _SOURCES.get(name) or Source(name, name, timedelta(minutes=15))
        t = clock.now_et(now)
        with self.lock:
            row = self.con.execute("SELECT * FROM freshness WHERE source=?", (name,)).fetchone()
        last_ok = datetime.fromisoformat(row["last_ok"]) if row and row["last_ok"] else None
        err_at = datetime.fromisoformat(row["error_at"]) if row and row["error_at"] else None
        pend_at = datetime.fromisoformat(row["pending_at"]) if row and row["pending_at"] else None
        out = {
            "source": name,
            "label": src.label,
            "last_ok": last_ok.isoformat() if last_ok else None,
            "age_min": round((t - last_ok) / timedelta(minutes=1), 1) if last_ok else None,
            "error": None,
            "as_of": (row["as_of"] if row and "as_of" in row.keys() else None),
            "optional": src.optional,
        }
        if pend_at and (last_ok is None or pend_at > last_ok) and (err_at is None or pend_at > err_at):
            out.update(state="pending", note=row["pending_note"])
        elif err_at and (last_ok is None or err_at > last_ok):
            out.update(state="failed", error=row["last_error"])
        elif last_ok is None:
            out["state"] = "optional" if src.optional else "missing"
        elif t - last_ok > src.max_age and (not src.market_hours_only or clock.session_phase(t) in ("open", "last_hour")):
            out["state"] = "stale"
        else:
            out["state"] = "ok"
        return out

    def all(self, now: datetime | None = None) -> list[dict]:
        with self.lock:
            stored = [r[0] for r in self.con.execute("SELECT source FROM freshness")]
        names = list(_SOURCES) + [n for n in stored if n not in _SOURCES]
        return [self.status(n, now) for n in names]
