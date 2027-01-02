"""FastAPI entry point. Serves the API; the React frontend is built separately."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from trading_hub import config, kept_readings, state
from trading_hub.api import alerts as alerts_api
from trading_hub.api import desk as desk_api
from trading_hub.api import exits as exits_api
from trading_hub.api import index as index_api
from trading_hub.api import manage as manage_api
from trading_hub.api import modeler as modeler_api
from trading_hub.api import ahead as ahead_api
from trading_hub.api import plan as plan_api
from trading_hub.api import live as live_api
from trading_hub.api import market as market_api
from trading_hub.api import phone as phone_api
from trading_hub.api import own_alerts as own_alerts_api
from trading_hub.api import pnl as pnl_api
from trading_hub.api import positions as positions_api
from trading_hub.api import review as review_api
from trading_hub.api import risk as risk_api
from trading_hub.api import risk_switch as risk_switch_api
from trading_hub.api import risk_trades as risk_trades_api
from trading_hub.api import session as session_api
from trading_hub.api import decision as decision_api
from trading_hub.api import stage as stage_api
from trading_hub.api import stocks as stocks_api
from trading_hub.api import strategies as strategies_api
from trading_hub.api import story as story_api
from trading_hub.api import system as system_api
from trading_hub.api import twin as twin_api
from trading_hub.core import clock, respcache, security
from trading_hub.core.single_instance import InstanceLock
from trading_hub.core.tws import TwsService, note_where, port_mode
from trading_hub.market import service as market_service
from trading_hub.market import oldsurface, surface
from trading_hub.market.store import Store as MarketStore
from trading_hub.review import signals_loop
from trading_hub.session import service as session_service
from trading_hub.session.check import paused
from trading_hub.stocks import held_closes
from trading_hub.system import update
from trading_hub.twin import keeper, role

TABS = ["session", "positions", "risk", "market", "index", "stocks", "review"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not role.holding():      # N21: started some other way than `trading_hub serve`, which asks first
        raise RuntimeError("the other computer has the hub: start this one with `python -m trading_hub serve`")
    st = state.get()
    security.allow_private(st.settings)
    lock = InstanceLock(config.root() / "data" / "trading_hub.lock").acquire()  # N4
    try:  # flag bad index prints already in the history (kept in index_daily, left out of every series read)
        MarketStore(st.con, st.lock).check_closes()
    except Exception:
        logging.getLogger(__name__).exception("bad-close check at start-up failed")
    try:  # the volatility days only options-desk recorded, once
        if oldsurface.run_once(MarketStore(st.con, st.lock), st.settings):
            MarketStore(st.con, st.lock).set_meta(surface.REFIT, "")      # days that just came in are checked too
    except Exception:
        logging.getLogger(__name__).exception("bringing in options-desk's volatility days failed")
    try:  # BUG-137, BUG-148: recorded volatilities whose forward the hub now works out differently
        surface.refit_once(MarketStore(st.con, st.lock))
    except Exception:
        logging.getLogger(__name__).exception("working out the recorded volatilities again failed")
    try:  # BUG-191: his trades as last read, until TWS is there to read them again
        await kept_readings.restore(st)
    except Exception:
        logging.getLogger(__name__).exception("the last readings were not put back")
    if (st.settings.get("tws", {}) or {}).get("autoconnect", True):
        st.tws = TwsService(st.settings, on_ok=lambda: st.fresh.ok("tws"),
                            on_fail=lambda why: st.fresh.failed("tws", why),
                            on_place=lambda p: note_where(st.con, p))
        st.tws.start()
    if role.on():
        keeper.start()      # N21: the copy for the other computer
    loop = asyncio.get_running_loop()
    cycles = [loop.create_task(positions_api.loop()), loop.create_task(risk_api.loop()),
              loop.create_task(live_api.loop()),  # C30: the prices that stream
              loop.create_task(pnl_api.loop()), loop.create_task(stocks_api.iv_loop()),  # E5 daily IV sweep
              loop.create_task(update.loop()),  # N3 timer
              loop.create_task(index_api.auto_loop()),  # live Index board in market hours
              loop.create_task(held_closes.loop()),  # the finished daily closes his exit rules are judged on
              loop.create_task(signals_loop.loop(st)),  # I6 signal and fill log
              loop.create_task(phone_api.service.loop()),  # phone companion sync (off until set up)
              loop.create_task(own_alerts_api.service.loop()),  # his own alerts, looked at once a minute
              loop.create_task(phone_api.alerts.loop()),  # phone alerts at target, stop and exit date (off until he turns them on)
              loop.create_task(ahead_api.loop())]  # ideas worked out ahead, for the phone
    if st.tws:  # surface recorder (E2, 15:40 ET) only runs when TWS is enabled
        cycles.append(loop.create_task(market_service.recorder_loop(st)))
    try:
        yield
    finally:
        if keeper.current:
            keeper.current.done.set()
        for task in cycles:
            task.cancel()
        if st.tws:
            await st.tws.stop()
        lock.release()


app = FastAPI(title="trading-hub", version="0.1.0", lifespan=lifespan)
app.include_router(positions_api.router)
app.include_router(risk_api.router)
app.include_router(pnl_api.router)
app.include_router(review_api.router)
app.include_router(risk_trades_api.router)  # C3 Risk trades
app.include_router(risk_switch_api.router)  # 2 Jan 2027: the "Market turned" list
app.include_router(live_api.router)  # C30: live prices, asked for once a second by the page on screen
app.include_router(manage_api.router)  # 24 Dec 2026: hold, roll or close one open trade
app.include_router(plan_api.router)  # 24 Dec 2026: every trade's plan, before and while it is on
app.include_router(exits_api.router)  # 24 Dec 2026: the orders waiting in TWS beside each open trade, read only
app.include_router(own_alerts_api.router)  # 24 Dec 2026: alerts on his own conditions, with the change he planned
app.include_router(modeler_api.router)  # 24 Dec 2026: any ticker, trades side by side
app.include_router(ahead_api.router)  # 24 Dec 2026: ideas for the phone, worked out before the last hour
app.include_router(story_api.router)  # 24 Dec 2026: what happened to a trade, replayed, and why it made or lost money
app.include_router(strategies_api.router)  # 24 Dec 2026: every strategy drawn, with its plan and its test
app.include_router(stocks_api.router)
app.include_router(market_api.router)  # C4 Market
app.include_router(index_api.router)  # C5 Index
app.include_router(desk_api.router)  # C8 Desk
app.include_router(system_api.router)  # C9 System
app.include_router(alerts_api.router)  # TradingView alert inbox (read-only)
app.include_router(session_api.router)  # Session: guided last-hour workflow
app.include_router(decision_api.router)  # 11 Dec: the one verdict every tab shows (snapshot.py)
app.include_router(stage_api.router)  # C10 Stage (tickets only; orders are placed by the staging process)
app.include_router(phone_api.router)  # 19 Dec: phone companion sync
app.include_router(twin_api.router)  # 30 Dec 2026: one hub, two computers
# Added first so it sits inside localhost_only: the host check runs before any kept answer is served.
app.middleware("http")(respcache.middleware)


DIST = config.ROOT / "frontend" / "dist"


@app.middleware("http")
async def page(request: Request, call_next):
    """Serve the built page (frontend/dist, after `npm run build`) on the same port, so the launcher (N2) needs one
    process. Only GETs outside /api/; without a build, only the API is served. Defined before `localhost_only`, so the host
    check comes first here too."""
    path = request.url.path
    if request.method == "GET" and not path.startswith("/api") and path not in ("/docs", "/redoc", "/openapi.json") \
            and (DIST / "index.html").exists():
        from fastapi.responses import FileResponse, RedirectResponse
        f = (DIST / path.lstrip("/")).resolve()
        if path.rstrip("/") == "/desk":   # an old bookmark: that page's content is Ideas > Strategies and the Modeler since 24 Dec 2026
            return RedirectResponse("/#strategy/how")
        if path.startswith("/assets/") and not f.is_file():     # a script of the version before an update: never the main page in its place (BUG-220)
            return JSONResponse({"detail": "not in this version"}, status_code=404, headers={"Cache-Control": "no-store"})
        if not f.is_file() or DIST.resolve() not in f.parents:
            f = DIST / "index.html"
        if f.name == "index.html":   # 19 Dec: always revalidate the HTML so a deploy shows on a normal refresh
            return FileResponse(f, headers={"Cache-Control": "no-cache"})
        return FileResponse(f)
    return await call_next(request)


# 13 Dec 2026: the desk study page (a local HTML file, so its Origin is "null") may read these market-data GETs and
# nothing else. Only `Origin: null` is answered, so an ordinary website open in the same browser still can't read the
# hub. Never the token (/api/shell), accounts, positions or any POST.
DESK_PAGE_GETS = frozenset({"/api/health", "/api/market/vix-conditions", "/api/market/volatility", "/api/market/ohlcv",
                            "/api/stocks/iv"})


@app.middleware("http")
async def localhost_only(request: Request, call_next):
    """Refuse requests not addressed to localhost, or to the private link by him (DNS rebinding could otherwise read the token)."""
    if not security.request_ok(request):
        return JSONResponse({"detail": "host not allowed"}, status_code=403)
    if request.method == "POST" and keeper.current and keeper.current.closing:      # it would not go along any more
        return JSONResponse({"detail": "The hub is moving to the other computer: nothing was saved. Do it there in a moment.", "waiting": True}, status_code=503)
    resp = await call_next(request)
    if request.method == "GET" and request.url.path in DESK_PAGE_GETS and request.headers.get("origin") == "null":
        resp.headers["Access-Control-Allow-Origin"] = "null"
        resp.headers["Vary"] = "Origin"
    return resp


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "app": "trading-hub"}     # the phone copy checks it is really talking to the hub


@app.get("/api/shell")
def shell() -> dict:
    """What the top bar needs. Also hands the page its POST token (BUG-16)."""
    st = state.get()
    s = st.settings
    t = clock.now_et()
    accounts = s.get("accounts", {}) or {}
    configured = bool(accounts) and all(v and v != "U0000000" for v in accounts.values())
    tws_cfg = s.get("tws", {}) or {}
    tws = st.tws.status.public(accounts) if st.tws else {
        "port": tws_cfg.get("port"), "connected": False, "mode": port_mode(tws_cfg.get("port")),
        "readonly": True, "last_error": "not started", "client_id": tws_cfg.get("read_client_id"),
    }
    return {
        "tabs": TABS,
        "landing": clock.landing_tab(t),
        "et": t.strftime("%H:%M"),
        "melbourne": t.astimezone(clock.MELBOURNE).strftime("%H:%M"),
        "session": clock.session_phase(t),
        "minutes_to_last_hour": clock.minutes_to_last_hour(t),
        "clock": session_service.window(t),   # 23 Dec: the one clock and countdown, in the top bar
        "account": s.get("app", {}).get("default_account", "MGN"),
        "accounts": sorted(accounts),  # aliases only, never IDs
        "tws": tws,
        "staging_enabled": bool(s.get("staging", {}).get("enabled", False)),
        "configured": configured,  # False until settings.local.yaml has real account IDs
        "unconfirmed_closes": _unconfirmed_closes(st),
        "paused": list(paused(s)),   # strategy families you paused: the pages leave them out of new-trade screens
        "phone_notes": _phone_notes(),  # 19 Dec: open notes written on the phone companion
        "snapshot": _snapshot(st),   # 11 Dec: the decision snapshot's id; the page reloads every panel when it moves
        "twin": keeper.view(),      # 30 Dec 2026: the other computer, and whether it gets his latest data
        "token": security.TOKEN,
    }


def _snapshot(st) -> dict | None:
    from trading_hub import snapshot
    try:
        return snapshot.peek(st)
    except Exception:  # noqa: BLE001 - the shell must answer; the panels say what is missing
        return None


def _phone_notes() -> int:
    try:
        return len(phone_api.service.inbox(200, open_only=True))
    except Exception:  # noqa: BLE001 - the shell must answer
        return 0


def _unconfirmed_closes(st) -> list[dict]:
    """Newest-day index closes flagged as a >25% jump with no later close yet: maybe a bad print, maybe a real crash.
    They are left out of every series() read until the next close settles it, so the shell shows them (never silent)."""
    try:
        rows = MarketStore(st.con, st.lock).query(
            "SELECT symbol, date, close, prev FROM index_suspect WHERE next IS NULL AND close > 0 AND prev > 0 ORDER BY date DESC, symbol")
    except Exception:  # noqa: BLE001 - table missing on a fresh DB, or a read failure: show nothing rather than break the shell
        return []
    return [{"symbol": r["symbol"], "date": r["date"], "close": r["close"], "prev": r["prev"],
             "change_pct": round(100 * (r["close"] / r["prev"] - 1), 2)} for r in rows]


@app.get("/api/freshness")
def freshness_all() -> list[dict]:
    """One row per data source: ok / stale / failed / missing, with age and last error."""
    st = state.get()
    rows = st.fresh.all()
    try:   # 13 Dec (sync audit #3): the same status Data sources shows (adds 'behind'); "state" itself is unchanged
        from trading_hub.system import sources
        v = sources.view_by_fresh(st)
    except Exception:  # noqa: BLE001 - chips fall back to their own state
        v = {}
    return [{**r, "view": v.get(r.get("source"))} for r in rows]


@app.get("/api/tws")
def tws_status() -> dict:
    st = state.get()
    if not st.tws:
        return {"connected": False, "last_error": "not started"}
    return st.tws.status.public(st.settings.get("accounts"))
