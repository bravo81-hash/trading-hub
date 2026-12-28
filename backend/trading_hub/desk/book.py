"""The open book as the Desk page's Visual Lab reads it: Risk's own inputs, graphs and plans, kept 30 s.

Nothing is worked out here that Risk does not already show: the marks are risk.inputs, the curves risk.graph and the exit
text risk.plans. (Until 22 Dec 2026 this lived in the separate Markets / Index / Stocks pages.) Read-only.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger(__name__)
# underlyings that count as Index; everything else is Stocks
INDEX_UNDERLYINGS = ("SPX", "RUT", "SPXW", "RUTW", "XSP")
POSITIONS_TTL_S = 30.0
_LOCK = threading.RLock()
_POS: dict = {"at": 0.0, "data": None}


def invalidate() -> None:
    with _LOCK:
        _POS.update(at=0.0, data=None)


def tws_connected(st) -> bool:
    return bool(st.tws and getattr(st.tws.status, "connected", False))


def _safe(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception:  # noqa: BLE001 - a missing panel is shown as missing, never breaks the page
        log.debug("open book: %s failed", getattr(fn, "__name__", fn), exc_info=True)
        return None


def positions(st, refresh: bool = False) -> dict:
    """The Risk inputs (live marks, or the labelled demo book) priced by the risk model, kept POSITIONS_TTL_S."""
    from trading_hub.api import risk_trades
    from trading_hub.risk import graph, inputs, plans
    data = _safe(inputs.current, st)
    with _LOCK:
        cached = _POS["data"]
        if not refresh and cached is not None and time.time() - _POS["at"] <= POSITIONS_TTL_S:
            # a cached "missing" must not hide marks that arrived since (startup positions + risk refresh)
            if not (cached.get("status") == "missing" and data):
                return cached
    if not data:
        out = {"status": "missing", "why": "No option marks yet: connect TWS (read-only) and run Positions / Risk.",
               "trades": [], "demo": False, "plans": {}}
    else:
        now = risk_trades._now(data)
        out_tr = []
        for t in data.get("trades") or []:
            g = _safe(graph.trade_graph, t, now) or {"status": "missing", "why": "risk graph failed"}
            out_tr.append({"raw": t, "graph": g})
        pl = {}
        try:
            for p in plans.plans(data["trades"], now, plans.PlanStore(st.con, st.lock).all(), data.get("stats")):
                pl[p.get("key") or p.get("id")] = p
        except Exception:  # noqa: BLE001
            pl = {}
        out = {"status": "ok", "trades": out_tr, "demo": bool(data.get("demo")), "source": data.get("source"),
               "as_of": data.get("as_of"), "plans": pl, "priced_at": now.isoformat()}
    with _LOCK:
        _POS.update(at=time.time(), data=out)
    return out


def flags(p: dict | None, dte: int | None, notice: str | None = None) -> list[dict]:
    """Exit flags for one open trade: its card's plan, the first expiry, and `notice` (market_notice)."""
    flags = []
    plan = (p or {}).get("plan") or {}
    act, label = plan.get("act"), plan.get("label") or ""
    if act == "close" and "target" in label.lower():
        flags.append({"kind": "PT", "tone": "g", "text": plan.get("why") or label})
    elif act == "close" and "stop" in label.lower():
        flags.append({"kind": "SL", "tone": "r", "text": plan.get("why") or label})
    elif act in ("close", "exit"):
        flags.append({"kind": "EXIT", "tone": "a", "text": plan.get("why") or label})
    elif act in ("adjust", "roll", "decide", "review"):
        flags.append({"kind": "ADJUST", "tone": "a", "text": plan.get("why") or label})
    if (plan.get("regime") or {}).get("exit"):
        flags.append({"kind": "REGIME", "tone": "r", "text": "VIX/VIX3M exit line reached (card rule)"})
    if dte is not None and dte < 0:
        flags.append({"kind": "DTE", "tone": "n", "text": f"first expiry passed ({-dte} days ago): demo / stale marks"})
    elif dte is not None and dte <= 7:
        flags.append({"kind": "DTE", "tone": "a" if dte > 1 else "r", "text": f"{dte} DTE to the first expiry" + (" · pin risk" if dte <= 2 else "")})
    if notice:
        flags.append({"kind": "REGIME", "tone": "a", "text": notice})
    if not flags:
        flags.append({"kind": "HOLD", "tone": "n", "text": (plan.get("why") or "No exit rule hit")})
    return flags


def market_notice(st) -> dict[str, str | None]:
    """{index, stocks}: one line when the hub's shared decision says no new trades, else None. It is about ENTRIES, so it
    is a note on a held trade, never an exit signal."""
    from trading_hub import snapshot
    from trading_hub.api import market as M
    from trading_hub.session import check as C
    out: dict[str, str | None] = {"index": None, "stocks": None}
    fams = [f for f in getattr(_safe(snapshot.get, st), "families", None) or [] if not f.get("watch")]
    if fams and all(f.get("size") == C.STAND_ASIDE for f in fams):
        out["index"] = f"No new index trades today: every strategy is on Stand aside ({fams[0].get('why')})"
    label = (((_safe(M.get_regime) or {}).get("banner") or {}).get("label")) or ""
    if label.lower().startswith("risk-off"):
        out["stocks"] = "Market regime is Risk-off: no new bullish stock trades"
    return out
