"""The staging process: one persistent connection on client 77 that stages confirmed Stage tickets.

Loop: heartbeat → pick up `confirmed` tickets → qualify each leg on CBOE → place each combo untransmitted →
write `staged` (with TWS order ids) or `failed` (with the reason). Off unless `staging.enabled` is true.
from: FLY staging_session.py (persistent session) and orders.py.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Callable

from trading_hub import config, tickets
from trading_hub.core import clock, db

from . import orders

log = logging.getLogger("trading_hub.staging")
POLL_S = 2.0


def _ib_factory() -> Any:
    from ib_async import IB
    return IB()


async def qualify(ib, symbol: str, legs: list[dict]) -> tuple[dict, list[str]]:
    """{(class, expiry, strike, right): conId} for every leg, and the legs TWS could not find.

    The ticket's expiry is the settlement date; an AM monthly is listed by TWS on the Thursday before, so a
    leg that doesn't qualify on its date is tried once on the day before."""
    from ib_async import Option
    out, missing = {}, []
    for lg in legs:
        key = (lg["tradingClass"], lg["expiry"], float(lg["strike"]), lg["right"])
        if key in out:
            continue
        if lg.get("conId"):
            out[key] = int(lg["conId"])
            continue
        found = None
        for exp in (lg["expiry"], (datetime.strptime(lg["expiry"], "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")):
            c = Option(symbol, exp, float(lg["strike"]), lg["right"], "CBOE", tradingClass=lg["tradingClass"])
            q = await ib.qualifyContractsAsync(c)
            if q and getattr(q[0], "conId", 0):
                found = q[0].conId
                break
        if found:
            out[key] = found
        else:
            missing.append(f"{lg['tradingClass']} {lg['expiry']} {lg['strike']:g}{lg['right']}")
    return out, missing


async def stage_ticket(ib, t: dict) -> dict:
    """Stage one ticket's combos. Returns {"status": staged | failed, "messages": [...]}."""
    legs = [lg for c in t["combos"] for lg in c["legs"]]
    con_ids, missing = await qualify(ib, t["symbol"], legs)
    if missing:
        return {"status": "failed", "messages": ["TWS could not find: " + "; ".join(missing)]}
    specs = [orders.spec_for(c, t["symbol"], int(t["quantity"]), con_ids) for c in t["combos"]]
    msgs = [orders.place(ib, s) for s in specs]
    await asyncio.sleep(1.0)  # let TWS acknowledge before reporting
    return {"status": "staged", "messages": msgs}


def _finish(con, tid: int, res: dict) -> None:
    con.execute("UPDATE stage_tickets SET status=?, staged=?, result=? WHERE id=? AND status='confirmed'",
                (res["status"], clock.now_et().isoformat(timespec="seconds"), json.dumps(res), tid))
    con.commit()


def heartbeat(con, connected: bool, port: int | None, detail: str = "") -> None:
    con.execute("INSERT INTO stage_heartbeat (id, ts, connected, port, detail) VALUES (1,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET ts=excluded.ts, connected=excluded.connected, port=excluded.port, detail=excluded.detail",
                (clock.now_et().isoformat(timespec="seconds"), int(connected), port, detail))
    con.commit()


async def tick(ib, con, settings: dict) -> int:
    """One pass over confirmed tickets. A ticket confirmed while staging was on is still refused if it was
    switched off since. Returns how many tickets were handled."""
    rows = [tickets.get(con, r["id"]) for r in con.execute("SELECT id FROM stage_tickets WHERE status='confirmed' ORDER BY id")]
    for t in rows:
        if not tickets.enabled(settings):
            _finish(con, t["id"], {"status": "failed", "messages": ["staging was switched off before this ticket was staged"]})
            continue
        try:
            res = await stage_ticket(ib, t)
        except Exception as e:  # noqa: BLE001  the ticket shows why; the loop keeps the session alive
            res = {"status": "failed", "messages": [f"{type(e).__name__}: {e}"]}
        _finish(con, t["id"], res)
    return len(rows)


async def run(settings: dict | None = None, con=None, ib_factory: Callable[[], Any] = _ib_factory,
              max_loops: int | None = None) -> str:
    """Run until stopped (or ``max_loops`` passes, for tests). Returns why it stopped."""
    settings = settings or config.load_settings()
    if not tickets.enabled(settings):
        return "staging is switched off (staging.enabled: false)"
    tws = settings.get("tws") or {}
    host, port, cid = tws.get("host", "127.0.0.1"), int(tws.get("port", 7496)), int(tws.get("staging_client_id", 77))
    con = con or db.open_db(db.db_path(settings))
    ib = ib_factory()
    loops = 0
    while max_loops is None or loops < max_loops:
        loops += 1
        if not ib.isConnected():
            try:
                await ib.connectAsync(host, port, clientId=cid, timeout=int(tws.get("connect_timeout_s", 8)))
                log.info("staging connected to %s:%s as client %s", host, port, cid)
            except Exception as e:  # noqa: BLE001  retried; the Stage tab shows the detail
                heartbeat(con, False, port, f"connect failed: {type(e).__name__}: {e}")
                await asyncio.sleep(10)
                continue
        heartbeat(con, True, port, f"client {cid}")
        await tick(ib, con, settings)
        await asyncio.sleep(POLL_S)
    return "stopped"
