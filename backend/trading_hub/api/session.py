"""Session tab routes: the guided last-hour workflow (Check, Manage, Enter, Stage & wrap).

Reads are GET and compose the other tabs' routes (session/service.py). The log is POST with the token. No order
path: entries become Stage tickets only through Index's existing "Send to Stage" (staging/, client 77, transmit off).
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from trading_hub import state
from trading_hub.api.market import _clean
from trading_hub.core import security
from trading_hub.session import service
from trading_hub.session import store as L

router = APIRouter(prefix="/api/session", tags=["session"])


def _acct(account: str | None) -> str:
    return account if account and account != "All" else "All"


@router.get("/check")  # step 1
async def get_check(account: str | None = None) -> dict:
    return _clean(await run_in_threadpool(service.check_payload, _acct(account)))


@router.get("/manage")  # step 2
async def get_manage(account: str | None = None) -> dict:
    return _clean(await run_in_threadpool(service.manage_payload, _acct(account)))


@router.get("/enter")  # step 3
async def get_enter(account: str | None = None) -> dict:
    def run():
        c = service.check_payload(_acct(account))
        return {**service.enter_payload(_acct(account), c["verdict"], c["strategies"]), "verdict": c["verdict"]}
    return _clean(await run_in_threadpool(run))


@router.get("/wrap")  # step 4
async def get_wrap(account: str | None = None) -> dict:
    return _clean(await run_in_threadpool(service.wrap_payload, _acct(account)))


@router.post("/log", dependencies=[Depends(security.require_token)])
def post_log(entry: dict = Body(...)) -> dict:
    """{kind: manage|entry, key, label, status, note?, account?, data?}. A skipped trade needs a note."""
    st = state.get()
    try:
        return {"status": "ok", "entry": L.put(st.con, st.lock, entry)}
    except L.LogError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/finish", dependencies=[Depends(security.require_token)])
def post_finish() -> dict:
    st = state.get()
    try:
        return {"status": "ok", "day": L.finish(st.con, st.lock)}
    except L.LogError as e:
        raise HTTPException(400, str(e)) from e
