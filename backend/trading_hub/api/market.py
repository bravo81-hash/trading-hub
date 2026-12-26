"""Market tab routes (C4): reads are GET, refresh / record are POST with the token (P2 security)."""
from __future__ import annotations

import math
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from trading_hub import state
from trading_hub.core import clock, security
from trading_hub.market import analytics, econ, regime, season, service, smile, surface
from trading_hub.market import vix_readiness as vr
from trading_hub.market.store import Store

router = APIRouter(prefix="/api/market", tags=["market"])


def _clean(o):
    """NaN / inf -> None so missing stays missing in JSON (OD app.py:33)."""
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else o
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if hasattr(o, "item") and not isinstance(o, (str, bytes)):
        try:
            return _clean(o.item())
        except (ValueError, AttributeError):
            pass
    return o


def store() -> Store:
    st = state.get()
    return Store(st.con, st.lock)


def _run(fn, *a, **kw):
    try:
        return _clean(fn(*a, **kw))
    except LookupError as e:
        return {"error": str(e), "missing": True}


@router.get("/regime")  # D1 (heuristic) + D2 (validated)
def get_regime() -> dict:
    s = store()
    frames = {}
    for t in regime.PV_ETFS:
        b = s.bars(t)
        if len(b):
            frames[t] = b.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
    vix = s.dseries("VIX")
    if len(vix):
        frames["^VIX"] = vix.to_frame("Close")
    d1 = regime.regime_summary(frames, {"regime": regime.PV_REGIME, "universe": {"etf": regime.PV_ETFS}}, []) if frames else None
    spx = s.bars("^GSPC")
    d2 = None
    if len(spx) and len(vix):
        spx = align_to(spx, vix)   # 11 Dec: SPX 10 Dec was read against VIX 9 Dec (CBOE posts a day later)
    if len(spx) >= 210 and len(vix):
        spx = spx.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
        reg = regime.analyse_regime(spx, vix, s.dseries("VIX9D"), s.dseries("VIX3M"), s.dseries("VIX6M"),
                                    regime.FLY_SETTINGS, as_of=spx.index[-1].date().isoformat(), source="yfinance + CBOE")
        d2 = regime.regime_payload(reg)
    if d1 is not None and d1.get("breadth") is None:
        # PV's down-volume panic proxy needs 10+ single stocks' daily bars; the Market refresh loads ETFs only.
        d1["breadth_why"] = "panic proxy needs the Stocks scan's prices (10+ stocks); not loaded"
    # 11 Dec (freshness): the header strip labels each reading with the date of its newest daily bar
    day = lambda f: str(f.index[-1])[:10] if f is not None and len(f) else None  # noqa: E731
    asof = {"banner": max((day(f) for k, f in frames.items() if k != "^VIX"), default=None) if frames else None,
            "big_move": day(spx) if d2 is not None else None}
    asof["behind"] = _behind(asof)
    return _clean({"banner": d1, "big_move": d2, "missing": d1 is None and d2 is None, "asof": asof})


def _behind(asof: dict) -> dict:
    """Sessions each daily reading's date is behind the last finished session (0 = current), for the header's amber tags."""
    from trading_hub.core import clock
    out = {}
    for k, v in asof.items():
        if k in ("behind", "vol_live") or not v or not str(v)[:4].isdigit() or str(v)[4:5] != "-":
            continue
        try:
            out[k] = clock.sessions_behind(str(v)[:10])
        except ValueError:
            pass
    return out


def align_to(frame, ref):
    """`frame` cut to dates up to `ref`'s last date, so a signal never mixes today's SPX with yesterday's VIX."""
    import pandas as pd
    last = pd.Timestamp(ref.index[-1]).normalize()
    idx = pd.DatetimeIndex(frame.index)
    idx = idx.tz_localize(None) if idx.tz is not None else idx
    return frame[idx.normalize() <= last]


@router.get("/vix-conditions")  # D3
def get_vixcond() -> dict:
    out = _run(vr.vixcond_now, store())
    if isinstance(out, dict):   # 13 Dec (sync audit #7): the snapshot's gates, so the VIX9D/VIX tile uses 0.96, not its own cut-offs
        try:
            from trading_hub import snapshot
            out = {**out, "gates_now": snapshot.gate_summary(snapshot.get(state.get()))}
        except Exception:  # noqa: BLE001 - tiles fall back to "gates not known"
            out = {**out, "gates_now": None}
    return out


@router.get("/readiness")  # D3
def get_readiness() -> dict:
    """11 Dec: the decision snapshot's readiness (the same object Session and Index read), with its id."""
    from trading_hub import snapshot
    snap = snapshot.get(state.get())
    return ({**snap.readiness, "snapshot": snap.meta(), "gates_now": snapshot.gate_summary(snap)}
            if isinstance(snap.readiness, dict) else snap.readiness)


def _live_vol() -> dict | None:
    """11 Dec: the index chain's live VIX levels (None outside a current chain), so readiness and the gates agree."""
    try:
        from trading_hub.index import board
        from trading_hub.index import service as IS
        return board.vol_now(IS.store_of(state.get()))
    except Exception:  # noqa: BLE001 - no chain: readiness uses closes, as before
        return None


@router.get("/warnings")  # D4a
def get_warnings() -> dict:
    return _run(vr.warnings_now, store())


