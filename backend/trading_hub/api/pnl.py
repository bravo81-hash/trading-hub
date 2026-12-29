"""Risk & P&L tab API, P&L part (C2). Read-only: positions, account values, P&L and Flex statements only."""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub import kept_readings, state
from trading_hub.core import calendar as nyse
from trading_hub.core import clock, security
from trading_hub.core.tws import answer, nap
from trading_hub.pnl import flex, history, today
from trading_hub.positions.service import Aliases

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/pnl", tags=["pnl"])
CYCLE_S = 300
LIMIT_S = 120  # one whole read: past this it has failed (BUG-115)
_busy = asyncio.Lock()


def _store(st) -> history.Store:
    return history.Store(st.con, st.lock)


def _alias(st, known=()) -> Aliases:
    ids = [r["account"] for r in _store(st).q("SELECT DISTINCT account FROM account_daily")]
    return Aliases(st.settings.get("accounts"), list(known) + ids)


def seed(st) -> dict:
    """One-off import of the old apps' NAV history (settings pnl.seed_*). Each runs once, ever."""
    cfg = st.settings.get("pnl") or {}
    s = _store(st)
    out = {}
    if cfg.get("seed_od_db"):
        out["options-desk"] = s.seed_od(cfg["seed_od_db"])
    if cfg.get("seed_tm_nav_history"):
        out["TWS Matcher"] = s.seed_tm(cfg["seed_tm_nav_history"])
    return out


async def check_now() -> dict:
    st = state.get()
    ib = st.tws.ib if st.tws and st.tws.status.connected else None
    if ib is None:
        raise HTTPException(503, (st.tws.status.last_error if st.tws else None) or "TWS is not connected")
    async with _busy:
        try:
            res = await answer(today.collect(ib, _store(st), _alias(st, ib.managedAccounts() or [])), "the whole read", LIMIT_S)
        except Exception as exc:
            st.fresh.failed("ibkr_pnl", str(exc))
            raise HTTPException(502, f"IBKR P&L collection failed: {exc}") from exc
    st.extras["pnl_today"] = res
    await kept_readings.keep(st, "pnl_today", res)
    st.fresh.ok("ibkr_pnl")
    return res


async def flex_now() -> dict:
    st = state.get()
    res = await asyncio.to_thread(flex.run, _store(st), st.settings)
    if res.get("ok"):
        st.fresh.ok("ibkr_flex")
    elif res.get("pending"):
        st.fresh.pending("ibkr_flex", res["detail"])
    elif flex.key(st.settings):
        st.fresh.failed("ibkr_flex", res.get("error") or "failed")
    return res


async def _pause(step: float = 10) -> None:
    """Until the next cycle, or until a new connection to TWS: after a start, or when the computer slept and the link was lost
    and made again between two looks (25 Dec 2026)."""
    link = lambda: t.status.connected_at if (t := state.get().tws) and t.status.connected else None  # noqa: E731
    was = link()
    await nap(CYCLE_S, step, lambda: link() not in (None, was))


async def loop() -> None:
    """Every CYCLE_S: today's P&L while the session is open, one closing capture 15 minutes after the close,
    and the Flex statement once the last session's is due."""
    seeded = False
    closed_capture = None
    while True:
        st = state.get()
        try:
            if not seeded:
                seed(st)
                seeded = True
            now = datetime.now(UTC)
            phase = clock.session_phase(now)
            connected = bool(st.tws and st.tws.status.connected)
            sdate = today.session_date(now)
            after_close = now.isoformat() >= today.close_capture(sdate)
            if connected and (phase in ("open", "last_hour") or (after_close and closed_capture != sdate)):
                await check_now()
                if after_close:
                    closed_capture = sdate
            last = nyse.last_completed_session(now).isoformat()
            if flex.skip_reason(_store(st), st.settings, now, last) is None:
                await flex_now()
        except HTTPException:
            pass
        except Exception:
            log.exception("pnl cycle failed")
        await _pause()


@router.get("")
def get_pnl(weeks: int = 53) -> dict:
    """Today (from the last cycle; missing until one runs) and the history grid (from the database)."""
    st = state.get()
    s = _store(st)
    cfg = st.settings.get("pnl") or {}
    grid = history.grid(s, _alias(st), _config_flows(st), weeks=max(1, min(weeks, 260)))
    return {
        "freshness": {x["source"]: x for x in st.fresh.all() if x["source"] in ("ibkr_pnl", "ibkr_flex")},
        "today": _today(st.extras.get("pnl_today")),
        "history": grid,
        "calendar": history.calendar(s, _alias(st), grid),
        "flex": flex.info(s, st.settings),
        "seeded": {"options-desk": s.meta("seed_od") or None, "TWS Matcher": s.meta("seed_tm") or None},
        "configured_flows": len(cfg.get("cash_flows") or []),
    }


def _today(t: dict | None) -> dict | None:
    """The last reading. `old`: a newer session has begun since, so nothing may call it today's; it is then no reading of an open market either (BUG-191)."""
    if not t or t.get("session") == today.session_date(clock.now_et()):
        return t
    return {**t, "old": True, "in_session": False}


def _config_flows(st) -> list[dict]:
    """settings pnl.cash_flows use aliases ({date, account: MGN, amount}); stored rows use IDs."""
    ids = {k: str(v) for k, v in (st.settings.get("accounts") or {}).items()}
    # An unquoted YAML date loads as a date object; stored dates are ISO strings (Codex on #14).
    return [{**f, "date": str(f.get("date")), "account": ids.get(f.get("account"), f.get("account"))}
            for f in (st.settings.get("pnl") or {}).get("cash_flows") or []]


@router.post("/check", dependencies=[Depends(security.require_token)])
async def post_check() -> dict:
    return {"status": "ok", "today": await check_now()}


@router.post("/flex/token", dependencies=[Depends(security.require_token)])
async def post_flex_token(body: dict = Body(...)) -> dict:
    """Save a new IBKR Flex token (OS keyring, or the git-ignored data file where Windows offers none) and fetch with it at once. A token IBKR turns
    down is dropped again, so a typo can't replace one that works."""
    from trading_hub.phone.crypt import secret_get, secret_set
    token = str(body.get("token") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{8,128}", token):
        raise HTTPException(422, "That doesn't look like a Flex token: letters and digits only, no spaces.")
    before = secret_get("flex_token")
    secret_set("flex_token", token)
    if not flex.key(state.get().settings):
        secret_set("flex_token", before)
        raise HTTPException(409, "The query ID is missing: add pnl.flex.query_id to settings.local.yaml first.")
    res = await flex_now()
    if res.get("error"):
        secret_set("flex_token", before)
        raise HTTPException(502, f"Not saved: {res['error']}")
    return res


@router.post("/flex", dependencies=[Depends(security.require_token)])
async def post_flex() -> dict:
    """Fetch the IBKR Flex statement now. Read-only; the token stays in settings.local.yaml."""
    res = await flex_now()
    if res.get("error"):
        raise HTTPException(502, res["error"])
    return res
