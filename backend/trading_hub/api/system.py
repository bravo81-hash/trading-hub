"""C9 System routes. Every state-changing route is POST with the token (BUG-16)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from trading_hub import state
from trading_hub.core import clock, security
from trading_hub.system import diag, report, settings_ui, share, update, updater

router = APIRouter(prefix="/api/system", tags=["system"])
TOKEN = [Depends(security.require_token)]


@router.get("/update")  # N3 / A14
def get_update() -> dict:
    return update.payload(state.get())


@router.post("/update", dependencies=TOKEN)
async def post_update(scope: str | None = None, steps: str | None = None, account: str | None = None) -> dict:
    """Start a refresh in the background; the page polls GET /update for each step.
    scope: quick | all | a tab (positions, risk, market, index, stocks, macro); steps: comma-separated step keys.
    Neither: the old "Update all" set."""
    try:
        keys = update.steps_for(scope, [k.strip() for k in steps.split(",") if k.strip()] if steps else None)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if update.status["running"]:
        queued = update.enqueue(keys)   # 9 Dec: join the running update instead of being dropped
        detail = (f"an update is running: {', '.join(queued)} queued next" if queued
                  else "an update is running and already covers this")
        return {"started": False, "queued": queued, "detail": detail, "step": update.status.get("step")}
    asyncio.get_running_loop().create_task(update.run("manual", only=keys, scope=scope or ("custom" if steps else None),
                                                      account=account))
    return {"started": True, "steps": keys}


@router.get("/line")  # 23 Dec 2026: the data line on every screen
def get_line() -> dict:
    from trading_hub.system import dataline
    return dataline.payload(state.get())


@router.get("/sources")  # 11 Dec: Settings → System → Data sources
def get_sources() -> dict:
    from trading_hub.system import sources
    return sources.payload(state.get())


@router.post("/sources/{source_id}/refresh", dependencies=TOKEN)
async def post_source_refresh(source_id: str, account: str | None = None) -> dict:
    """Refresh one source: runs (or queues) the update step that feeds it, the same path as Refresh all."""
    from trading_hub.system import sources
    try:
        step = sources.step_of(source_id)
    except KeyError as e:
        raise HTTPException(404, f"unknown source {source_id!r}") from e
    if not step:
        raise HTTPException(422, f"{source_id} refreshes by itself; it has no Refresh step")
    r = await post_update(steps=step, account=account)
    return {**r, "source": source_id, "step": step}


@router.get("/settings")  # N9, G15
def get_settings() -> dict:
    st = state.get()
    return {"fields": settings_ui.current(st.settings), "file": "settings.ui.yaml",
            "note": "Account IDs, tokens and passwords are not shown or edited here: they stay in settings.local.yaml or the OS keyring."}


@router.post("/settings", dependencies=TOKEN)
def post_settings(changes: dict = Body(...)) -> dict:
    st = state.get()
    try:
        new = settings_ui.save(st.settings, changes)
    except ValueError as e:
        raise HTTPException(422, " · ".join(f"{k}: {v}" for k, v in e.args[0].items())) from e
    st.settings.clear()
    st.settings.update(new)  # same dict object: every module reading state.get().settings sees the change
    return get_settings()


@router.get("/tws-test")  # F13
async def get_tws_test() -> dict:
    return await diag.test(state.get())


@router.get("/report/preview", response_class=HTMLResponse)  # L1
def report_preview() -> HTMLResponse:
    _, body = report.build(state.get())
    return HTMLResponse(body)


@router.post("/report/send", dependencies=TOKEN)
async def report_send() -> dict:
    r = await run_in_threadpool(report.send, state.get())
    if not r["ok"]:
        raise HTTPException(400, r["error"])
    return r


@router.post("/offline", dependencies=TOKEN)  # L4 / L2
async def post_offline(body: dict = Body(...)) -> HTMLResponse:
    """The encrypted offline file, as a download. The passphrase is used once and not kept."""
    from trading_hub.app import app
    st = state.get()
    try:
        html, info = await run_in_threadpool(share.build_offline, app, st.settings, str(body.get("passphrase") or ""))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    name = f"trading-hub_offline_{clock.now_et():%Y-%m-%d_%H%M}.html"
    return HTMLResponse(html, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                       "X-Views": str(info["views"]), "X-Missing": ",".join(info["missing"])})


@router.post("/public-site", dependencies=TOKEN)  # L3
async def post_public_site() -> dict:
    from trading_hub import config
    from trading_hub.app import app
    st = state.get()
    html, rep = await run_in_threadpool(share.build_public, app, st.settings)
    if html is None:
        raise HTTPException(409, rep["error"])
    out = config.root() / "site" / "build" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return {**rep, "file": "site/build/index.html"}


@router.get("/updater")  # N8
async def get_updater(fetch: bool = False) -> dict:
    return await run_in_threadpool(updater.check, fetch)


@router.post("/updater", dependencies=TOKEN)
async def post_updater() -> dict:
    r = await run_in_threadpool(updater.update)
    if not r.get("ok"):
        raise HTTPException(409, r.get("error") or "update refused")
    return r


@router.get("/about")
def get_about() -> dict:
    st = state.get()
    s = st.settings
    return {"version": "0.1.0", "demo": bool((s.get("risk") or {}).get("demo_inputs")),
            "staging_enabled": bool((s.get("staging") or {}).get("enabled")),
            "tws": {k: (s.get("tws") or {}).get(k) for k in ("host", "port", "read_client_id", "staging_client_id", "autoconnect")}}
