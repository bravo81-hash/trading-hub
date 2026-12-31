"""Positions tab API (C1). Read-only: nothing here talks to an order path."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse

from trading_hub import kept_readings, state
from trading_hub.core import calendar, clock, security
from trading_hub.core.tws import answer, nap
from trading_hub.positions import import_store, one_reader, report_in, service, settlement, snapshots, structures

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/positions", tags=["positions"])
CYCLE_S = 30  # TM's daemon cadence
LIMIT_S = 120  # one whole read: past this it has failed, says so, and the next one starts afresh (BUG-115)
# Keep cycling this long after the equity close. SPX/RUT options trade to 16:15, commission reports
# trail the fills, and IBKR's end-of-day advisor allocations land about 16:50 ET. The loop used to stop
# at 16:00, so 16:13 SPX fills never reached the ONE import file (18 Dec 2026).
AFTER_CLOSE = timedelta(hours=1)
_busy = asyncio.Lock()
DEAF = 2           # reads without an answer, and no good one between them, before the hub hangs up and connects again
_unanswered = 0
_looked: tuple | None = None      # the newest ONE report that was compared with IBKR, and when it was saved
_told: tuple | None = None        # the newest one the book was built from without TWS


def _ib(st):
    if not st.tws or not st.tws.status.connected or st.tws.ib is None:
        return None
    return st.tws.ib


async def check_now() -> dict:
    """Run one cycle. Raises 503 when TWS isn't connected (no IBKR = nothing to check against)."""
    st = state.get()
    ib = _ib(st)
    if ib is None:
        raise HTTPException(503, (st.tws.status.last_error if st.tws else None) or "TWS is not connected")
    global _unanswered
    kv = service.Kv(st.con, st.lock)
    async with _busy:
        try:
            res = await answer(service.run_cycle(ib, st.settings, kv, settlement.PrintCache(st.con, st.lock)), "the whole read", LIMIT_S)
        except Exception as exc:  # noqa: BLE001  reported, not hidden
            st.fresh.failed("ibkr_positions", str(exc))
            _unanswered += isinstance(exc, TimeoutError)      # another error says nothing about TWS answering: only a good read clears it
            if _unanswered >= DEAF:
                _unanswered = 0
                await st.tws.renew()
            raise HTTPException(502, f"IBKR snapshot failed: {exc}") from exc
        _unanswered = 0
        st.extras["one_import_error"] = service.save_imports(res, st.settings, kv)
    from trading_hub import snapshot
    before = (st.extras.get("positions") or {}).get("one")
    prev_fp = snapshot.positions_fingerprint(st.extras.get("positions"))
    new_fp = snapshot.positions_fingerprint(res)
    st.extras["positions"] = res
    await kept_readings.keep(st, "positions", res)
    if prev_fp != new_fp:
        snapshot.bump_input(st, "positions")
    st.fresh.ok("ibkr_positions")
    if res.get("one"):
        st.fresh.ok("one_report", res["one"]["file"])
    else:
        st.fresh.failed("one_report", res.get("one_error") or "no ONE report")
    from trading_hub.api import risk
    if res.get("one") and _which(res["one"]) != _which(before) or risk.late_fills(st):
        await risk.retell(st)
    return res


def _which(one: dict | None) -> tuple | None:
    return (one.get("file"), one.get("modified_at")) if one else None


def _report(st) -> tuple | None:
    """The newest ONE report and when it was saved. He writes his trades down after the close, when nothing else is read any more, so this is looked at all day (C28)."""
    path = one_reader.find_default_csv(service.config(st.settings)["one_export_dirs"])
    if not path:
        return None
    return path, os.path.getmtime(path)


async def _turn(st) -> None:
    """One look: read IBKR when it is time or when he saved a report. With TWS closed by then the book takes the report in with the last prices it has,
    and the comparison with IBKR is made as soon as TWS is back: until 29 Dec 2026 such a report was never looked at again (BUG-179)."""
    global _looked, _told
    mark = await asyncio.to_thread(_report, st)
    new = mark is not None and mark != _looked
    if _ib(st) is not None:
        if cycle_due() or new:
            await check_now()
            _looked = mark
    elif new and mark != _told:
        from trading_hub.api import risk
        if await risk.retell(st):       # a report ONE was still writing is looked at again
            _told = mark


def cycle_due(now: datetime | None = None) -> bool:
    """True from the 09:30 ET open until AFTER_CLOSE past the close (13:00 on early closes)."""
    t = clock.now_et(now)
    op, close = calendar.session_open(t.date()), calendar.session_close(t.date())
    return op is not None and close is not None and op <= t < close + AFTER_CLOSE


