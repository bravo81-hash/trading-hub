"""The staging process: one persistent connection on client 77 that stages confirmed Stage tickets.

Loop: heartbeat → pick up `confirmed` tickets → qualify each leg (CBOE for SPX/RUT, SMART for stocks) → place each combo untransmitted →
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
    leg that doesn't qualify on its date is tried once on the day before. Stock options are listed on their
    expiry date and are never tried a day early (that could be a different, real Thursday expiry)."""
    from ib_async import Option
    route, sym = orders.route_for(symbol), orders.ib_symbol(symbol)
    out, missing = {}, []
    for lg in legs:
        key = (lg["tradingClass"], lg["expiry"], float(lg["strike"]), lg["right"])
        if key in out:
            continue
        if lg.get("conId"):
            out[key] = int(lg["conId"])
            continue
        found = None
        day_before = (datetime.strptime(lg["expiry"], "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
        for exp in ((lg["expiry"],) if route == "SMART" else (lg["expiry"], day_before)):
            c = Option(sym, exp, float(lg["strike"]), lg["right"], route, tradingClass=orders.ib_symbol(lg["tradingClass"]),
                       **({"multiplier": "100", "currency": "USD"} if route == "SMART" else {}))
            q = await ib.qualifyContractsAsync(c)
            if q and getattr(q[0], "conId", 0):
                found = q[0].conId
                break
        if found:
            out[key] = found
        else:
            missing.append(f"{lg['tradingClass']} {lg['expiry']} {lg['strike']:g}{lg['right']}")
    return out, missing


def account_id(settings: dict, alias: str) -> str | None:
    """The IBKR account ID for a ticket's alias, from settings ``accounts`` (settings.local.yaml); None if unset."""
    v = str(((settings or {}).get("accounts") or {}).get(alias) or "").strip()
    return v if v and v != "U0000000" else None


async def stage_ticket(ib, t: dict, settings: dict | None = None) -> dict:
    """Stage one ticket's combos in the ticket's account. Returns {"status": staged | failed, "messages": [...]}."""
    acct = account_id(settings or {}, t["account"])
    if not acct:
        return {"status": "failed", "messages": [f"no IBKR account ID for {t['account']} in settings.local.yaml (accounts)"]}
    legs = [lg for c in t["combos"] for lg in c["legs"]]
    con_ids, missing = await qualify(ib, t["symbol"], legs)
    if missing:
        return {"status": "failed", "messages": ["TWS could not find: " + "; ".join(missing)]}
    specs = [orders.spec_for(c, t["symbol"], int(t["quantity"]), con_ids, acct) for c in t["combos"]]
    msgs: list[str] = []
    for k, s in enumerate(specs):
        try:
            msgs.append(orders.place(ib, s))
        except Exception as e:  # noqa: BLE001  report what is already in TWS, never only the error
            await asyncio.sleep(1.0)
            left = ", ".join(x.name for x in specs[k + 1:])
            msgs.append(f"FAILED {s.name}: {type(e).__name__}: {e}")
            if left:
                msgs.append(f"not sent: {left}")
            if k:
                msgs.append(f"{k} of {len(specs)} combo(s) above ARE staged in TWS (not transmitted): check TWS before sending again")
            return {"status": "failed", "messages": msgs, "staged": k}
    await asyncio.sleep(1.0)  # let TWS acknowledge before reporting
    return {"status": "staged", "messages": msgs, "staged": len(specs)}


def _claim(con, tid: int) -> bool:
    """confirmed → staging, atomically: a ticket cancelled meanwhile is left alone, and a crash after placing
    leaves it in `staging` (never re-placed) instead of `confirmed`."""
    cur = con.execute("UPDATE stage_tickets SET status='staging' WHERE id=? AND status='confirmed'", (tid,))
    con.commit()
    return cur.rowcount == 1


def recover(con) -> int:
    """At start-up: tickets left in `staging` by a crash may or may not be in TWS. Mark them failed, never re-place."""
    cur = con.execute("UPDATE stage_tickets SET status='failed', result=? WHERE status='staging'",
                      (json.dumps({"status": "failed", "messages": [
                          "the staging process stopped while placing this ticket: check TWS before sending it again"]}),))
    con.commit()
    return cur.rowcount


def _finish(con, tid: int, res: dict) -> None:
    con.execute("UPDATE stage_tickets SET status=?, staged=?, result=? WHERE id=? AND status='staging'",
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
        if not _claim(con, t["id"]):
            continue
        if not tickets.enabled(settings):
            _finish(con, t["id"], {"status": "failed", "messages": ["staging was switched off before this ticket was staged"]})
            continue
        try:
            res = await stage_ticket(ib, t, settings)
        except Exception as e:  # noqa: BLE001  the ticket shows why; the loop keeps the session alive
            res = {"status": "failed", "messages": [f"{type(e).__name__}: {e}"]}
        _finish(con, t["id"], res)
    return len(rows)


async def run(settings: dict | None = None, con=None, ib_factory: Callable[[], Any] = _ib_factory,
              max_loops: int | None = None, reload: Callable[[], dict] | None = None) -> str:
    """Run until stopped (or ``max_loops`` passes, for tests). Returns why it stopped.

    Settings are read again every pass (``reload``, default: the settings files when none were passed in), so
    switching ``staging.enabled`` off refuses every ticket from the next pass on. The connection stays open while
    it is off: closing it would make TWS delete orders already staged and not yet transmitted."""
    if reload is None and settings is None:
        reload = config.load_settings
    settings = settings or config.load_settings()
    if not tickets.enabled(settings):
        return "staging is switched off (staging.enabled: false)"
    tws = settings.get("tws") or {}
    host, port, cid = tws.get("host", "127.0.0.1"), int(tws.get("port", 7496)), int(tws.get("staging_client_id", 77))
    con = con or db.open_db(db.db_path(settings))
    if recover(con):
        log.warning("tickets left mid-staging by a previous run were marked failed: check TWS")
    ib = ib_factory()
    loops = 0
    while max_loops is None or loops < max_loops:
        loops += 1
        if reload is not None:
            try:
                settings = reload()
            except Exception as e:  # noqa: BLE001  a half-written settings file: keep the last good copy
                log.warning("could not re-read settings, keeping the last copy: %s", e)
        if not ib.isConnected():
            try:
                await ib.connectAsync(host, port, clientId=cid, timeout=int(tws.get("connect_timeout_s", 8)))
                log.info("staging connected to %s:%s as client %s", host, port, cid)
            except Exception as e:  # noqa: BLE001  retried; the Stage tab shows the detail
                heartbeat(con, False, port, f"connect failed: {type(e).__name__}: {e}")
                await asyncio.sleep(10)
                continue
        heartbeat(con, True, port, f"client {cid}" if tickets.enabled(settings) else
                  f"client {cid} · staging switched off: new tickets are refused, staged orders stay in TWS")
        await tick(ib, con, settings)
        await asyncio.sleep(POLL_S)
    return "stopped"
