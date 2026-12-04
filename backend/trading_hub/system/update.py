"""N3 / A14: "Update all" and the background timer. Ported from OD desk/updater.py.

One step at a time, TWS steps first, so the hub never pulls two big requests at once. TWS steps are skipped (and say so)
while TWS is not connected. The TWS cycles in positions/risk/P&L still run on their own short timers in market hours;
this adds the web sources (market data, heads-up, Flex) on the `scheduler.open_min` / `closed_min` clock and one
"Check now" button for everything. Each step's failure is recorded and shown: nothing is hidden (BUG-12).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException

from trading_hub import state
from trading_hub.core import clock
from trading_hub.market import store as _market_store  # noqa: F401  registers market_meta, where the last run is kept

log = logging.getLogger(__name__)
META = "system:update_last"

STEPS = [  # key, label, what it feeds, needs TWS
    ("positions", "Positions and reconciliation", "TWS · Positions, Desk", True),
    ("risk", "Risk marks and Greeks", "TWS · Risk, Desk", True),
    ("pnl", "Today's P&L and NAV", "TWS · Risk → P&L", True),
    ("market", "Market data, breadth, CBOE, calendar", "Web · Market, Index, Desk", False),
    ("heads", "Heads-up: events, futures, leaders", "Web · Desk → Heads-up", False),
    ("flex", "IBKR statements (Flex)", "IBKR Flex · P&L history, deposits", False),
    ("expected", "Expected moves (ATM straddles)", "TWS · Market → Volatility", True),  # last: a few minutes
]

_TWS_KEYS = {k for k, *_, t in STEPS if t}
_lock = asyncio.Lock()
status: dict = {"running": False, "source": None, "step": None, "started": None, "finished": None, "steps": []}


def cfg(settings: dict) -> dict:
    c = settings.get("scheduler") or {}
    return {"enabled": bool(c.get("enabled", True)), "open_min": int(c.get("open_min", 15)),
            "closed_min": int(c.get("closed_min", 60))}


def _tws_up(st) -> bool:
    return bool(st.tws and st.tws.status.connected and st.tws.ib is not None)


async def _run_step(key: str) -> dict:
    """One step. Returns {detail} or raises; HTTPException carries the plain reason."""
    from trading_hub.api import desk, market, pnl, positions, risk
    from trading_hub.desk import heads
    from trading_hub.market import service as msvc
    if key == "positions":
        r = await positions.check_now()
        return {"detail": "" if r.get("one") else (r.get("one_error") or "no ONE report")}
    if key == "risk":
        await risk.check_now()
        return {}
    if key == "pnl":
        await pnl.check_now()
        return {}
    if key == "expected":
        r = await market.post_expected()
        bad = sorted(k for k, v in (r.get("symbols") or {}).items() if v.get("error"))
        return {"partial": f"no expected move for {', '.join(bad)}"} if bad else {}
    if key == "market":
        st = state.get()
        r = await asyncio.to_thread(msvc.refresh_all, market.store(), st.fresh, breadth=True)
        bad = sorted(k for k, v in (r or {}).items() if isinstance(v, dict) and v.get("error"))
        good = [k for k, v in (r or {}).items() if isinstance(v, dict) and not v.get("error")]
        if bad:
            return {"failed" if not good else "partial": f"not refreshed: {', '.join(bad)}"}
        return {}
    if key == "heads":
        r = await asyncio.to_thread(heads.refresh, desk.store(), None, True)
        return {"partial": f"not refreshed: {', '.join(r['failed'])}"} if r.get("failed") else {}
    if key == "flex":
        from trading_hub.core import calendar as nyse
        from trading_hub.pnl import flex
        st, now = state.get(), datetime.now(UTC)
        why = flex.skip_reason(pnl._store(st), st.settings, now, nyse.last_completed_session(now).isoformat())
        if why:
            return {"skipped": why}
        r = await pnl.flex_now()
        if r.get("error"):
            raise RuntimeError(r["error"])
        return {"detail": r.get("detail") or ""}
    raise KeyError(key)


async def run(source: str = "manual", only: list[str] | None = None, runner=None) -> bool:
    """Run every step in order. False when an update is already running."""
    if _lock.locked():
        return False
    runner = runner or _run_step
    async with _lock:
        st = state.get()
        now = datetime.now(UTC)
        status.update(running=True, source=source, started=now.isoformat(timespec="seconds"), finished=None,
                      steps=[{"key": k, "label": lab, "feeds": f, "state": "waiting"} for k, lab, f, _ in STEPS
                             if not only or k in only])
        tws = {k for k, *_, t in STEPS if t}
        try:
            for s in status["steps"]:
                status["step"] = s["key"]
                if s["key"] in tws and not _tws_up(st):
                    s.update(state="skipped", detail="TWS is not connected: start TWS, then update again")
                    continue
                s["state"] = "running"
                t0 = time.monotonic()
                try:
                    r = await runner(s["key"]) or {}
                    st_ = next((k for k in ("failed", "partial", "skipped") if r.get(k)), "done")
                    s.update(state=st_, detail=r.get(st_) or r.get("detail") or "")
                except HTTPException as e:
                    s.update(state="failed", detail=str(e.detail)[:200])
                except Exception as e:  # noqa: BLE001 - shown on the page, step by step (BUG-12)
                    log.exception("update step %s failed", s["key"])
                    s.update(state="failed", detail=f"{type(e).__name__}: {e}"[:200])
                s["secs"] = round(time.monotonic() - t0, 1)
        finally:
            status.update(running=False, step=None, finished=datetime.now(UTC).isoformat(timespec="seconds"))
            _meta_store().set_meta(META, json.dumps({k: status[k] for k in ("finished", "source", "steps")}))
    return True


def _meta_store():
    from trading_hub.api.market import store
    return store()


def _last(st) -> dict | None:
    raw = _meta_store().get_meta(META)
    return json.loads(raw) if raw else None


def next_auto(st, now: datetime | None = None) -> datetime | None:
    """When the next automatic update is due; any finished update (clicked or automatic) resets the clock."""
    c = cfg(st.settings)
    if not c["enabled"]:
        return None
    now = now or datetime.now(UTC)
    every = timedelta(minutes=c["open_min"] if clock.session_phase(now) in ("open", "last_hour") else c["closed_min"])
    last = _last(st) or {}
    fin = status["finished"] or last.get("finished")
    steps = status["steps"] or last.get("steps") or []
    if fin and _tws_up(st) and any(s.get("key") in _TWS_KEYS and s.get("state") == "skipped" for s in steps):
        return now  # the last update ran before TWS was up: update as soon as it connects, not an hour later
    if _tws_up(st) and not status["finished"] and not st.extras.get("risk"):
        return now  # the hub just started (the last run is from before the restart): nothing in memory to show yet
    return datetime.fromisoformat(fin) + every if fin else now


async def loop() -> None:
    """Checks once a minute whether an automatic update is due."""
    while True:
        try:
            st = state.get()
            nxt = next_auto(st)
            if nxt and datetime.now(UTC) >= nxt and not _lock.locked():
                await run("auto")
        except Exception:  # noqa: BLE001 - logged; the next minute tries again
            log.exception("scheduler tick failed")
        await asyncio.sleep(60)


def payload(st) -> dict:
    base = dict(status)
    if not base["steps"]:
        last = _last(st) or {}
        base.update(finished=last.get("finished"), source=last.get("source"), steps=last.get("steps") or [])
    nxt = next_auto(st)
    return {**base, "every": cfg(st.settings), "next_auto": nxt.isoformat(timespec="seconds") if nxt else None,
            "session": clock.session_phase()}