@router.get("/breadth")  # D4b
def get_breadth() -> dict:
    return _run(analytics.breadth, store())


@router.get("/volatility")  # D4c
def get_volatility() -> dict:
    return _run(analytics.volatility, store())


@router.get("/sectors")  # D4d
def get_sectors() -> dict:
    return _run(analytics.sectors, store())


@router.get("/cross-asset")  # D4e (calendar: /calendar)
def get_cross() -> dict:
    return _run(analytics.cross_asset, store())


@router.get("/watchlist")  # D4f
def get_watch(symbols: str | None = None) -> dict:
    syms = [x.strip() for x in symbols.split(",") if x.strip()] if symbols else None
    return _run(analytics.watchlist, store(), syms)


@router.get("/ohlcv")
def get_ohlcv(symbol: str, interval: str = Query("1D", pattern="^1[DW]$"), count: int = Query(300, ge=1, le=5000), adj: bool = False) -> dict:
    try:
        return _clean(analytics.ohlcv(store(), symbol, interval, count, adj))
    except LookupError as e:
        return {"success": False, "error": str(e)}


@router.get("/calendar")  # D6
def get_calendar(date_from: str | None = None, date_to: str | None = None, days: int = Query(14, ge=1, le=120)) -> dict:
    """Default window: today (US/ET) and the next `days` days, so the list stays short."""
    if not date_from and not date_to:
        d0 = clock.us_date(clock.now_et())
        date_from, date_to = d0.isoformat(), (d0 + timedelta(days=days)).isoformat()
    return _run(econ.calendar, store(), date_from, date_to)


@router.get("/releases-past")  # D6, used by the Index checks
def get_releases_past(expiry: str) -> dict:
    s = store()
    return _clean(econ.releases_past(econ.releases(s), expiry))


@router.get("/seasonality")  # D7
def get_season(sym: str = Query("SPX", pattern="^(SPX|NDX|RUT|DJI|VIX)$"), lookback: int = Query(20, ge=0, le=100),
               cycle: str = Query("all", pattern="^(all|same)$")) -> dict:
    return _run(season.compute, store(), sym, lookback, cycle, clock.us_date())


@router.get("/term")  # E1
def get_term() -> dict:
    return _run(surface.term_structure, store())


@router.get("/recorder")  # E2 status
def get_recorder() -> dict:
    return _clean(surface.recorder_status(store()))


@router.get("/skew")  # E3
def get_skew(symbol: str = Query("SPX", pattern="^(SPX|RUT)$"), tenor: int = Query(30, ge=7, le=180)) -> dict:
    return _run(surface.skew_iv, store(), symbol, tenor)


@router.get("/smile")  # E7
def get_smile(symbol: str = Query("SPX", pattern="^(SPX|RUT)$"), tenor: int = Query(45)) -> dict:
    if tenor not in smile.TENORS:
        raise HTTPException(422, f"tenor must be one of {', '.join(map(str, smile.TENORS))}")
    return _run(smile.page, store(), symbol, tenor)


@router.get("/expected")  # E4
def get_expected() -> dict:
    held = _holdings() if (state.get().extras.get("positions") or {}).get("legs") is not None else None
    return _clean(surface.expected_payload(store(), held=held))


@router.post("/refresh", dependencies=[Depends(security.require_token)])
async def post_refresh(breadth: bool = True) -> dict:
    st = state.get()
    return _clean(await run_in_threadpool(service.refresh_all, store(), st.fresh, breadth=breadth))


def _chain():
    from trading_hub.market.chain import TwsChain
    try:
        return TwsChain(state.get().tws)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e


@router.post("/record", dependencies=[Depends(security.require_token)])  # E2, manual
async def post_record() -> dict:
    res = await surface.record_all(store(), _chain(), note="manual")
    bad = {k: v["error"] for k, v in res.items() if isinstance(v, dict) and "error" in v}
    fresh = state.get().fresh
    if bad:  # a partial recording is a failure the page must show, not a quiet success
        why = "; ".join(f"{k}: {v}" for k, v in bad.items())
        fresh.failed("recorder", why)
        raise HTTPException(502, f"recorded {', '.join(k for k in res if k not in bad) or 'nothing'}; failed {why}")
    fresh.ok("recorder")
    return _clean(res)


def _holdings() -> dict:
    """{underlying: {settlement expiry: [leg labels]}} of open option legs in the last C1 positions cycle (aliases
    only). TWS dates an index monthly by its last trading day; the chain here is keyed by the day it settles."""
    from trading_hub.index.conflicts import settle_expiry
    out: dict = {}
    for lg in (state.get().extras.get("positions") or {}).get("legs") or []:
        if lg.get("right") in ("C", "P") and lg.get("qty") and lg.get("expiry"):
            out.setdefault(lg["underlying"], {}).setdefault(
                settle_expiry(lg.get("tradingClass") or lg["underlying"], lg["expiry"]), []).append(
                {"label": lg.get("label"), "qty": lg["qty"], "account": lg.get("account")})
    return out


@router.post("/expected/refresh", dependencies=[Depends(security.require_token)])  # E4
async def post_expected() -> dict:
    return _clean(await surface.refresh_expected(store(), _chain(), _holdings()))
