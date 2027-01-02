"""Index tab routes (C5: A13, F1-F4, F7, F8, F11, F15, H4). Reads are GET; fetching the chain is POST with the token.

Every candidate list carries the A13 conflict check against the C1 positions (and `conflict_check: not_checked` when
positions were not read) and, for the SMSF, the core/smsf.py status. `?account=` is the account picker's alias.
Nothing here can reach an order path: Stage (C10) reads a candidate's `legs` later.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query

from trading_hub import state
from trading_hub.api.market import _clean
from trading_hub.core import clock, security
from trading_hub.index import a14, board, calendars, f49, longdated, pick
from trading_hub.index import service as S
from trading_hub.session.check import paused

router = APIRouter(prefix="/api/index", tags=["index"])
log = logging.getLogger(__name__)
SYMS = ("SPX", "RUT")


def _sym(symbol: str) -> str:
    s = symbol.upper()
    if s not in SYMS:
        raise HTTPException(422, f"symbol must be one of {', '.join(SYMS)}")
    return s


PAUSED = "SPX and RUT calendars are paused, so no new ones are offered. Calendars you hold are managed as usual."


def _off(strategy: str = "cal") -> bool:
    """The calendar routes follow the pause too (22 Dec 2026): an old address or a bookmark must not bring back what every
    new-trade screen leaves out."""
    return "cal" in strategy and "cal" in paused(state.get().settings)


def _chain_meta(st, blob, sym: str | None = None) -> dict:
    return {"chain_ts": a14.sym_ts(blob, sym) if sym else a14.oldest_ts(blob), "chain_missing": (blob or {}).get("missing") or [],
            "freshness": st.fresh.status("index_chain")}


_FETCH_LOCK = asyncio.Lock()  # one chain fetch at a time: the auto-refresh and the button share TWS client 50
_READING: list[str] = []      # the data line's rows the fetch holding the lock reads


@contextlib.asynccontextmanager
async def _fetch(*rows: str):
    """One fetch at a time, and which quotes it reads: the line said "reading…" beside all four for each of them (BUG-175)."""
    async with _FETCH_LOCK:
        _READING[:] = rows
        try:
            yield
        finally:
            _READING.clear()


def kept(times: list[str | None], now=None) -> str | None:
    """Why quotes are not read now: the market is closed and every one saved is from its last session. A reading taken then
    would only put wide closed-market quotes in their place (BUG-241). None: read."""
    now = clock.now_et(now)
    if clock.nyse.is_rth(now, index_options=True) or not times or any(clock.quote_age(t, now)["stale"] for t in times):
        return None
    return "the market is closed, so the last session's quotes are kept"


def kept_index(syms=SYMS, now=None) -> str | None:
    saved = a14.saved_ts(S.store_of(state.get()))
    return kept([saved.get(s) for s in syms], now)


def kept_fly(strategy: str, account: str | None = None, now=None) -> str | None:
    from trading_hub.index.fly import live
    st = state.get()
    acct = "SMSF" if S.account_mode(st, account) == "SMSF" else "MGN"
    return kept([(live.load(S.store_of(st), strategy, acct) or {}).get("ts")], now)


async def refresh_index_chain(dte_min: int = 7, dte_max: int = 110,
                              symbols: tuple[str, ...] | list[str] | None = None) -> dict:
    """Fetch the requested index chain(s) (default SPX and RUT) plus live VIX, VIX9D and VIX3M (read-only, client 50)
    and save them, preserving any other already-saved symbol in the stored chain blob."""
    from trading_hub.market.chain import TwsChain
    syms = tuple(_sym(s) for s in symbols) if symbols else SYMS
    st = state.get()
    try:
        chain = TwsChain(st.tws)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e
    async with _fetch(*(s.lower() for s in syms), "vix"):
        try:
            blob = await a14.fetch_chain(chain, syms, dte_min, dte_max, clock.now_et())
            blob["vol"] = {k: await chain.level(k) for k in ("VIX", "VIX9D", "VIX3M")}
            blob["vol_kind"] = {k: v for k, v in (getattr(chain, "kind", None) or {}).items() if k in blob["vol"]}
        except Exception as e:  # noqa: BLE001  the page shows why
            st.fresh.failed("index_chain", f"{type(e).__name__}: {e}")
            raise HTTPException(502, f"chain fetch failed: {e}") from e
    if not blob["symbols"]:
        st.fresh.failed("index_chain", "; ".join(blob["missing"]) or "no quotes")
        raise HTTPException(502, "no usable quotes: " + ("; ".join(blob["missing"]) or "TWS returned nothing"))
    store = S.store_of(st)
    fetched_syms = dict(blob["symbols"])
    if set(syms) != set(SYMS):
        prev = a14.load_chain(store) or {}
        for other, data in (prev.get("symbols") or {}).items():
            if other not in blob["symbols"]:   # kept with the time it was really read, or it would pass as fresh
                blob["symbols"][other] = {**data, "ts": data.get("ts") or prev.get("ts")}
    a14.save_chain(store, blob)
    (st.fresh.failed("index_chain", "; ".join(blob["missing"])) if blob["missing"] else st.fresh.ok("index_chain"))
    S.clear_cache()
    return {"ts": blob["ts"], "requested": list(syms),
            "symbols": {k: {"spot": v["spot"], "quotes": len(v["rows"])} for k, v in fetched_syms.items()},
            "missing": blob["missing"], "vol": blob["vol"]}


@router.post("/chain", dependencies=[Depends(security.require_token)])
async def post_chain(dte_min: int = Query(7, ge=1, le=60), dte_max: int = Query(110, ge=20, le=200),
                     symbol: str | None = None) -> dict:
    """Fetch the SPX and RUT chain for the scanners on the shared read-only connection (client 50), or just one of them
    (`symbol`): the other keeps its quotes and their own time."""
    syms = (_sym(symbol),) if symbol else None
    if why := kept_index(syms or SYMS):
        raise HTTPException(409, why)
    return await refresh_index_chain(dte_min, dte_max, syms)


@router.get("/a14")  # F1 + F4
def get_a14(symbol: str = "SPX", account: str | None = None, exit_days: int | None = Query(None, ge=1, le=60),
            vol_basis: str = Query("rv20", pattern="^(rv20|iv|custom)$"), vol_custom: float | None = Query(None, gt=0, le=150),
            dte_min: int = Query(a14.rules.DTE_LO, ge=1), dte_max: int = Query(a14.rules.DTE_HI, le=200),
            top: int = Query(40, ge=1, le=400), sort: str = Query("hist_day", pattern="^(hist_day|exp_day|exp_risk|theta_risk|pop_h)$")) -> dict:
    st = state.get()
    sym = _sym(symbol)
    store = S.store_of(st)
    blob = a14.load_chain(store)
    J = S.journal(st)
    stats = pick.a14_stats(J["rows"], S.trends(store))
    out = a14.scan(blob, rv=S.rv20(store), typical=pick.typical_hold(stats), symbols=(sym,), dte_min=dte_min, dte_max=dte_max,
                   exit_days=exit_days, vol_basis=vol_basis, vol_custom=vol_custom, settings=st.settings)
    meta = _chain_meta(st, blob, sym)
    if "error" in out:
        return _clean({"status": "missing", "why": out["error"], **meta})
    cands = out["candidates"]
    out["hist"] = a14.hist_scores(cands, S.backtest_data(st))
    key = sort if any(c.get(sort) is not None for c in cands) else "exp_day"
    cands.sort(key=lambda c: -(c.get(key) if c.get(key) is not None else float("-inf")))
    out["candidates"] = cands[:top]
    out["sorted_by"] = key
    acct = S.account_mode(st, account)
    out["positions"] = S.decorate(st, out["candidates"], sym, acct, S.clash_scope(account))
    out["account"] = acct
    out["stats"] = {k: stats[k] for k in ("by_dte", "by_trend", "n")}
    out["journal"] = {"status": J["status"], "why": J["why"]}
    return _clean({"status": "ok", **out, **meta, "model": True})


@router.get("/a14/curve")
def get_a14_curve(symbol: str, expiry: str = Query(..., pattern=r"^\d{8}$"), upper: float = Query(..., gt=0),
                  short: float = Query(..., gt=0), lower: float = Query(..., gt=0), exit_days: int | None = Query(None, ge=1, le=60)) -> dict:
    st = state.get()
    blob = a14.load_chain(S.store_of(st))
    stats = pick.a14_stats(S.journal(st)["rows"], {})
    return _clean(a14.curve(blob, _sym(symbol), expiry, upper, short, lower, exit_days, pick.typical_hold(stats)))


@router.get("/a14/next")  # the rule's next id per ticker
def get_a14_next(account: str | None = None) -> dict:
    st = state.get()
    store = S.store_of(st)
    blob = a14.load_chain(store)
    D, nav, tr = S.backtest_data(st), S.nav_min(st, account), S.trends(store)
    acct = S.account_mode(st, account)
    out = {}
    for sym in SYMS:
        n = a14.next_id(sym, blob, D, nav, tr.get(sym))
        if n:
            S.decorate(st, [n], sym, acct, S.clash_scope(account))
        out[sym] = n
    today = clock.us_date()
    return _clean({"status": "ok" if blob else "missing", "next": out, "nav": nav, "nav_missing": nav is None,
                   "entry_day": a14.rules.entry_day(today), "entry_next": a14.rules.entry_next(today).isoformat(),
                   "rule": a14.rules.rule(), **_chain_meta(st, blob)})


@router.get("/f49")  # F2
def get_f49(account: str | None = None) -> dict:
    st = state.get()
    store = S.store_of(st)
    blob = a14.load_chain(store)
    nav = S.nav_min(st, account)
    out = f49.scan(blob, S.readiness_sizes(store), nav)
    acct = S.account_mode(st, account)
    for sym, v in out.items():
        if v.get("cands"):
            v["positions"] = S.decorate(st, v["cands"], sym, acct, S.clash_scope(account))
    return _clean({"status": "ok" if blob else "missing", "card": f49.card(), "scan": out, "nav": nav, "account": acct,
                   **_chain_meta(st, blob)})


@router.get("/longdated")  # F3 (model, recorded surface)
def get_longdated() -> dict:
    st = state.get()
    out = longdated.state(S.store_of(st))
    return _clean({"status": "missing", "why": out["error"]} if "error" in out else {"status": "ok", **out, "model": True})


@router.get("/calendars")  # F7 + H4
def get_calendars(symbol: str = "SPX", account: str | None = None, front_min: int = Query(3, ge=1), front_max: int = Query(45, le=200),
                  gap_min: int = Query(5, ge=1), gap_max: int = Query(60, le=365)) -> dict:
    st = state.get()
    sym = _sym(symbol)
    if _off():
        return {"status": "missing", "why": PAUSED}
    J = S.journal(st)
    out = calendars.calendar_scan(S.store_of(st), sym, front_min, front_max, gap_min, gap_max, S.entry_days(J["trades"]))
    if "error" in out:
        return _clean({"status": "missing", "why": out["error"]})
    acct = S.account_mode(st, account)
    if acct == "SMSF":  # put calendars are allowed in the SMSF; call calendars on an index never are (core/smsf.py)
        out["smsf_note"] = "SMSF: put calendars are allowed; call calendars on SPX/RUT are blocked."
    return _clean({"status": "ok", **out, "account": acct})


@router.get("/calendars/pair")
def get_calendar_pair(symbol: str, front: str = Query(..., pattern=r"^\d{8}$"), back: str = Query(..., pattern=r"^\d{8}$")) -> dict:
    if _off():
        return {"status": "missing", "why": PAUSED}
    return _clean(calendars.pair_detail(S.store_of(state.get()), _sym(symbol), front, back))


@router.get("/calendars/curve")
def get_calendar_curve(symbol: str, front: str = Query(..., pattern=r"^\d{8}$"), back: str = Query(..., pattern=r"^\d{8}$"),
                       strike: float | None = Query(None, gt=0)) -> dict:
    if _off():
        return {"status": "missing", "why": PAUSED}
    return _clean(calendars.calendar_curve(S.store_of(state.get()), _sym(symbol), front, back, strike))


@router.get("/pick")  # F8
def get_pick(account: str | None = None, exit_days: int = Query(14, ge=1, le=60),
             vol_basis: str = Query("rv20", pattern="^(rv20|iv)$")) -> dict:
    st = state.get()
    # One computation at a time, reused for PICK_TTL_S: seen live, re-polls of a slow pick stacked up in worker
    # threads until every other page waited behind them. Waiting requests get the result the first one made.
    # a new chain fetch or another database (tests) is a new result; journal/positions changes wait out the TTL
    # 12 Dec (Gemini on #92): keyed on the decision snapshot too, so a session rollover or new closes (a new VIX
    # reading) can never serve the last snapshot's vol and gates under the new snapshot's verdict.
    from trading_hub import snapshot
    snap = snapshot.get(st)
    dec = snapshot.for_account(st, account, snap=snap)  # the one verdict; this model's ranking is detail under it
    key = (st.con, exit_days, vol_basis, hash(S.store_of(st).get_meta(a14.META_KEY) or ""), snap.id)
    hit = _PICK.get(key)
    if hit and time.monotonic() - hit[0] >= PICK_TTL_S and not _PICK_LOCK.locked():
        # out of date: answer with the last result now and refresh it in the background (it takes seconds)
        threading.Thread(target=_pick_refresh, args=(st, key, exit_days, vol_basis, snap.vol), daemon=True, name="index-pick").start()
    if not hit:
        with _PICK_LOCK:
            hit = _PICK.get(key)
            if not hit:
                _PICK.clear()  # only the latest result is kept
                hit = _PICK[key] = (time.monotonic(), _pick_compute(st, exit_days, vol_basis, snap.vol))
    blob, J, out = hit[1]
    if "error" in out:
        return _clean({"status": "missing", "why": out["error"], **_chain_meta(st, blob)})
    acct = S.account_mode(st, account)
    cells = [dict(c) for c in out["cells"]]  # decorated per account: never write into the cached result
    for c in cells:
        group = [x for x in [c["best"], *c["alts"]] if x]
        if group:
            c["positions"] = S.decorate(st, group, c["sym"], acct, S.clash_scope(account))
    return _clean({"status": "ok", **out, "cells": cells, "account": acct, "journal": {"status": J["status"], "why": J["why"]},
                   "verdict": dec["verdict"], "cards": [{k: c.get(k) for k in ("id", "label", "state", "why", "size", "warn")}
                             | {"what": f"{c['row']['sym']} {c['row']['strikes']} · {c['row']['expiry']}" if c.get("row") else None}
                             for c in dec["cards"]],
                   "snapshot": dec["snapshot"], "model_pick": out.get("pick"), "pick": None, **_chain_meta(st, blob)})


PICK_TTL_S = 60
_PICK_LOCK = threading.Lock()
_PICK: dict = {}


def _pick_refresh(st, key, exit_days, vol_basis, V=None):
    if not _PICK_LOCK.acquire(blocking=False):
        return  # another refresh is running
    try:
        res = _pick_compute(st, exit_days, vol_basis, V)
        _PICK.clear()
        _PICK[key] = (time.monotonic(), res)
    except Exception:  # noqa: BLE001 - the last result stays; the next request tries again
        logging.getLogger(__name__).exception("index pick refresh failed")
    finally:
        _PICK_LOCK.release()


def _pick_compute(st, exit_days, vol_basis, V=None):
    store = S.store_of(st)
    blob = a14.load_chain(store)
    J = S.journal(st)
    stats = pick.a14_stats(J["rows"], S.trends(store))
    V = V or board.vol_now(store, blob)   # the snapshot's reading (was yesterday's CBOE close here before 11 Dec)
    ivts, front = V["term"], V["front"]
    gates, cals = {}, "cal" not in paused(st.settings)
    with board.pinned(V):   # the calendar gates read the same reading
        for sym in SYMS if cals else ():
            cs = calendars.calendar_scan(store, sym, entry_days=S.entry_days(J["trades"]))
            gates[sym] = cs.get("gates") or []
    out = pick.today(blob, ivts=ivts, front=front, stats=stats, evidence_trades=S.evidence_trades(st), gates=gates,
                     rv=S.rv20(store), backtest=S.backtest_result(st), exit_days=exit_days, vol_basis=vol_basis, with_calendars=cals)
    out["vol"] = V
    return blob, J, out


# ---------------------------------------------------------------------------------------------- C5b: FLY engine
FLY_STRATS = "^(fly|put_bwb|put_cal|call_cal)$"


def _fly_events(store) -> list[dict]:
    from trading_hub.index.fly import engine as FE
    return S._cached("fly_events", lambda: FE.market_events(store)[0])


@router.post("/fly/chain", dependencies=[Depends(security.require_token)])  # F5/F6 live chain
async def post_fly_chain(strategy: str = Query("fly", pattern=FLY_STRATS), account: str | None = None) -> dict:
    """Fetch the SPX expiries and strike windows one FLY scan needs (read-only connection, client 50)."""
    if _off(strategy):
        raise HTTPException(409, PAUSED)
    if why := kept_fly(strategy, account):
        raise HTTPException(409, why)
    return await refresh_fly_chain(strategy, account)


async def refresh_fly_chain(strategy: str, account: str | None = None) -> dict:
    from trading_hub.core import smsf
    from trading_hub.index.fly import live
    from trading_hub.index.fly.settings import load_settings
    from trading_hub.market.chain import TwsChain
    st = state.get()
    store = S.store_of(st)
    vix = store.dseries("VIX").dropna()
    if not len(vix):
        raise HTTPException(409, "VIX history is not loaded yet: run the Market refresh first")
    acct = "SMSF" if smsf.is_smsf(S.account_mode(st, account)) else "MGN"
    try:
        chain = TwsChain(st.tws)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e
    try:
        async with _fetch("fly"):
            blob = await live.fetch(chain, strategy, load_settings(st.settings), acct, float(vix.iloc[-1]), clock.now_et())
    except Exception as e:  # noqa: BLE001  the page shows why
        st.fresh.failed("index_chain", f"FLY {strategy}: {type(e).__name__}: {e}")
        raise HTTPException(502, f"chain fetch failed: {e}") from e
    if not blob["chains"]:
        raise HTTPException(502, "no usable quotes: " + ("; ".join(blob["notes"]) or "TWS returned nothing"))
    live.save(store, blob)
    return {"ts": blob["ts"], "strategy": strategy, "account": acct, "spot": blob["spot"],
            "quotes": sum(len(v) for v in blob["chains"].values()), "notes": blob["notes"]}


@router.get("/fly")  # F5, F6, F9, H6
def get_fly(strategy: str = Query("fly", pattern=FLY_STRATS), account: str | None = None) -> dict:
    from trading_hub.index.fly import engine as FE
    st = state.get()
    store = S.store_of(st)
    acct = S.account_mode(st, account)
    if _off(strategy):
        return {"status": "missing", "why": PAUSED, "strategy": strategy, "account": acct}
    try:
        out = FE.scan(strategy, store, st.settings, acct, st.extras.get("positions"), events=_fly_events(store),
                      scope=S.clash_scope(account))
    except LookupError as e:
        return _clean({"status": "missing", "why": str(e), "strategy": strategy, "account": acct})
    return _clean(out)


@router.get("/fly/risk")
def get_fly_risk(id: str, strategy: str = Query("fly", pattern=FLY_STRATS), account: str | None = None,
                 iv_shock: float = Query(0.0, ge=-20, le=40)) -> dict:
    from trading_hub.index.fly import engine as FE
    if _off(strategy):
        return {"status": "missing", "why": PAUSED}
    st = state.get()
    store = S.store_of(st)
    try:
        out = FE.risk(strategy, id, store, st.settings, S.account_mode(st, account), st.extras.get("positions"),
                      iv_shock=iv_shock, events=_fly_events(store))
    except LookupError as e:
        return {"status": "missing", "why": str(e)}
    return _clean(out)


@router.get("/fly/overview")  # F9 "Scan all strategies"
def get_fly_overview(account: str | None = None) -> dict:
    from trading_hub.index.fly import engine as FE
    st = state.get()
    store = S.store_of(st)
    return _clean(FE.overview(store, st.settings, S.account_mode(st, account), st.extras.get("positions"), scope=S.clash_scope(account),
                              events=_fly_events(store), strategies=board.fly_strategies(st.settings)))


# ---------------------------------------------------------------------------------------------- 4 Dec: one board
@router.get("/board")  # every structure on one score (index/board.py)
def get_board(account: str | None = None) -> dict:
    """11 Dec: the decision snapshot's board for this account, with the same strategy cards and day verdict Session
    shows (snapshot.for_account), never a second build of its own."""
    from trading_hub import snapshot
    d = snapshot.for_account(state.get(), account)
    return _clean({**d["board"], "cards": d["cards"], "verdict": d["verdict"], "snapshot": d["snapshot"]})


@router.get("/strategy-map")  # 6 Dec 2026: the two validated vol gates as a map
def get_strategy_map(account: str | None = None) -> dict:
    from trading_hub import snapshot
    from trading_hub.index import strategy_map
    st = state.get()
    snap = snapshot.get(st)
    with board.pinned(snap.vol):   # FLY regime on the same reading
        out = strategy_map.build(st, account)
    return _clean({**out, "snapshot": snap.meta()})


@router.get("/board/graph")
def get_board_graph(id: str) -> dict:
    from trading_hub.index import board
    return _clean(board.graph(id))


# ------------------------------------------------------------------ live board in market hours (Bhavik 4 Dec)
def auto_cfg(settings: dict | None) -> dict:
    """index.auto: chain_min (SPX/RUT chain + VIX levels), fly_min (FLY's four chains), on (default true). `last_hour`: the
    small refresh in the last-hour window (`quotes_tick`), every `last_hour_min` minutes."""
    c = (((settings or {}).get("index") or {}).get("auto") or {})
    return {"on": c.get("on", True), "chain_min": float(c.get("chain_min", 5)), "fly_min": float(c.get("fly_min", 15)),
            "last_hour": bool(c.get("on", True) and c.get("last_hour", True)), "last_hour_min": float(c.get("last_hour_min", 15))}


def _age_min(ts: str | None, now) -> float | None:
    from datetime import datetime
    if not ts:
        return None
    try:
        return (now - datetime.fromisoformat(ts)).total_seconds() / 60
    except (TypeError, ValueError):
        return None


async def auto_tick(now=None) -> list[str]:
    """One pass: refresh whatever is older than its interval. Returns what it refreshed (for tests and the log)."""
    from trading_hub.index.fly import live
    st = state.get()
    c = auto_cfg(st.settings)
    now = clock.now_et(now)
    if not c["on"] or clock.session_phase(now) not in ("open", "last_hour"):
        return []
    if st.tws is None or st.tws.ib is None or not st.tws.status.connected:
        return []
    store = S.store_of(st)
    done = []
    age = _age_min(a14.oldest_ts(a14.load_chain(store)), now)
    if age is None or age >= c["chain_min"]:
        await refresh_index_chain()
        done.append("index")
    acct = "SMSF" if S.account_mode(st, None) == "SMSF" else "MGN"
    for strat in board.fly_strategies(st.settings):
        a = _age_min((live.load(store, strat, acct) or {}).get("ts"), now)
        if a is None or a >= c["fly_min"]:
            try:
                await refresh_fly_chain(strat, None)
                done.append(strat)
            except HTTPException as e:
                log.warning("auto FLY %s chain: %s", strat, e.detail)
    return done


_TRIED: dict = {}          # index -> when the last-hour refresh last failed for it
RETRY_MIN = 5.0


def fetching() -> bool:
    """An index or FLY chain is being read right now."""
    return _FETCH_LOCK.locked()


def reading() -> list[str]:
    """The quotes being read right now, by their row in the data line."""
    return list(_READING)


def busy() -> bool:
    """TWS is reading something someone asked for: a refresh, a chain fetch or Find ideas."""
    from trading_hub.api import stocks
    from trading_hub.system import update
    return bool(fetching() or update.status["running"] or stocks.job_view().get("state") == "running")


async def quotes_tick(now=None) -> list[str]:
    """The last-hour refresh (23 Dec 2026): SPX and RUT quotes with VIX, VIX9D and VIX3M, once they are `last_hour_min` old.
    Automatic chain reads went off on 18 Dec because they made Bhavik wait in the last hour. This one can't: it reads one
    index at a time, and steps back whenever TWS is reading something he asked for. FLY chains, held stocks and ideas stay
    on the Refresh button. Returns the indexes it read."""
    st = state.get()
    c, now = auto_cfg(st.settings), clock.now_et(now)
    if not c["last_hour"] or clock.session_phase(now) != "last_hour":
        return []
    if st.tws is None or st.tws.ib is None or not st.tws.status.connected:
        return []
    done = []
    for sym in SYMS:
        age, tried = _age_min(a14.saved_ts(S.store_of(st)).get(sym), now), _TRIED.get(sym)
        if (age is not None and age < c["last_hour_min"]) or (tried and (now - tried).total_seconds() < RETRY_MIN * 60):
            continue
        if busy():
            break
        try:
            await refresh_index_chain(symbols=(sym,))
        except HTTPException as e:
            _TRIED[sym] = now
            log.warning("last-hour %s quotes: %s", sym, e.detail)
            continue
        _TRIED.pop(sym, None)
        done.append(sym)
        await asyncio.sleep(0)      # a refresh that waited for this one takes the connection before the next index
    return done


async def auto_loop() -> None:
    """Keeps the Index quotes from going old: the full loop when workspaces.legacy_auto_refresh is on, else only the
    last-hour refresh."""
    while True:
        try:
            from trading_hub.system import update as _upd
            if _upd.legacy_auto(state.get().settings):   # 18 Dec: off by default (workspaces.legacy_auto_refresh)
                await auto_tick()
            else:
                await quotes_tick()
        except HTTPException as e:
            log.warning("auto index chain: %s", e.detail)
        except Exception:  # noqa: BLE001 - logged; the next minute tries again
            log.exception("auto index chain failed")
        await asyncio.sleep(60)
