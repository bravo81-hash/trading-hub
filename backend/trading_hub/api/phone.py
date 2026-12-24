"""Phone companion (phone/): sync status, set-up, pairing link and the inbox of notes written on the phone."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from starlette.concurrency import run_in_threadpool

from trading_hub.core import security
from trading_hub.phone import alerts, service

router = APIRouter(prefix="/api/phone", tags=["phone"])
TOKEN = [Depends(security.require_token)]


@router.get("/status")
def get_status() -> dict:
    c = service.configured()
    return {"config": c, "sync": service.status, "open_notes": len(service.inbox(200, open_only=True)),
            "ready": bool(c["repo"] and c["token"] and c["key"]),
            "how": ["Make a PRIVATE GitHub repository, for example hub-phone-sync (no README needed).",
                    "Make a fine-grained token: only that repository, permission Contents: read and write.",
                    "Paste the repository and token below and save. The hub makes the encryption key itself.",
                    "Press Pair phone and scan the code with the phone camera. Add the page to the home screen."]}


@router.post("/setup", dependencies=TOKEN)
def post_setup(body: dict = Body(...)) -> dict:
    try:
        out = service.setup(body.get("repo"), body.get("token"))
    except ValueError as e:
        raise HTTPException(422, str(e.args[0]) if e.args else "invalid") from e
    return {**out, **get_status()}


@router.post("/pair", dependencies=TOKEN)
def post_pair() -> dict:
    """POST (not GET): the answer holds the token and key, for the QR code only."""
    try:
        return service.pair_link()
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/sync", dependencies=TOKEN)
async def post_sync(force: bool = True) -> dict:
    return await run_in_threadpool(service.sync, force)


@router.post("/rotate-key", dependencies=TOKEN)
def post_rotate() -> dict:
    service.rotate_key()
    return {"ok": True, "note": "New key made. Pair the phone again."}


@router.get("/inbox")
def get_inbox(open_only: bool = False) -> dict:
    return {"notes": service.inbox(100, open_only=open_only)}


@router.post("/inbox/{note_id}", dependencies=TOKEN)
def post_inbox(note_id: str, body: dict = Body(default={})) -> dict:
    if not service.mark_done(note_id, bool(body.get("done", True))):
        raise HTTPException(404, "no such note")
    return {"ok": True}


@router.get("/alerts")
def get_alerts() -> dict:
    """His alert switches and hours, the phones that asked, and what was sent (N16)."""
    return alerts.view()


@router.post("/alerts", dependencies=TOKEN)
def post_alerts(body: dict = Body(...)) -> dict:
    try:
        alerts.save(body)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return alerts.view()


@router.post("/alerts/test", dependencies=TOKEN)
def post_alerts_test() -> dict:
    """One test message to his phones, at any hour: he asked for it."""
    if not alerts.phones():
        raise HTTPException(409, "No phone has asked for alerts yet: open the bell in the phone app first.")
    n = alerts.say({"title": "Test from the hub", "body": "Alerts reach this phone.", "tag": "hub-test"})
    if not n:
        raise HTTPException(502, alerts.status["last_error"] or "not sent")
    return {**alerts.view(), "why": f"Sent to {n} phone{'s' if n > 1 else ''}"}


@router.get("/preview")
def get_preview() -> dict:
    """The phone copy as it would be sent (decrypted), for checking on the PC. Local only, like every route."""
    try:
        return service.build()
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
