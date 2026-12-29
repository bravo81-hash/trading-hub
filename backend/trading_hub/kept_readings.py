"""The last good TWS readings (positions, risk book, today's P&L), kept in the hub's database (BUG-191, 29 Dec 2026).

They lived in memory only: after a restart with TWS closed every page about his open trades was empty, while the line on
top still gave the time of the last reading. Now a start puts them back exactly as they were, with the times they were
read at, as if the hub had never stopped. Nothing here makes a reading look newer: the freshness rows keep their own
times, and everything that acts on a price already checks its age.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from trading_hub.core import db

log = logging.getLogger(__name__)
NAMES = ("positions", "risk", "pnl_today")      # their keys in state.extras
AHEAD = timedelta(minutes=5)     # a reading further ahead than this is from a wrong clock
SHAPE = 1       # raise it when one of these results changes shape: an older reading is then left alone, not misread

db.migration("kept_readings:1", """
CREATE TABLE IF NOT EXISTS kept_readings (
    name     TEXT PRIMARY KEY,
    at       TEXT NOT NULL,   -- when it was read (UTC)
    shape    INTEGER NOT NULL,
    accounts TEXT NOT NULL,   -- which accounts and aliases it was read with
    body     TEXT NOT NULL
)
""")


def _accounts(st) -> str:
    """The aliases are inside a reading: with other accounts in settings it says something else."""
    return hashlib.sha1(json.dumps(st.settings.get("accounts") or {}, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _keep(st, name: str, value: dict) -> None:
    try:
        row = (name, value["captured_at"], SHAPE, _accounts(st), json.dumps(value, default=str))
        with st.lock, st.con:
            # an older one never takes the place of a newer one, unless that one can't be used anyway (its clock was wrong, or it was read for other accounts)
            st.con.execute("INSERT INTO kept_readings(name, at, shape, accounts, body) VALUES (?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET at=excluded.at, shape=excluded.shape, "
                           "accounts=excluded.accounts, body=excluded.body WHERE excluded.at >= at OR at > ? OR shape != excluded.shape OR accounts != excluded.accounts",
                           (*row, (datetime.now(UTC) + AHEAD).isoformat()))
    except Exception:  # noqa: BLE001  the reading itself is in use already
        log.exception("the %s reading was not kept", name)


async def keep(st, name: str, value: dict) -> None:
    await asyncio.to_thread(_keep, st, name, value)


def _load(st, name: str) -> dict | None:
    try:
        with st.lock:
            row = st.con.execute("SELECT at, body FROM kept_readings WHERE name=? AND shape=? AND accounts=?", (name, SHAPE, _accounts(st))).fetchone()
        if not row or datetime.fromisoformat(row[0]) > datetime.now(UTC) + AHEAD:      # from a wrong clock: it would never grow old
            return None
        got: Any = json.loads(row[1])
        return got if isinstance(got, dict) else None
    except Exception:  # noqa: BLE001  missing, as before
        log.exception("the kept %s reading can't be used", name)
        return None


async def restore(st) -> None:
    """At the start, before anything is read: the last readings back in place, and the book built from them."""
    if (st.settings.get("risk") or {}).get("demo_inputs"):
        return      # the demo book is shown instead, and never mixed with his own
    for name in NAMES:
        if st.extras.get(name) is None and (got := await asyncio.to_thread(_load, st, name)):
            for m in (got.get("_feed") or {}).get("marks") or []:
                if m.get("quote") == "live":        # it was, before the restart: no page and no alert takes it for a price of now
                    m["quote"] = "last reading"
            st.extras[name] = {**got, "_kept": True}
    if (st.extras.get("risk") or {}).get("_kept"):
        from trading_hub.api import risk
        await risk.retell(st)
