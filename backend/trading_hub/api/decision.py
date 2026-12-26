"""The day's one verdict (11 Dec 2026): what the header strip, Index and Session all show, from the decision snapshot.

GET /api/decision?account= -> the snapshot id, THE VIX reading, one size per structure family, one card per strategy
and the day's verdict. Read-only.
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool

from trading_hub import snapshot, state
from trading_hub.api.market import _clean

router = APIRouter(prefix="/api", tags=["decision"])


def payload(account: str | None = None) -> dict:
    st = state.get()
    snap = snapshot.get(st)
    d = snapshot.for_account(st, account, snap=snap)
    rd = snap.readiness if isinstance(snap.readiness, dict) else {}
    cards = []
    for c in d["cards"]:
        r = c.get("row") or {}
        cards.append({k: c.get(k) for k in ("id", "label", "group", "state", "why", "size", "engine", "warn")}
                     | {"what": f"{r['sym']} {r['strikes']} · {r['expiry']}" if r else None,
                        "score": None if not r or r.get("stale") else r.get("score"), "row_id": r.get("id")})
    return {"snapshot": snap.meta(), "vol": snap.vol, "verdict": d["verdict"], "families": d.get("families", snap.families), "cards": cards,
            "gates_now": d.get("gates_now"),
            "readiness": {k: rd.get(k) for k in ("size", "why", "risk", "base", "date", "asof", "missing", "error")},
            "window": d["check"]["window"]}


@router.get("/decision")
async def get_decision(account: str | None = None) -> dict:
    return _clean(await run_in_threadpool(payload, account))