async def loop() -> None:
    """A14: refresh every CYCLE_S while TWS is connected, from the open until AFTER_CLOSE past the close."""
    while True:
        try:
            await _turn(state.get())
        except HTTPException:
            pass
        except Exception:  # noqa: BLE001
            log.exception("positions cycle failed")
        await nap(CYCLE_S)


@router.get("")
def get_positions() -> dict:
    """The last cycle's result. Missing until the first cycle runs; never an empty book."""
    st = state.get()
    res = st.extras.get("positions")
    return {"status": "ok" if res else "missing",
            "freshness": {s["source"]: s for s in st.fresh.all() if s["source"] in ("ibkr_positions", "one_report")},
            "saved_imports": _saved_imports(st),   # outside result: yesterday's files show before today's first cycle
            "result": service.public(res)}


def _saved_imports(st) -> dict:
    folder = service.config(st.settings)["one_import_dir"]
    home = os.path.expanduser("~")
    # where he finds them: "~/Downloads/..." under his home folder, only the folder's own name when it is anywhere else
    shown = folder and (folder.replace(home, "~", 1) if folder.startswith(home) else os.path.basename(folder.rstrip("/\\")))
    from trading_hub.twin import keeper, role
    me, k = role.load() if role.on() else None, keeper.current
    return {"on": me["name"] if me else None, "also": ((k and k.other) or {}).get("name") if me and not me.get("peer") else None,      # only the PC can fetch them
            "folder": shown or None, "keep_days": import_store.KEEP_DAYS,
            "error": st.extras.get("one_import_error"), "files": import_store.listing(folder),
            "read": bool(folder) and os.path.isdir(folder)}


@router.get("/saved")
def get_saved() -> dict:
    """The list alone: the computer that waits asks for it once a minute (twin/imports.py)."""
    return _saved_imports(state.get())


@router.get("/saved/{name}", response_class=PlainTextResponse, dependencies=[Depends(security.reading_token)])
def saved_import(name: str) -> PlainTextResponse:
    """One automatically saved ONE import file, today's or an earlier day's."""
    text = import_store.read(service.config(state.get().settings)["one_import_dir"], name)
    if text is None:
        raise HTTPException(404, f"No saved file {name}")
    return PlainTextResponse(text, media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/check", dependencies=[Depends(security.require_token)])
async def post_check() -> dict:
    """Check now (A15, BUG-16: POST with token, not GET)."""
    return {"status": "ok", "result": service.public(await check_now())}


@router.post("/one-report", dependencies=[Depends(security.require_token)])
async def post_one_report(request: Request) -> dict:
    """A ONE export from another computer: the file as the body, its name and time (Unix seconds) in the query. Read at once
    when TWS is connected, else with the next cycle."""
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > report_in.MAX_BYTES:
            break
    try:
        when = float(request.query_params.get("modified") or 0) or None
    except ValueError:
        when = None
    try:
        path = await asyncio.to_thread(report_in.save, request.query_params.get("name") or "", body, when)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    read = True
    try:
        await check_now()
    except HTTPException:
        read = False
    return {"status": "ok", "file": path.name, "read": read}


@router.get("/import/{alias}.csv", response_class=PlainTextResponse, dependencies=[Depends(security.reading_token)])
def import_file(alias: str) -> PlainTextResponse:
    """ONE import file for one account (A9). Refused when the snapshot is stale (A11)."""
    st = state.get()
    res = st.extras.get("positions")
    try:
        raw = service.fresh_raw(res, st.settings)
    except snapshots.StaleSnapshotError as exc:
        raise HTTPException(409, str(exc)) from exc
    meta = next((f for f in res["import_files"] if f["account"] == alias), None)
    if meta is None or not meta["rows"]:
        # ONE rejects a header-only file, so none is offered
        raise HTTPException(404, f"No option fills today for {alias}")
    cfg = service.config(st.settings)
    body = service.import_csv(raw, service.Aliases.for_snapshot(st.settings.get("accounts"), raw), alias, cfg["flex_timezone"])
    return PlainTextResponse(body, media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{meta["file_name"]}"'})


@router.get("/held")
def held() -> dict:
    """Held tickers for other tabs (Stocks "Already held" badge, A13 conflict check). Missing until a cycle runs."""
    res = state.get().extras.get("positions")
    if not res:
        return {"status": "missing", "captured_at": None, "tickers": None}
    tickers = {t: {**e, "badge": structures.badge(e)} for t, e in res["held"].items()}
    return {"status": "ok", "captured_at": res["captured_at"], "tickers": tickers}
