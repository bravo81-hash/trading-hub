"""Stocks tab API (C6: E5, G1-G9, G13, G16, K7, K10). Look-only: nothing here can reach an order path.

Heavy work (bars, chains, IV sweep) runs on a worker thread; TWS reads borrow the app's one read-only
connection (core/tws.py, client 50) via `stocks.data.TwsReader`. State-changing routes are POST + token.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from trading_hub import state
from trading_hub.core import clock, respcache, security
from trading_hub.review import options_journal as OJ
from trading_hub.review import pv_journal as PJ
from trading_hub.review import signals_loop
from trading_hub.review import store as review_store
from trading_hub.risk import inputs as risk_inputs
from trading_hub.stocks import carry, cash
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
    signals_loop.on_ideas(st, out)   # I6: the forward log; it reports its own failures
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
        raise HTTPException(409, "No scan yet: press Find ideas on Ideas → Stocks")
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


# 8 Dec: measured on the trading PC (501 names, workers=1): scan ~605 s, structures ~445 s. Each finished run replaces
# these with its own times, so the ETA follows the PC.
STAGE_SECS_DEFAULT = {"scan": 605.0, "structures": 445.0}
STAGE_ORDER = ("scan", "structures")
_FIND_META = "stocks:find_secs"


def _stage_secs() -> dict:
    from trading_hub.api.market import store as mstore
    try:
        got = json.loads(mstore().get_meta(_FIND_META) or "{}")
    except (ValueError, TypeError):
        got = {}
    return {k: float(got.get(k) or v) for k, v in STAGE_SECS_DEFAULT.items()}


def _save_stage_secs(secs: dict) -> None:
    from trading_hub.api.market import store as mstore
    try:
        mstore().set_meta(_FIND_META, json.dumps({k: round(v, 1) for k, v in secs.items()}))
    except Exception:  # noqa: BLE001 - an ETA hint, never worth failing the job over
        log.warning("could not save Find ideas stage times", exc_info=True)


def eta_secs(stage: str | None, pct: float | None, typical: dict) -> float | None:
    """Seconds left: the rest of this stage at its typical length, plus the stages after it."""
    if stage not in STAGE_ORDER:
        return None if stage != "queued" else sum(typical.values())
    i = STAGE_ORDER.index(stage)
    left = typical[stage] * (1.0 - max(0.0, min(1.0, float(pct or 0))))
    return round(left + sum(typical[s] for s in STAGE_ORDER[i + 1:]))


def job_view() -> dict:
    j = dict(_job)
    if j.get("started"):
        j["secs"] = round((j.get("ended") or time.time()) - j["started"])
    typ = _stage_secs() if j.get("state") == "running" or not j else None
    if j.get("state") == "running":
        j["eta_s"] = eta_secs(j.get("stage"), j.get("pct"), typ)
        j["typical_s"] = round(sum(typ.values()))
    j.pop("stage_t", None)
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
        t_scan = time.time()
        async with _busy:
            _job.update(stage="scan", pct=0.0, msg="Reading bars")
            b = await asyncio.to_thread(SV.run_scan, S, pos, scan_p, tws, st.fresh, None,
                                        None if body.demo else _pv_recorder(st), prog("scan"))
        box["scan"] = b
        respcache.bump()
        sp = StructurerIn(account=body.account, demo=body.demo).model_dump()
        t_st = time.time()
        async with _busy:
            _job.update(stage="structures", pct=0.0, msg="Reading option chains")
            out = await asyncio.to_thread(SV.run_structurer, b, S, pos, sp, tws, st.fresh, prog("structures"))
            out["at_iso"] = clock.now_et().isoformat(timespec="seconds")
            out["journal"] = await asyncio.to_thread(_record_cards, st, out, b)
        box["structurer"] = out
        box.pop("restored", None)
        await asyncio.to_thread(SV.save_last, box)
        await asyncio.to_thread(carry.save, box, S)       # for the other computer
        _job.update(state="done", stage="done", pct=1.0, msg="", ended=time.time())
        if not body.demo:
            _save_stage_secs({"scan": t_st - t_scan, "structures": time.time() - t_st})
    except Exception as exc:  # noqa: BLE001 - shown on the page, not hidden
        log.exception("find ideas failed")
        _job.update(state="error", error=f"{type(exc).__name__}: {exc}", ended=time.time())
        if not body.demo:   # 8 Dec 2026: the Chains chip turns red with the reason instead of quietly ageing
            st.fresh.failed("yahoo_chains", f"Find ideas failed at {_job.get('stage') or 'start'}: {type(exc).__name__}: {exc}")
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


async def refresh_held_chains(account: str = "MGN") -> dict:
    """The held names' chains only (update step held_chains). While Find ideas runs it is skipped: that run re-reads
    every chain, held names included, when it reaches its structures stage."""
    st, S, pos, box = _ctx()
    if _job.get("state") == "running":
        return {"skipped": "Find ideas is running; it refreshes the held chains when it finishes"}
    tws = D.reader_from_state(st, asyncio.get_running_loop())
    async with _busy:
        r = await asyncio.to_thread(SV.refresh_held, box, S, pos, account, tws, st.fresh)
        await asyncio.to_thread(carry.save, box, S)
    respcache.bump()
    return r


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


@router.get("/latest-bar/{ticker}")
async def get_latest_bar(ticker: str) -> dict:
    """11 Dec 2026: the ticker drawer asks TWS (read-only client) for the newest daily bar when it opens. A bar newer
    than the scan's is kept for the chart (replay back=0); its close is checked against the call's invalidation."""
    import pandas as pd
    st, S, _pos, box = _ctx()
    b = _need_scan(box)
    t = ticker.upper()
    if t not in (b.get("analysed") or {}):
        return {"status": "missing", "ticker": t, "note": f"{t} is not in the last scan."}
    f = b["analysed"][t][0]
    scan_last = str(pd.Timestamp(f.index[-1]).date()) if len(f) else None
    bar, note = None, None
    tws = getattr(st, "tws", None)
    if tws and getattr(tws.status, "connected", False) and getattr(tws, "ib", None) is not None:
        try:
            bar = await D.tws_latest_daily(tws.ib, t)
        except Exception as e:  # noqa: BLE001 - shown in the drawer, never hidden
            note = f"TWS bar not read: {type(e).__name__}: {e}"[:160]
    else:
        note = "TWS not connected: showing the scan's candles only"
    try:
        pick = SV.jsonable(await asyncio.to_thread(SV.pipeline.replay_pick, b, S, t, 0))
    except Exception:  # noqa: BLE001
        pick = None
    v = SV.latest_bar_view(scan_last, bar, pick)
    if v["newer"]:
        box["scan"].setdefault("live_bars", {})[t] = bar
    return {"status": "ok", "ticker": t, "note": note, **SV.jsonable(v)}


@router.get("/evidence")
def get_evidence() -> dict:
    _st, _S, _pos, box = _ctx()
    return SV.evidence_table(box.get("scan"))


@router.get("/structurer")
def get_structurer() -> dict:
    _st, S, _pos, box = _ctx()
    return SV.structurer_view(box.get("structurer"), S, box.get("scan"))


@router.post("/structurer", dependencies=[Depends(security.require_token)])
async def post_structurer(body: StructurerIn) -> dict:
    st, S, pos, box = _ctx()
    b = _need_scan(box)
    tws = None if body.demo else D.reader_from_state(st, asyncio.get_running_loop())
    async with _busy:
        out = await asyncio.to_thread(SV.run_structurer, b, S, pos, body.model_dump(), tws, st.fresh)
        out["at_iso"] = clock.now_et().isoformat(timespec="seconds")
        out["journal"] = await asyncio.to_thread(_record_cards, st, out, b)
    box["structurer"] = out
    box.pop("restored", None)
    await asyncio.to_thread(SV.save_last, box)
    return SV.structurer_view(out, S, b)


@router.get("/quick")
async def get_quick(tickers: str, account: str = Query("MGN", pattern="^(MGN|SMSF)$"), demo: bool = False) -> dict:
    """G7a: quick check of 1-5 tickers (read-only chains)."""
    st, S, pos, box = _ctx()
    b = box.get("scan") or {}
    tws = None if demo else D.reader_from_state(st, asyncio.get_running_loop())
    out = await asyncio.to_thread(SV.run_quick, b, S, pos, tickers, account, tws, demo)
    quick = box.setdefault("quick", {})       # Stage looks a card's quotes up here (ticket_prices.py)
    for r in out.get("rows") or []:
        quick[r["cs"]["ticker"]] = r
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
                    st.fresh.ok("iv_sweep", f"{r.get('saved', 0)} saved", as_of=day)
                except Exception as exc:  # noqa: BLE001
                    st.fresh.failed("iv_sweep", f"{type(exc).__name__}: {exc}")
                finally:
                    IVA._STATE["running"] = False
            th = threading.Thread(target=work, name="stocks-iv-sweep", daemon=True)
            IVA._STATE.update(thread=th, day=day, running=True)
            th.start()
        return {"status": "started", **SV.jsonable(IVA.status(S, b))}
    return SV.jsonable(IVA.maybe_start(S, b, on_done=_iv_done(st)))


def _iv_done(st):
    """11 Dec: the automatic IV sweep records its freshness like the forced one (the chip said "never" before)."""
    def done(r, exc):
        try:
            if exc is not None:
                st.fresh.failed("iv_sweep", f"{type(exc).__name__}: {exc}")
            else:
                st.fresh.ok("iv_sweep", f"{(r or {}).get('saved', 0)} saved", as_of=IVA.sweep_day())
        except Exception:  # noqa: BLE001 - freshness never breaks the sweep
            log.exception("iv_sweep freshness failed")
    return done


async def iv_loop() -> None:
    """E5: the automatic daily IV sweep (PV's status chip did this from the page). Once a minute: start today's sweep
    when it is due (inside the ET window, nothing running, cool-down over); outside the window nothing starts.
    First (5 Dec) it restores the last ideas from disk, so a hub restart does not empty the Ideas tab."""
    try:
        _st, S, _pos, box = _ctx()
        if await asyncio.to_thread(SV.load_last, box, None, S):
            respcache.bump()
    except Exception:  # noqa: BLE001 - logged; the tab then waits for Find ideas as before
        log.exception("restoring the last ideas failed")
    while True:
        try:
            _st, S, _pos, box = _ctx()
            await asyncio.to_thread(IVA.tick, S, box.get("scan"), on_done=_iv_done(_st))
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


def _market_marks(st) -> dict:
    """What today's market says against each structure (C37), from the one snapshot. Unreadable: said on every card that needs it."""
    from trading_hub import snapshot
    from trading_hub.risk import switch
    try:
        return snapshot.get(st).marks or {}
    except Exception:  # noqa: BLE001
        log.exception("ideas: decision snapshot unavailable")
        return switch.marks({"step": "unknown", "why": "the hub's reading of today failed"})


@router.get("/ideas")
def get_ideas() -> dict:
    from trading_hub.stocks import ideas
    st, _S, pos, box = _ctx()
    view = SV.scan_summary(box.get("scan"), pos) if box.get("scan") else None
    out = SV.jsonable(ideas.build(box.get("scan"), box.get("structurer"), view, _tws_iv(st), market=_market_marks(st)))
    cash.on_cards(risk_inputs.current(st), [c for r in out.get("rows") or [] for c in (r["best"], *r["alts"])])
    if box.get("restored") and isinstance(out, dict):
        out["restored"] = True     # kept from before the last hub restart
    if isinstance(out, dict) and out.get("status") == "ok":
        out.update(built_freshness((box.get("structurer") or {}).get("at_iso"), bool(box.get("restored")),
                                   last_bar=(box.get("scan") or {}).get("last_bar")))
        out["charts_old"] = SV.old_charts(box.get("scan"))
    return out


def built_freshness(at_iso: str | None, restored: bool = False, now=None, last_bar=None) -> dict:
    """8 Dec: Ideas built before the last finished US session's date are stale. A build kept from before a restart
    with no time on it (older builds) counts as stale too: its age can't be shown, so it isn't called fresh.
    11 Dec (freshness audit): the build's DATE is not enough. A build at 05:32 ET on 10 Dec has the 9 Dec close as its
    newest candle, yet its date matched the last session, so it read as fresh all day. With the scan's last bar known,
    staleness is judged by the bar: behind the last completed session = stale, with how many sessions behind."""
    from trading_hub.core import calendar as nyse
    from trading_hub.core import clock
    last = nyse.last_completed_session(now).isoformat()
    lb = str(last_bar)[:10] if last_bar is not None and str(last_bar) not in ("", "NaT", "None") else None
    behind = clock.sessions_behind(lb, now) if lb else None
    if behind is not None:
        stale = behind > 0
    else:
        stale = (at_iso[:10] < last) if at_iso else restored
    # 11 Dec (one verdict): in market hours the ideas must hold TODAY's forming bar. Judged against the last finished
    # session alone, yesterday's candle read "fresh" all session (XLE showed 10 Dec until after the 11 Dec close).
    t = clock.now_et(now)
    live = clock.session_phase(t) in ("open", "last_hour")
    today = clock.us_date(t).isoformat()
    no_today = bool(live and lb and lb < today)
    if no_today or (live and not lb and at_iso and at_iso[:10] < today):
        stale = True
    return {"built_at": at_iso, "last_session": last, "stale": stale, "last_bar": lb, "sessions_behind": behind,
            "expects": "today's forming bar" if live else "the last close", "today_missing": no_today,
            "intraday": bool(live and lb == today)}


@router.get("/screen")
def get_screen(lists: str | None = None) -> dict:
    """Quick screen: every name on the chosen watchlists from the bars already saved. No download, no option chain."""
    from trading_hub import snapshot
    from trading_hub.index.service import store_of
    from trading_hub.stocks import ideas, quick_screen
    st, S, pos, box = _ctx()
    try:
        vix = (snapshot.get(st).vol or {}).get("vix")
    except Exception:  # noqa: BLE001 - the chart states then use no VIX
        log.exception("quick screen: decision snapshot unavailable")
        vix = None
    built = ideas.build(box.get("scan"), box["structurer"], market=_market_marks(st)) if box.get("structurer") and not box["structurer"].get("demo") else {}
    seen = {r["ticker"]: {"verdict": r["verdict"], "best": (r["best"] or {}).get("name"), "at": built.get("at")} for r in built.get("rows") or []}
    held = pos.get("agg") if pos.get("status") != "missing" else None
    return SV.jsonable(quick_screen.screen(store_of(st), S, [x.strip() for x in lists.split(",")] if lists else None,
                                           vix, held, seen, box.get("scan")))


class ScreenUpdateIn(BaseModel):
    lists: list[str] | None = None


@router.post("/screen/update", dependencies=[Depends(security.require_token)])
async def post_screen_update(body: ScreenUpdateIn) -> dict:
    """Quick screen -> Update bars: free daily bars for the listed names that are behind. Data only."""
    from trading_hub.index.service import store_of
    from trading_hub.stocks import quick_screen
    if _busy.locked():     # both write the same bar files
        raise HTTPException(409, "Find ideas or a scan is running and downloads bars itself: try again when it has finished.")
    st, S, _pos, box = _ctx()
    async with _busy:
        return SV.jsonable(await asyncio.to_thread(quick_screen.update, store_of(st), S, body.lists, box.get("scan")))


@router.get("/ideas/graph")
def get_ideas_graph(ticker: str, i: int = Query(0, ge=0, le=10)) -> dict:
    from trading_hub.api.market import _clean
    from trading_hub.stocks import ideas
    st, _S, _pos, box = _ctx()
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
    out = exits.held_plans(pos, box.get("scan"), S, store_of(st), risk=st.extras.get("risk"), structurer=box.get("structurer"),
                           inputs=risk_inputs.current(st))
    return SV.jsonable({**out, "as_of": (st.extras.get("positions") or {}).get("captured_at")})     # when the holdings were read


# ------------------------------------------------------------------ oversold bounce (docs/research/BOUNCE.md)
def _bounce_iv(S, store):
    """Real ATM IV for the ETF when the hub has one from the last 5 days (Yahoo sweep / TWS finalist), else the ETF's
    vol index x 0.9 (model, labelled), else None (no prices shown)."""
    import pandas as pd

    from trading_hub.stocks import bounce
    from trading_hub.stocks import options_data as OD

    def iv_for(t: str):
        try:
            day = OD.iv_last_date(S, t)
            if day and clock.sessions_behind(day) is not None and clock.sessions_behind(day) <= 5:
                for fam in ("TWS", "Yahoo"):
                    iv = OD.iv_on(S, day, t, fam)
                    if iv:   # iv_hist holds percent (13.8); the pricer wants a fraction (22 Dec: read as 1,380%)
                        return float(iv) / 100.0, f"{fam} ATM IV {day}"
        except Exception:  # noqa: BLE001 - no IV table yet: fall through to the vol index
            log.debug("bounce iv_hist read failed for %s", t, exc_info=True)
        idx = bounce.VOL_INDEX.get(t)
        if store is not None and idx:
            try:
                s = store.dseries(idx)
            except Exception:  # noqa: BLE001
                s = pd.Series(dtype=float)
            if len(s) and clock.sessions_behind(s.index[-1].date()) is not None and clock.sessions_behind(s.index[-1].date()) <= 5:
                m = bounce.RULES["iv_from_index"]
                return m * float(s.iloc[-1]) / 100.0, f"model: {m:g} x {idx} {s.index[-1].date()}"
        return None
    return iv_for


def _dip_bars(S, store, frames: dict, kept: dict) -> tuple[dict, dict]:
    """Each ETF's bars and when its newest one was read. TWS's last bars stand in where the saved ones are from earlier, so
    the phone copy, which asks TWS nothing, gives the same answer as the page."""
    from trading_hub.stocks import dips
    out, read = dict(frames), {}
    for t, df in frames.items():
        if df is None or not len(df):
            continue
        at = next((D.fetched_at(S, src, t) for src in ("yfinance", "tws") if (c := D.read_cache(S, src, t)) is not None and len(c)), None)
        at = at or (D.stored_at(store, t) if store is not None else None)
        read[t] = datetime.fromtimestamp(at, UTC) if at else None
        if t in kept and (read[t] is None or kept[t][1] > read[t]):
            rows, when = kept[t]
            if rows.index[0] <= df.index[-1] <= rows.index[-1]:
                out[t], read[t] = dips.fill(df, rows), when
    return out, read


@router.get("/bounce")
async def get_bounce(live: bool = Query(True)) -> dict:
    """Triple oversold bounce on SPY/QQQ/IWM: today's four tests, the open virtual trade, and a model-priced call debit
    spread. With TWS connected the forming daily bar is added (decide in the last hour). `dips` is the plain dip in shares,
    decided on the last finished bar for the next open (stocks/dips.py). Advice only."""
    import pandas as pd

    from trading_hub.index.service import store_of
    from trading_hub.stocks import bounce, dips, macro
    st, S, _pos, _box = _ctx()
    store = store_of(st)
    base = _macro_getter(S, store)
    frames: dict = {t: base(t) for t in bounce.TICKERS}
    live_set, notes = set(), []
    tws = getattr(st, "tws", None)
    if live and tws and getattr(tws.status, "connected", False) and getattr(tws, "ib", None) is not None:
        for t, df in frames.items():
            if df is None or not len(df):
                continue
            try:
                bars = await D.tws_recent_daily(tws.ib, t, days=320 if dips.hole(df) else 15, what="ADJUSTED_LAST")
            except Exception as e:  # noqa: BLE001 - shown, never hidden
                notes.append(f"{t}: TWS bar not read ({type(e).__name__})")
                continue
            # Every bar from the newest saved one on: that one may be an earlier partial bar from Yahoo (a refresh during
            # the session), and a hub that was off for days must not get today's bar behind a gap (25 Dec 2026).
            # An older day that Yahoo left out is filled in too (BUG-120).
            if bars and pd.Timestamp(bars[-1]["date"]) >= df.index[-1]:
                rows = pd.DataFrame([{"Open": b["open"], "High": b["high"], "Low": b["low"], "Close": b["close"], "Volume": b["volume"]} for b in bars],
                                    index=[pd.Timestamp(b["date"]) for b in bars])
                frames[t] = dips.fill(df, rows)
                live_set.add(t)
                st.extras.setdefault("bounce_bars", {})[t] = (rows, datetime.now(UTC))      # what TWS said last, for a reader that asks it nothing
    elif live:
        notes.append("TWS not connected: decided on the last saved close, not today's forming bar")
    cfg = (S.get("bounce") or {}) if isinstance(S.get("bounce"), dict) else {}
    whole = {t: None if df is not None and dips.hole(df) else df for t, df in frames.items()}      # RSI(2) over a missing day is wrong: no answer
    notes += [f"{t}: a day is missing in the bars the rule needs, so there is no signal. Press Refresh data." for t in frames if frames[t] is not None and whole[t] is None]
    out = bounce.build(whole.get, _bounce_iv(S, store), nav_usd=macro.nav_usd(st.extras.get("risk")),
                       risk_pct=float(cfg.get("risk_pct", 3.0)), live=live_set)
    out["notes"] = notes
    dip_frames, read_at = _dip_bars(S, store, frames, st.extras.get("bounce_bars") or {})
    out["dips"] = dips.build(dip_frames.get, st.extras.get("risk"), size=dips.size_cfg(cfg), read_at=read_at)
    return SV.jsonable(out)


@router.get("/falling")
def get_falling() -> dict:
    """G32: the managed futures slice and the bear put spread for a falling market. Reads the exposure page's 200-day light. Advice only."""
    from trading_hub import snapshot
    from trading_hub.index.service import store_of
    from trading_hub.risk import exposure
    from trading_hub.core import freshness
    from trading_hub.stocks import falling
    st, S, _pos, _box = _ctx()
    age = getattr(freshness.sources().get("ibkr_risk"), "max_age", None) or timedelta(minutes=10)
    return SV.jsonable(falling.build(_macro_getter(S, store_of(st)), exposure.lights(st)["trend"], snapshot.get(st).vol, st.extras.get("risk"),
                                     st.extras.get("positions"), cfg=S.get("falling"), max_age=age))


@router.get("/trend-funds")
def get_trend_funds() -> dict:
    """G33: the six-fund monthly trend rule: this month's mix, the last thirteen, and what a slice would hold in each account. Advice only."""
    from trading_hub.core import freshness
    from trading_hub.stocks import trend6
    st, S, _pos, _box = _ctx()
    age = getattr(freshness.sources().get("ibkr_risk"), "max_age", None) or timedelta(minutes=10)
    marks = D.fetch_marks(S, "yfinance")

    def read_at(t: str):
        at = D.fetched_at(S, "yfinance", t, marks)
        return datetime.fromtimestamp(at, UTC) if at else None
    # Yahoo's bars only: they have the dividends in. TWS's and the store's don't, and a bond fund without its 3-4% a year reads as falling.
    return SV.jsonable(trend6.build(lambda t: D.read_cache(S, "yfinance", t), st.extras.get("risk"), st.extras.get("positions"), cfg=S.get("trend_funds"), max_age=age, read_at=read_at))


# ------------------------------------------------------------------ leaders (docs/research/MULTIBAGGERS.md)
_leaders_busy = asyncio.Lock()


@router.get("/leaders")
def get_leaders() -> dict:
    """G31: the 20 strongest of the 500 most traded US stocks, as of the last month-end pick. Advice only."""
    from trading_hub.stocks import leaders
    return {**leaders.view(), "running": _leaders_busy.locked()}


@router.post("/leaders/refresh", dependencies=[Depends(security.require_token)])
async def post_leaders_refresh(only_if_due: bool = Query(False)) -> dict:
    """Read weekly bars for about 1,200 stocks from Yahoo and rank them again (about a minute)."""
    from trading_hub.stocks import leaders
    if _leaders_busy.locked():
        raise HTTPException(409, "Leaders is already being worked out: it takes about a minute")
    if only_if_due and not leaders.due():
        return {"status": "ok", "skipped": "ranked less than a week ago and no new month-end since"}
    async with _leaders_busy:
        try:
            out = await asyncio.to_thread(leaders.refresh)
        except RuntimeError as e:
            raise HTTPException(502, str(e)) from e
    respcache.bump()
    return {"status": "ok", "got": out["got"], "asked": out["asked"], "pick_day": out["pick_day"], "note": out["note"]}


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
        frames, errs = await asyncio.to_thread(D.fetch_yfinance, S, macro.needed(st.extras.get("positions")))
    if frames:
        st.fresh.ok("stocks_bars", "yfinance")
    else:
        st.fresh.failed("stocks_bars", "; ".join(f"{k}: {v}" for k, v in list(errs.items())[:3]) or "no bars")
    return {"status": "ok" if frames else "failed", "got": len(frames), "failed": errs}
