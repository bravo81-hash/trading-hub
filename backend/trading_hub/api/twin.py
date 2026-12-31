"""One hub, two computers (twin/): where the hub runs, the copy the other one keeps, and moving it over (N21)."""
from __future__ import annotations

import time

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub.core import security
from trading_hub.twin import keeper, link, role

router = APIRouter(prefix="/api/twin", tags=["twin"])
TOKEN = [Depends(security.require_token)]


@router.get("")
def get_view() -> dict:
    return keeper.view()


@router.post("/on", dependencies=TOKEN)
def post_on(body: dict = Body(default={})) -> dict:
    try:
        link.turn_on(body.get("name"))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:  # noqa: BLE001 - GitHub's own words
        raise HTTPException(502, link.why(e)) from e
    keeper.start()
    return keeper.view()


@router.post("/handout", dependencies=TOKEN)
def post_handout() -> dict:
    """The key, for the other computer. The same check as every other POST: his own page, or his own login over the private link."""
    try:
        return link.handout()
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/send", dependencies=TOKEN)
def post_send() -> dict:
    """A copy now."""
    k = keeper.current
    if k is None:
        raise HTTPException(409, "The two computers aren't linked")
    try:
        k.send()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, link.why(e)) from e
    return keeper.view()


@router.post("/move", dependencies=TOKEN)
def post_move() -> dict:
    """Give the hub to the other computer, if that one was there in the last 10 minutes."""
    k = keeper.current
    o = k.view()["other"] if k else None
    if not o:
        raise HTTPException(409, "The other computer hasn't joined yet")
    if not o["on"]:
        raise HTTPException(409, f"{o['name']} isn't on, so nothing was moved")
    try:
        who, sha = k.store.owner()
        if who is None or who["id"] != role.load()["id"]:
            raise HTTPException(409, "GitHub doesn't name this computer as the one with the hub yet: try again in half a minute")
        k.store.set_owner({**who, "want": {"id": role.load()["other"], "name": o["name"]}}, sha)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, link.why(e)) from e
    k._at["owner"] = -1e9
    return {**k.view(), "moving": True, "asked": time.time()}


@router.post("/send-here", dependencies=TOKEN)
def post_send_here() -> dict:
    """GitHub can't be asked, and he says that the other computer is off: tickets go to TWS from here. Ends when GitHub answers, or after two hours: then he is asked again."""
    if keeper.current is None or not role.holding():
        raise HTTPException(409, "The hub isn't on this computer")
    if not role.may_send():
        role.save(here=time.time())
    return keeper.view()


@router.post("/left-seen", dependencies=TOKEN)
def post_left_seen(body: dict = Body(...)) -> dict:
    role.save(left_seen=str(body.get("at") or "")[:40])
    return keeper.view()
