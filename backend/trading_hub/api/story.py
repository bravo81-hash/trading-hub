"""What happened to a trade: its steps, its replay and why it made or lost money (24 Dec 2026). Look-only."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from trading_hub import state
from trading_hub.review.service import jsonable
from trading_hub.story import service

router = APIRouter(prefix="/api/story", tags=["story"])


@router.get("")
def get_all(since: str = Query("entry", pattern="^(entry|close)$"), demo: bool = False) -> dict:
    """Every trade ONE knows, open and closed, with its result split into time, price, volatility and costs."""
    return jsonable(service.overview(state.get(), since, demo))


@router.get("/open")
def get_open(demo: bool = False) -> dict:
    """Every open trade's steps, days and split at once, without the daily risk graphs. The phone copy reads it."""
    return jsonable(service.open_ones(state.get(), demo))


@router.get("/closing")
def get_closing(demo: bool = False) -> dict:
    """I10: every closed trade against the most it could have made, and against holding on to its expiry."""
    return jsonable(service.closing(state.get(), demo))


@router.get("/one")
def get_one(key: str | None = Query(None, max_length=160), id: str | None = Query(None, max_length=160), demo: bool = False) -> dict:
    """One trade by ONE's key, or an open one by its id on Book > Manage."""
    out = service.story(state.get(), key, id, demo)
    if out is None:
        raise HTTPException(404, "this trade is not in ONE's report")
    return jsonable(out)
