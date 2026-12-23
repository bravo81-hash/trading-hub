"""C5 Index: the inputs every scanner shares, gathered once per request.

The chain is the A14 scanner's (TWS, client 50) in market meta; the recorded surface, CBOE and index history are
C4's tables; your A14 and calendar records come from the C7 journal and evidence (ONE report), cached for 10 minutes
because they read files. Account and SMSF rules come from the global account picker (alias). Read-only throughout.
"""
from __future__ import annotations

import threading
import time
from typing import Any

from trading_hub.core import clock, freshness, smsf
from trading_hub.market import vix_readiness
from trading_hub.market.store import Store

from . import a14, cfg, conflicts

freshness.register("index_chain", "Index chain (TWS)", clock.QUOTE_MAX_MIN, market_hours_only=True)

_LOCK = threading.Lock()
_CACHE: dict = {}
TTL_S = 600


def _cached(key, fn, ttl=TTL_S):
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
    v = fn()
    with _LOCK:
        _CACHE[key] = (time.monotonic(), v)
    return v


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def store_of(st) -> Store:
    return Store(st.con, st.lock)


def rv20(store: Store) -> dict:
    return {s: a14.realised_vol(store.series(s).tolist()) for s in ("SPX", "RUT")}


def trends(store: Store) -> dict:
    return {s: vix_readiness.trend(store, s) for s in ("SPX", "RUT")}


def backtest_data(st) -> dict | None:
    """review/backtest's daily frame (C7), or None when the index history isn't there yet."""
    from trading_hub.review import backtest as BT
    from trading_hub.review import service as RS
    from trading_hub.review import store as RV

    def load():
        db = RV.from_state(st)
        try:
            return BT.load(RS.series_from(db), RS.bars_from(db))
        except (ValueError, KeyError, IndexError):
            return None
    return _cached("bt_data", load, ttl=3600)


def backtest_result(st) -> dict | None:
    import json

    from trading_hub.review import store as RV
    raw = RV.from_state(st).get_meta("backtest")
    return json.loads(raw) if raw else None


def journal(st) -> dict:
    """{rows, trades, status, why}: the C7 journal book (closed and open, ONE report). Empty when there is no report."""
    from trading_hub.review import service as RS
    from trading_hub.review import store as RV

    def load():
        try:
            p = RS.journal_payload(RV.from_state(st), st.settings)
        except Exception as e:  # noqa: BLE001  shown on the page, not hidden
            return {"rows": [], "trades": [], "status": "error", "why": f"{type(e).__name__}: {e}"}
        J = p.get("journal") or {}
        return {"rows": J.get("book") or [], "trades": J.get("trades") or [], "status": p.get("status"), "why": p.get("why")}
    return _cached("journal", load)


def evidence_trades(st) -> list[dict]:
    from trading_hub.review import service as RS
    from trading_hub.review import store as RV

    def load():
        try:
            return ((RS.evidence_payload(RV.from_state(st), st.settings).get("evidence") or {}).get("trades")) or []
        except Exception:  # noqa: BLE001
            return []
    return _cached("evidence", load)


def entry_days(trades: list[dict]) -> dict:
    """Closed calendar-family trades by US entry weekday (Saturday counted as Friday): n, P&L, win rate. OD analytics.py:240."""
    from datetime import date

    from trading_hub.review.trades import CALENDAR_FAMILY
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    by: dict = {}
    for t in trades:
        if t.get("strategy") not in CALENDAR_FAMILY or t.get("pnl") is None or not t.get("entry_us"):
            continue
        wd = min(date.fromisoformat(t["entry_us"]).weekday(), 4)
        b = by.setdefault(wd, {"n": 0, "pnl": 0.0, "win": 0})
        b["n"] += 1
        b["pnl"] += t["pnl"]
        b["win"] += t["pnl"] > 0
    return {names[k]: {**v, "pnl": round(v["pnl"]), "win_rate": v["win"] / v["n"]} for k, v in sorted(by.items())}


def account_mode(st, account: str | None) -> str:
    """The account picker's alias (MGN / SMSF ...); default `default_account`."""
    return smsf.alias(account) or smsf.alias((st.settings or {}).get("default_account")) or "MGN"


def clash_scope(account: str | None) -> str | None:
    """The accounts the A13 leg-clash check reads: the picked alias, or None = every account when "All" (or nothing)
    is picked. Unlike `account_mode`, never falls back to the default account: FLY read every account TWS could see."""
    a = (account or "").strip().upper()
    return None if not a or a == "ALL" else a


def decorate(st, cands: list[dict], underlying: str, account: str, scope: str | None) -> dict:
    """A13 conflicts and SMSF status on each candidate (with `legs`); returns the position-check summary.
    ``account`` = account_mode (SMSF rules); ``scope`` = clash_scope (whose positions are checked)."""
    chk = conflicts.position_check(st.extras.get("positions"), st.settings, scope, underlying)
    conflicts.annotate(cands, chk, st.settings)
    for c in cands:
        if smsf.is_smsf(account):
            c["smsf"] = smsf.check(underlying, c.get("legs") or [], st.settings)
        else:
            c["smsf"] = None
    return chk.as_dict()


def readiness_sizes(store: Store) -> dict:
    """{SPX|RUT: readiness size} from C4's readiness bar (its "A14 SPX" / "A14 RUT" rows); {} when it can't be read."""
    from trading_hub.index import board
    from trading_hub.market import econ
    try:
        ev, feed = econ.big_events(store)
        # 11 Dec (one verdict): with the same live VIX reading as the header and the gates (was the last close)
        v = vix_readiness.readiness_now(store, events=ev, events_feed=feed, live=board.vol_now(store))
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for s in v.get("strategies") or []:
        name = str(s.get("name") or "")
        if name.startswith("A14 "):
            out[name.split()[-1]] = s.get("size")
    return out


def nav_min(st, account: str | None = None) -> float | None:
    """The smaller NAV of the traded accounts in US$ (both accounts trade the same lots), from the risk cycle.
    With an account alias picked (not "All"), that account's NAV only."""
    risk = st.extras.get("risk") or {}
    rates = (risk.get("_feed") or {}).get("usd_rates") or {}  # account currency per US$, from IBKR
    navs: list[float] = []
    per = risk.get("per_account") or {}
    if account and account in per:
        per = {account: per[account]}
    for a, v in per.items():
        nav, cur = v.get("nav"), (v.get("nav_currency") or "").upper()
        if not nav:
            continue
        if cur == "USD":
            navs.append(float(nav))
        elif rates.get(a):  # e.g. an AUD account: IBKR's own rate, never a guessed one
            navs.append(float(nav) / float(rates[a]))
        else:  # a non-USD account without IBKR's rate leaves the size missing rather than mixing currencies
            return None
    return min(navs) if navs else None


def state_of(st: Any) -> dict:
    return {"store": store_of(st), "settings": st.settings, "index": cfg(st.settings)}
