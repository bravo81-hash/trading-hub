"""Refresh orchestration for the Market tab: pulls the sources into the store and reports freshness.

Every fetcher is injectable (`get` for HTTP, `download` for yfinance, `members` for K8), so the
whole refresh runs offline in tests. A failing source keeps its last good rows.
"""
from __future__ import annotations

import json

from trading_hub.core import clock, freshness
from trading_hub.market import analytics, econ
from trading_hub.sources import cboe, memberships, report, yfinance_src

freshness.register("recorder", "Surface recorder", 26 * 60, market_hours_only=False)
freshness.register("breadth", "Breadth (member closes)", 26 * 60, market_hours_only=False)
# Full-period history: vixcond / seasonality (the indexes) and the 2010+ warning statistics
# (SPY, ES=F, the six sector ETFs) and the HYG-crash condition. The 2-year refresh alone
# would shrink those windows without saying so.
HISTORY = ["^GSPC", "^RUT", "^NDX", "^DJI", "SPY", "HYG", "ES=F", "XLK", "XLY", "XLC", "XLP", "XLU", "XLV"]


def refresh_cboe(store, fresh=None, get=None, now=None) -> dict:
    data = report(fresh, "cboe", lambda: cboe.fetch(get=get))
    for sym, rows in data.items():
        store.put_index(rows)
        if rows:
            store.set_meta(f"cboe_through:{sym}", max(r[1] for r in rows))
    store.set_meta("cboe_refreshed", clock.now_et(now).isoformat(timespec="seconds"))
    return {s: len(r) for s, r in data.items()}


# Yahoo index bars that also feed index_daily, read by trend(), realized vol (D4c) and the
# surface's spot history. 11 Dec: a finished session's close takes the latest pull; today's forming bar waits for the close.
INDEX_MIRROR = {"^GSPC": "SPX", "^RUT": "RUT", "^NDX": "NDX", "^DJI": "DJI"}


def refresh_yahoo(store, fresh=None, download=None, symbols=None, period="2y") -> int:
    missing: list[str] = []
    rows = report(fresh, "yahoo", lambda: yfinance_src.fetch_bars(symbols or analytics.MARKET_SYMBOLS, period, download, missing))
    n = store.put_bars(rows)
    store.fill_index([(INDEX_MIRROR[r[0]], r[1], r[5]) for r in rows if r[0] in INDEX_MIRROR and r[5] is not None and r[5] == r[5]])
    if missing:  # a partial batch: those tickers keep old bars, so the Yahoo chip must not read fresh
        if fresh is not None:
            fresh.failed("yahoo", f"no new bars for {', '.join(missing)} (their last bars kept)")
        return {"rows": n, "missing": missing, "error": f"no new bars for {', '.join(missing)}"}
    return n


# 12 Dec: VVIX and RVX too. Readiness reads them on the same day as VIX, so a session-late CBOE file left its
# verdict "data missing" after the bell while VIX/VIX3M/VIX9D were already filled.
VIX_MIRROR = {"^VIX": "VIX", "^VIX3M": "VIX3M", "^VIX9D": "VIX9D", "^VVIX": "VVIX", "^RVX": "RVX"}


def refresh_vix_closes(store, download=None, now=None) -> dict:
    """11 Dec: Yahoo's VIX-family closes (12 Dec: + VVIX, RVX) for sessions CBOE hasn't posted yet (store.fill_vix_provisional)."""
    rows = yfinance_src.fetch_bars(list(VIX_MIRROR), "1mo", download)
    n = store.fill_vix_provisional([(VIX_MIRROR[r[0]], r[1], r[5]) for r in rows if r[0] in VIX_MIRROR], now)
    return {"rows": n}


def refresh_breadth(store, fresh=None, get=None, download=None, now=None) -> dict:
    sp, ndx = report(fresh, "members", lambda: memberships.fetch_members(get))

    def prices():  # tracked apart from the member list: a failed download leaves old breadth, shown as stale
        px = yfinance_src.member_closes(sorted(set(sp) | set(ndx)), "2y", download)
        return analytics.compute_breadth(px, sp, ndx)
    rows = report(fresh, "breadth", prices)
    store.put_index(rows)
    store.set_meta("breadth_refreshed", clock.now_et(now).isoformat(timespec="seconds"))
    store.set_meta("breadth_members", json.dumps({"spx": len(sp), "ndx": len(ndx)}))
    return {"points": len(rows)}


def refresh_all(store, fresh=None, get=None, download=None, now=None, breadth=True) -> dict:
    """Everything except the TWS-backed recorder / expected moves. Returns {step: result or error}."""
    out = {}
    steps = [("cboe", lambda: refresh_cboe(store, fresh, get, now)),
             ("yahoo", lambda: refresh_yahoo(store, fresh, download)),
             ("history", lambda: refresh_yahoo(store, fresh, download, HISTORY, "max")),
             ("vix_closes", lambda: refresh_vix_closes(store, download, now)),
             ("calendar", lambda: econ.refresh(store, fresh, get, now) or "ok")]
    if breadth:
        steps.append(("breadth", lambda: refresh_breadth(store, fresh, get, download, now)))
    for name, fn in steps:
        try:
            out[name] = fn()
        except Exception as e:  # one source down must not stop the others
            out[name] = {"error": f"{type(e).__name__}: {e}"}
    gaps = [t for k in ("yahoo", "history") if isinstance(out.get(k), dict) for t in out[k].get("missing") or []]
    if gaps and fresh is not None:  # the later Yahoo step must not mark a partial earlier one fresh
        fresh.failed("yahoo", f"no new bars for {', '.join(sorted(set(gaps)))} (their last bars kept)")
    store.set_meta("market_refreshed", clock.now_et(now).isoformat(timespec="seconds"))
    return out


async def recorder_loop(st, interval_s: float = 60.0) -> None:
    """E2 schedule: once per session at 15:40 ET, through the shared read-only TWS connection."""
    import asyncio

    from trading_hub.market import surface
    from trading_hub.market.chain import TwsChain
    from trading_hub.market.store import Store
    s = Store(st.con, st.lock)
    while True:
        try:
            if st.tws is not None and st.tws.status.connected and surface.record_due(s):
                res = await surface.record_all(s, TwsChain(st.tws), only=surface.missing_today(s))
                bad = {k: v["error"] for k, v in res.items() if isinstance(v, dict) and "error" in v}
                if bad:  # retried next minute until 16:15 ET; the chip says which symbol failed
                    st.fresh.failed("recorder", "; ".join(f"{k}: {v}" for k, v in bad.items()))
                else:
                    st.fresh.ok("recorder")
        except Exception as e:  # keep the loop alive; the freshness chip shows the failure
            st.fresh.failed("recorder", f"{type(e).__name__}: {e}")
        await asyncio.sleep(interval_s)
