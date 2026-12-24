"""Review tab API (C7: B6, G10a-d, I1, I2, I3, L5, M2). Look-only: nothing here can reach an order path.

Every GET takes `?demo=true` (synthetic data, never written to the hub database) and returns `status`
(ok / missing / running), `demo`, `as_of` and `source` (file, table and freshness of what it was built from).
Every state-changing route is POST and needs the X-Hub-Token header (core/security.py, BUG-16).
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field

from trading_hub import state
from trading_hub.core import security
from trading_hub.review import journal as JR
from trading_hub.review import scoreboard as SB
from trading_hub.review import service as SV
from trading_hub.review import store

router = APIRouter(prefix="/api/review", tags=["review"])
def _fresh_journal():
    """Every write here drops the cached journal, before and after it runs, so the next read shows the change."""
    SV.invalidate_journal()
    yield
    SV.invalidate_journal()


TOKEN = [Depends(security.require_token), Depends(_fresh_journal)]


def _ctx():
    st = state.get()
    return st, store.from_state(st)


def _jdb(body: dict | None):
    _st, db = _ctx()
    return SV.journal_db(db, bool((body or {}).get("demo")))


class NoteIn(BaseModel):
    key: str = Field(..., max_length=120)
    note: str = Field("", max_length=2000)
    demo: bool = False


class OptionStratIn(BaseModel):
    path: str | None = Field(None, max_length=500)
    rows: list[list] | None = None


class CallIn(BaseModel):
    mine: str | None = Field(None, pattern="^(quiet|normal|rough)$")
    demo: bool = False


# ------------------------------------------------------------------ journal (I1a-j) + L5
@router.get("/journal")
def get_journal(demo: bool = False) -> dict:
    st, db = _ctx()
    return SV.journal_payload(db, st.settings, demo, st.fresh)


@router.get("/journal/due")
def get_due(demo: bool = False) -> dict:
    st, db = _ctx()
    p = SV.journal_payload(db, st.settings, demo)
    return {"status": p["status"], "demo": demo, **(p.get("due") or {"due": [], "streak": None})}


@router.get("/journal/export")
def get_export(demo: bool = False) -> dict:
    """L5: everything typed into the Journal, as one JSON file."""
    return JR.export_manual(_jdb({"demo": demo}))


@router.post("/journal/import", dependencies=TOKEN)
def post_import(body: dict = Body(...)) -> dict:
    return JR.import_manual(_jdb(body), body)


@router.post("/journal/note", dependencies=TOKEN)
def post_note(b: NoteIn) -> dict:
    return JR.save_note(_jdb(b.model_dump()), b.key, b.note)


@router.post("/journal/settings", dependencies=TOKEN)
def post_settings(body: dict = Body(...)) -> dict:
    vals = {k: v for k, v in body.items() if k != "demo"}
    try:
        return JR.save_settings(_jdb(body), vals)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, f"settings are numbers: {exc}") from exc


def _need(body: dict, *keys):
    miss = [k for k in keys if not body.get(k)]
    if miss:
        raise HTTPException(422, f"missing: {', '.join(miss)}")


@router.post("/journal/tag", dependencies=TOKEN)
def post_tag(body: dict = Body(...)) -> dict:
    _need(body, "decision")
    return JR.save_tag(_jdb(body), body)


@router.post("/journal/ticket", dependencies=TOKEN)
def post_ticket(body: dict = Body(...)) -> dict:
    return JR.save_ticket(_jdb(body), body)


@router.post("/journal/ticket/delete", dependencies=TOKEN)
def post_ticket_delete(body: dict = Body(...)) -> dict:
    _need(body, "id")
    return JR.delete_ticket(_jdb(body), body["id"])


@router.post("/journal/override", dependencies=TOKEN)
def post_override(body: dict = Body(...)) -> dict:
    _need(body, "decision")
    return JR.save_override(_jdb(body), body)


@router.post("/journal/override/delete", dependencies=TOKEN)
def post_override_delete(body: dict = Body(...)) -> dict:
    _need(body, "id")
    return JR.delete_override(_jdb(body), body["id"])


@router.post("/journal/review", dependencies=TOKEN)
def post_review(body: dict = Body(...)) -> dict:
    _need(body, "decision")
    return JR.save_review(_jdb(body), body)


@router.post("/journal/plan", dependencies=TOKEN)
def post_plan(body: dict = Body(...)) -> dict:
    return JR.log_plan(_jdb(body), body.get("items"))


# ------------------------------------------------------------------ evidence (I2) + one-time OptionStrat import
@router.get("/evidence")
def get_evidence(demo: bool = False) -> dict:
    st, db = _ctx()
    return SV.evidence_payload(db, st.settings, demo)


@router.post("/optionstrat/import", dependencies=TOKEN)
def post_optionstrat(b: OptionStratIn) -> dict:
    """One-time import of OptionStrat history (OptionStrat is no longer used; no live link)."""
    if not b.path and not b.rows:
        raise HTTPException(422, "give the .xlsx path or the sheet rows")
    _st, db = _ctx()
    try:
        return SV.optionstrat_import(db, path=b.path, rows=b.rows)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


# ------------------------------------------------------------------ backtest (I3)
@router.get("/backtest")
def get_backtest(demo: bool = False) -> dict:
    _st, db = _ctx()
    return SV.backtest_payload(db, demo)


@router.post("/backtest/run", dependencies=TOKEN)
async def post_backtest(body: dict = Body(default={})) -> dict:
    st, db = _ctx()
    demo = bool(body.get("demo"))
    try:
        await asyncio.to_thread(SV.backtest_compute, db, demo)
    except Exception as exc:  # noqa: BLE001  reported, not hidden
        if not demo:
            st.fresh.failed("review_backtest", str(exc))
        raise HTTPException(409, f"backtest not run: {exc}") from exc
    if not demo:
        st.fresh.ok("review_backtest")
    return SV.backtest_payload(db, demo)


# ------------------------------------------------------------------ scoreboard (B6)
@router.get("/scoreboard")
def get_scoreboard(demo: bool = False) -> dict:
    st, db = _ctx()
    return SV.scoreboard_payload(db, st.settings, demo)


@router.get("/fall")
def get_fall() -> dict:
    """Each account's fall from its peak beside the level he typed (POST /api/risk/limits, key fall@ACCOUNT). It only warns."""
    st, db = _ctx()
    return SV.fall_payload(db, st.settings)


