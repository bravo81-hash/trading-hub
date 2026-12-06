"""Stocks tab API (C6: E5, G1-G9, G13, G16, K7, K10). Look-only: nothing here can reach an order path.

Heavy work (bars, chains, IV sweep) runs on a worker thread; TWS reads borrow the app's one read-only
connection (core/tws.py, client 50) via `stocks.data.TwsReader`. State-changing routes are POST + token.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from trading_hub import state
from trading_hub.core import respcache, security
from trading_hub.review import options_journal as OJ
from trading_hub.review import pv_journal as PJ
from trading_hub.review import store as review_store
from trading_hub.stocks import data as D
from trading_hub.stocks import iv_auto as IVA
from trading_hub.stocks import russell
from trading_hub.stocks import service as SV
from trading_hub.stocks.paths import parse_pasted

router = APIRouter(prefix="/api/stocks", tags=["stocks"])
log = logging.getLogger(__name__)
_busy = asyncio.Lock()


class ScanIn(BaseModel):
    mode: str = Field("auto", pattern="^(auto|tws|free)$")      # G13 data-source radio
    lists: list[str] = []
    use_defaults: bool = True
    pasted: str = ""                                               # G13 paste tickers
    extra_text: dict[str, str] = {}                                # G13 uploaded TradingView export(s)
    force: bool = False                                            # G13 force full re-download
    r2000: bool = True
    asof: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    refresh_evidence: bool = False
    demo: bool = False


class StructurerIn(BaseModel):
    account: str = Field("MGN", pattern="^(MGN|SMSF)$")  # SMSF rules apply only to "SMSF" (Codex on #18)
    tickers: list[str] = []
    allowed_states: list[str] = []
    hide_held: bool = False
    demo: bool = False


class SweepIn(BaseModel):
    force: bool = False   # run now even outside the 10:00-16:00 ET window (quotes after the close are never saved)


def _ctx():
    st = state.get()
    S = SV.settings_for(st.settings)
    pos = SV.held_positions(S, st.extras.get("positions"))
    return st, S, pos, st.extras.setdefault("stocks", {})


def _pv_recorder(st):
    """G10a: every live scan logs its calls and fills the outcomes that became known (C7 Review reads them)."""
    def rec(_settings, picks, frames, analysed):
        return PJ.record(review_store.from_state(st), picks, frames, analysed)
    return rec


def _record_cards(st, out: dict, b: dict) -> dict:
    """G10b-d: log a live structurer run's cards (and ITM diagonals) and fill outcomes from the scan's bars.
    Never breaks the run: a failure is logged and reported."""
    if not out or out.get("demo"):
        return {}
    try:
        db = review_store.from_state(st)
        return {"cards": OJ.record(db, out), "income": OJ.record_income(db, out),
                "filled": OJ.fill_outcomes(db, getattr(b.get("res"), "frames", None) or {})}
    except Exception as exc:  # noqa: BLE001
        log.exception("structurer track record failed")
        return {"error": f"{type(exc).__name__}: {exc}"}


def _need_scan(box: dict) -> dict:
    b = box.get("scan")
    if not b:
        raise HTTPException(409, "No scan yet: run POST /api/stocks/scan first")
    return b


@router.get("/universes")
def get_universes() -> dict:
    _st, S, pos, _box = _ctx()
    return SV.universes(S, pos)


@router.get("/scan")
def get_scan(list: str = "all") -> dict:  # noqa: A002  (G16 list selector; filtering is in the UI)
    _st, _S, pos, box = _ctx()
    out = SV.scan_summary(box.get("scan"), pos)
    out["list"] = list if list in SV.SCAN_LISTS else "all"
    return out


@router.post("/scan", dependencies=[Depends(security.require_token)])
async def post_scan(body: ScanIn) -> dict:
    st, S, pos, box = _ctx()
    tws = D.reader_from_state(st, asyncio.get_running_loop()) if body.mode != "free" and not body.demo else None
    async with _busy:
        try:
            b = await asyncio.to_thread(SV.run_scan, S, pos, body.model_dump(), tws, st.fresh, None,
                                       None if body.demo else _pv_recorder(st))
        except Exception as exc:  # noqa: BLE001  reported, not hidden
            raise HTTPException(502, f"scan failed: {type(exc).__name__}: {exc}") from exc
    box["scan"] = b
    box.pop("restored", None)
    return SV.scan_summary(b, pos)


# ------------------------------------------------------------------ 5 Dec: Find ideas as one server-side job
class FindIn(BaseModel):
    account: str = Field("MGN", pattern="^(MGN|SMSF)$")
    demo: bool = False


_job: dict = {"state": "idle"}
_job_task: list = []      # keeps the running task referenced


def job_view() -> dict:
    j = dict(_job)
    if j.get("started"):
        j["secs"] = round((j.get("ended") or time.time()) - j["started"])
    return j


async def _run_find(body: FindIn) -> None:
    st, S, pos, box = _ctx()

    def prog(stage: str):
        def p(frac=None, msg="", *_a):
            try:
                _job.update(stage=stage, pct=max(0.0, min(1.0, float(frac or 0))), msg=str(msg or "")[:80])
            except (TypeError, ValueError):
                pass
        return p

    try:
        loop = asyncio.get_running_loop()
        tws = None if body.demo else D.reader_from_state(st, loop)
        scan_p = ScanIn(demo=body.demo, r2000=not body.demo).model_dump()
        async with _busy:
            _job.update(stage="scan", pct=0.0, msg="Reading bars")
            b = await asyncio.to_thread(SV.run_scan, S, pos, scan_p, tws, st.fresh, None,
                                        None if body.demo else _pv_recorder(st), prog("scan"))
        box["scan"] = b
        respcache.bump()
        sp = StructurerIn(account=body.account, demo=body.demo).model_dump()
        async with _busy:
            _job.update(stage="structures", pct=0.0, msg="Reading option chains")
            out = await asyncio.to_thread(SV.run_structurer, b, S, pos, sp, tws, st.fresh, prog("structures"))
            out["journal"] = await asyncio.to_thread(_record_cards, st, out, b)
        box["structurer"] = out
        box.pop("restored", None)
        await asyncio.to_thread(SV.save_last, box)
        _job.update(state="done", stage="done", pct=1.0, msg="", ended=time.time())
    except Exception as exc:  # noqa: BLE001 - shown on the page, not hidden
        log.exception("find ideas failed")
        _job.update(state="error", error=f"{type(exc).__name__}: {exc}", ended=time.time())
    finally:
        respcache.bump()


@router.post("/find", dependencies=[Depends(security.require_token)])
async def post_find(body: FindIn) -> dict:
    """Find ideas: the scan, then structures, as one job on the hub. Returns at once; poll GET /job.
    Pressing again while it runs joins the running job, and a page reload does not lose it."""
    if _job.get("state") != "running":
        _job.clear()
        _job.update(state="running", stage="queued", pct=0.0, msg="", started=time.time(), demo=body.demo,
                    account=body.account)
        _job_task[:] = [asyncio.get_running_loop().create_task(_run_find(body))]
    return job_view()


@router.get("/job")
def get_job() -> dict:
    return job_view()


@router.post("/refresh", dependencies=[Depends(security.require_token)])
async def post_refresh() -> dict:
    """Rebuild the Russell 2000 liquid slice (K7) now; the next scan uses it."""
    _st, S, _pos, _box = _ctx()
    async with _busy:
        sl, info = await asyncio.to_thread(russell.load_slice, S, True)
    return {"status": "ok", "n": len(sl.get("tickers") or []), **SV.jsonable(info)}


@router.get("/replay/{ticker}")
def get_replay(ticker: str, back: int = 0) -> dict:
    """G4: bar replay (0-30 bars back) and per-ticker detail."""
    _st, S, _pos, box = _ctx()
    if not 0 <= back <= 30:
        raise HTTPException(422, "back must be 0-30")
    return SV.replay(_need_scan(box), S, ticker, back)


@router.get("/evidence")
def get_evidence() -> dict:
    _st, _S, _pos, box = _ctx()
    return SV.evidence_table(box.get("scan"))


@router.get("/structurer")
def get_structurer() -> dict:
    _st, S, _pos, box = _ctx()
    return SV.structurer_view(box.get("structurer"), S)


@router.post("/structurer", dependencies=[Depends(security.require_token)])
async def post_structurer(body: StructurerIn) -> dict:
    st, S, pos, box = _ctx()
    b = _need_scan(box)
    tws = None if body.demo else D.reader_from_state(st, asyncio.get_running_loop())
    async with _busy:
        out = await asyncio.to_thread(SV.run_structurer, b, S, pos, body.model_dump(), tws, st.fresh)
        out["journal"] = await asyncio.to_thread(_record_cards, st, out, b)
    box["structurer"] = out
    box.pop("restored", None)
    await asyncio.to_thread(SV.save_last, box)
    return SV.structurer_view(out, S)


@router.get("/quick")
async def get_quick(tickers: str, account: str = Query("MGN", pattern="^(MGN|SMSF)$"), demo: bool = False) -> dict:
    """G7a: quick check of 1-5 tickers (read-only chains)."""
    st, S, pos, box = _ctx()
    b = box.get("scan") or {}
    tws = None if demo else D.reader_from_state(st, asyncio.get_running_loop())
    out = await asyncio.to_thread(SV.run_quick, b, S, pos, tickers, account, tws, demo)
    return {"status": out.get("status", "ok"), **SV.jsonable({k: v for k, v in out.items() if k != "positions"})}


@router.get("/diagonal")
def get_diagonal(only6: bool = False) -> dict:
    _st, S, _pos, box = _ctx()
    return SV.diagonal_finder(box.get("scan"), S, only6)


@router.get("/strategy-map")
def get_strategy_map(ticker: str | None = None) -> dict:
    """6 Dec 2026: chart state x IV regime map for one ticker (the structurer's own plan(), plus a causal 4-day trail)."""
    from trading_hub.stocks import strategy_map
    _st, S, _pos, box = _ctx()
    return SV.jsonable(strategy_map.build(box.get("scan"), box.get("structurer"), S, ticker))


@router.get("/hedge")
def get_hedge() -> dict:
    _st, _S, _pos, box = _ctx()
    return SV.hedge_view(box.get("structurer"))


@router.get("/held")
def get_held() -> dict:
    """G7c: held positions by ticker (aliases only), from the positions service."""
    _st, _S, pos, _box = _ctx()
    return SV.jsonable({k: v for k, v in pos.items()})


@router.get("/roll")
def get_roll() -> dict:
    _st, _S, _pos, box = _ctx()
    return SV.roll_view(box.get("structurer"))


@router.get("/events")
async def get_events(tickers: str) -> dict:
    """G8: earnings / ex-dividend dates (Yahoo, ET)."""
    _st, S, _pos, _box = _ctx()
    names = parse_pasted(tickers)[:40]
    return await asyncio.to_thread(SV.events, S, names)


@router.get("/iv")
def get_iv(ticker: str | None = None) -> dict:
    _st, S, _pos, box = _ctx()
    return SV.iv_view(S, box.get("scan"), ticker)


@router.post("/iv-sweep", dependencies=[Depends(security.require_token)])
def post_iv_sweep(body: SweepIn) -> dict:
    """E5: start today's Yahoo IV sweep in the background (resumable, rate limited)."""
    st, S, _pos, box = _ctx()
    b = box.get("scan")
    if body.force:
        tickers, hv, spots = IVA.universe(S, b)
        day = IVA.sweep_day()
        with IVA._LOCK:  # one sweep at a time, forced or automatic (Codex on #18)
            th = IVA._STATE.get("thread")
            if th is not None and th.is_alive():
                return {"status": "already running", **SV.jsonable(IVA.status(S, b))}

            def work():
                try:
                    r = IVA.run_sweep(S, day, tickers, hv, spots)
                    st.fresh.ok("iv_sweep", f"{r.get('saved', 0)} saved")
                except Exception as exc:  # noqa: BLE001
                    st.fresh.failed("iv_sweep", f"{type(exc).__name__}: {exc}")
                finally:
                    IVA._STATE["running"] = False
            th = threading.Thread(target=work, name="stocks-iv-sweep", daemon=True)
            IVA._STATE.update(thread=th, day=day, running=True)
            th.start()
        return {"status": "started", **SV.jsonable(IVA.status(S, b))}
    return SV.jsonable(IVA.maybe_start(S, b))


async def iv_loop() -> None:
    """E5: the automatic daily IV sweep (PV's status chip did this from the page). Once a minute: start today's sweep
    when it is due (inside the ET window, nothing running, cool-down over); outside the window nothing starts.
    First (5 Dec) it restores the last ideas from disk, so a hub restart does not empty the Ideas tab."""
    try:
        box = state.get().extras.setdefault("stocks", {})
        if await asyncio.to_thread(SV.load_last, box):
            respcache.bump()
    except Exception:  # noqa: BLE001 - logged; the tab then waits for Find ideas as before
        log.exception("restoring the last ideas failed")
    while True:
        try:
            _st, S, _pos, box = _ctx()
            await asyncio.to_thread(IVA.tick, S, box.get("scan"))
        except Exception:  # noqa: BLE001 - logged; the next minute tries again
            log.exception("IV sweep tick failed")
        await asyncio.sleep(60)


# ---------------------------------------------------------------------------------------------- 4 Dec: one ideas list
def _tws_iv(st):
    """Latest IBKR 1-year IV stats per ticker from the Risk cycle's iv_daily table (None when never fetched)."""
    import json as _json

    def get(sym: str) -> dict | None:
        try:
            with st.lock:
                row = st.con.execute("SELECT data FROM iv_daily WHERE symbol=? ORDER BY day DESC LIMIT 1", (sym,)).fetchone()
        except Exception:  # noqa: BLE001 - table missing before the first Risk cycle
            return None
        return _json.loads(row[0]) if row else None
    return get


@router.get("/ideas")
def get_ideas() -> dict:
    from trading_hub.stocks import ideas
    st, _S, pos, box = _ctx()
    view = SV.scan_summary(box.get("scan"), pos) if box.get("scan") else None
    out = SV.jsonable(ideas.build(box.get("scan"), box.get("structurer"), view, _tws_iv(st)))
    if box.get("restored") and isinstance(out, dict):
        out["restored"] = True     # kept from before the last hub restart
    return out


@router.get("/ideas/graph")
def get_ideas_graph(ticker: str, i: int = Query(0, ge=0, le=10)) -> dict:
    from trading_hub.api.market import _clean
    from trading_hub.stocks import ideas
    _st, _S, _pos, box = _ctx()
    return _clean(ideas.graph(box.get("structurer"), ticker.upper(), i))



@router.get("/exit-plan")
def get_exit_plan(ticker: str = Query(..., pattern=r"^[A-Za-z0-9.\-^=]{1,12}$"), state: str | None = Query(None, max_length=40)) -> dict:
    """The exit plan (stop, trail or target, size) and the driver map for one scanned ticker. Advice only."""
    from trading_hub.index.service import store_of
    from trading_hub.stocks import exits
    st, S, _pos, box = _ctx()
    return SV.jsonable(exits.idea_plan(ticker.upper(), box.get("scan"), S, store_of(st), state))


@router.get("/held-plans")
def get_held_plans() -> dict:
    """One row per held stock/ETF: status (act / review / hold), the exit line, short-put flags and drivers."""
    from trading_hub.index.service import store_of
    from trading_hub.stocks import exits
    st, S, pos, box = _ctx()
    return SV.jsonable(exits.held_plans(pos, box.get("scan"), S, store_of(st)))


# ------------------------------------------------------------------ macro & commodities (docs/research/MACRO.md)
def _macro_getter(S, store):
    from trading_hub.stocks import exits
    cache: dict = {}

    def get(sym: str):
        if sym not in cache:
            df = None
            for src in ("yfinance", "tws"):
                df = D.read_cache(S, src, sym)
                if df is not None and len(df):
                    break
            if (df is None or not len(df)) and store is not None:
                df = exits._bars_from_store(store, sym)
            cache[sym] = df if df is not None and len(df) else None
        return cache[sym]
    return get


@router.get("/macro")
def get_macro() -> dict:
    """Macro/commodity ETFs on the weekly rules, their drivers, and how concentrated the book is. Advice only."""
    from trading_hub.index.service import store_of
    from trading_hub.stocks import macro
    st, S, _pos, _box = _ctx()
    out = macro.build(_macro_getter(S, store_of(st)), st.extras.get("risk"), st.extras.get("positions"))
    return SV.jsonable(out)


@router.post("/macro/refresh", dependencies=[Depends(security.require_token)])
async def post_macro_refresh() -> dict:
    """Download (or top up) daily bars for the macro universe, its drivers and the sector ETFs from Yahoo."""
    from trading_hub.stocks import macro
    st, S, _pos, _box = _ctx()
    if _busy.locked():
        raise HTTPException(409, "Another Stocks job is running: try again in a minute")
    async with _busy:
        frames, errs = await asyncio.to_thread(D.fetch_yfinance, S, macro.needed())
    if frames:
        st.fresh.ok("stocks_bars", "yfinance")
    else:
        st.fresh.failed("stocks_bars", "; ".join(f"{k}: {v}" for k, v in list(errs.items())[:3]) or "no bars")
    return {"status": "ok" if frames else "failed", "got": len(frames), "failed": errs}
