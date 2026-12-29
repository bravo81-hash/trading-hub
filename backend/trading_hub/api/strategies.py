"""Ideas > Strategies (24 Dec 2026): every strategy the hub trades, on one example, and the ones it looked at and left out. Read-only."""
from __future__ import annotations

from fastapi import APIRouter

from trading_hub import state
from trading_hub.core import clock
from trading_hub.session.check import paused, watched
from trading_hub.stocks import service as SV  # noqa: N812
from trading_hub.strategies import library

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


@router.get("")
def get_strategies() -> dict:
    return SV.jsonable(library.build(clock.now_et(), tuple(paused(state.get().settings)), tuple(watched(state.get().settings))))