@router.post("/scoreboard/call", dependencies=TOKEN)
def post_call(b: CallIn) -> dict:
    """Your read of the week ahead for today's US session (scored once the week is known)."""
    return SV.jsonable(SB.save_call(_jdb(b.model_dump()), b.mine))


# ------------------------------------------------------------------ PV track records (G10a-d)
@router.get("/track")
def get_track(demo: bool = False, horizon: int = 20) -> dict:
    if horizon not in (5, 10, 20):
        raise HTTPException(422, "horizon is 5, 10 or 20")
    _st, db = _ctx()
    return SV.track_payload(db, demo, horizon)


# ------------------------------------------------------------------ signal and fill log (I6)
@router.get("/signals")
def get_signals(demo: bool = False) -> dict:
    _st, db = _ctx()
    return SV.signals_payload(db, demo)


# ------------------------------------------------------------------ Learn / Quiz (M2)
@router.get("/learn")
def get_learn(pattern: str = "BRK26", demo: bool = False) -> dict:
    from trading_hub.review.learning import LEARN_PATTERNS
    if pattern not in LEARN_PATTERNS:
        raise HTTPException(422, f"pattern is one of {', '.join(LEARN_PATTERNS)}")
    st, _db = _ctx()
    return SV.learn_payload(st, pattern, demo)


@router.get("/quiz")
def get_quiz(n: int = 10, seed: int = 7, demo: bool = False) -> dict:
    if not 1 <= n <= 50:
        raise HTTPException(422, "n is 1-50")
    st, _db = _ctx()
    return SV.quiz_payload(st, n, seed, demo)
