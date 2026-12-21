"""Three fast workspaces: Markets, Index (SPX/RUT) and Stocks (18 Dec 2026).

One backend, one shared RegimeState and PositionsCache. Every read here comes from data the hub already holds
(daily bars, CBOE closes, the last chain / board build, the Risk inputs). Nothing in this module starts an option-chain
scan on its own: index chains refresh only on POST /index/scan, and a stock chain is read only when one ticker is
clicked (profile). Read-only except staging tickets, which go through tickets.create (clash + SMSF checked on the
server) and are only ever staged transmit=False by the staging process.
"""
from __future__ import annotations

import math
import threading
import time
from datetime import date, datetime, timedelta

from trading_hub.core import clock, pricing, smsf

INDEXES = ("SPX", "RUT")
# underlyings that belong to the Index workspace (Manage rows, regime flags); everything else is Stocks.
# desk/live_positions.py uses the same tuple so the Visual Lab and Manage never disagree.
INDEX_UNDERLYINGS = INDEXES + ("SPXW", "RUTW", "XSP")
REGIME_TTL_S = 120.0
POSITIONS_TTL_S = 30.0
MULT = 100

_LOCK = threading.RLock()
_REGIME: dict = {"at": 0.0, "data": None}
_POS: dict = {"at": 0.0, "data": None}
_OVERRIDE: dict = {"index": None, "stocks": None}   # "allow" | "stand_down" | None


def invalidate() -> None:
    from trading_hub.core import respcache
    with _LOCK:
        _REGIME.update(at=0.0, data=None)
        _POS.update(at=0.0, data=None)
        _SCREEN_CACHE.clear()
    respcache.bump()


# ------------------------------------------------------------------------------------------------ clocks
def clocks() -> dict:
    t = clock.now_et()
    mel = t.astimezone(clock.MELBOURNE)
    zone = mel.tzname() or "Melbourne"
    phase = clock.session_phase(t)
    return {"et": t.strftime("%H:%M"), "et_date": t.strftime("%a %d %b"), "melbourne": mel.strftime("%H:%M"),
            "melbourne_zone": zone, "phase": phase,
            "last_hour": "14:30-16:00 ET / " + datetime.combine(t.date(), datetime.strptime("14:30", "%H:%M").time(), tzinfo=clock.ET).astimezone(clock.MELBOURNE).strftime("%H:%M")
            + "-" + datetime.combine(t.date(), datetime.strptime("16:00", "%H:%M").time(), tzinfo=clock.ET).astimezone(clock.MELBOURNE).strftime("%H:%M") + " " + zone,
            "minutes_to_last_hour": clock.minutes_to_last_hour(t)}


def tws_status(st) -> dict:
    up = bool(st.tws and getattr(st.tws.status, "connected", False))
    return {"connected": up, "label": "LIVE" if up else "OFFLINE",
            "detail": None if up else (getattr(getattr(st.tws, "status", None), "last_error", None) or "TWS not connected")}


# ------------------------------------------------------------------------------------------------ regime
def _spy(store) -> dict:
    b = store.bars("SPY", adj=True)
    if b is None or len(b) < 50:
        b = store.bars("SPY")
    if b is None or len(b) < 50:
        return {"close": None, "sma50": None, "sma200": None, "above50": None, "above200": None, "date": None}
    c = b["c"].astype(float)
    sma50 = float(c.rolling(50).mean().iloc[-1])
    sma200 = float(c.rolling(200, min_periods=150).mean().iloc[-1]) if len(c) >= 150 else None
    last = float(c.iloc[-1])
    chg = (last / float(c.iloc[-2]) - 1) * 100 if len(c) > 1 else None
    return {"close": round(last, 2), "sma50": round(sma50, 2), "sma200": round(sma200, 2) if sma200 else None,
            "vs50_pct": round((last / sma50 - 1) * 100, 2), "above50": last > sma50,
            "above200": (last > sma200) if sma200 else None, "chg_pct": round(chg, 2) if chg is not None else None,
            "date": str(b.index[-1])[:10],
            "spark": [round(float(x), 2) for x in c.iloc[-60:]]}


def _safe(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception:  # noqa: BLE001 - a missing panel is shown as missing, never breaks the workspace
        return None


def _index_families(st) -> list[dict]:
    """Index families exactly as the hub's one decision snapshot sizes them (snapshot.for_account): the VIX/VIX3M gate,
    A14's VIX9D/VIX < 0.96 front gate, and Readiness / Big-move sizing. Never a separate verdict."""
    from trading_hub import snapshot
    labels = {"a14": "A14 put BWB", "f49": "F49 put fly", "put_bwb": "Put BWB (FLY)", "fly": "Fly + call diagonal",
              "cal": "Calendars"}
    d = _safe(snapshot.for_account, st, None) or {}
    gn = {f.get("family"): f for f in ((d.get("gates_now") or {}).get("families") or [])}
    fams = {f.get("family"): f for f in (d.get("families") or [])}
    out = []
    for fam in ("a14", "f49", "put_bwb", "fly", "cal"):
        g = gn.get(fam) or {}
        f = fams.get(fam) or {}
        gate = g.get("gate")
        size = f.get("size")
        fstate = f.get("state")
        if fstate and fstate != "missing":
            status = {"ok": "allowed", "warn": "caution", "fail": "stand_down"}.get(fstate, "missing")
            if size == "Stand aside":
                status = "stand_down"
        else:
            status = {"blocked": "stand_down", "one_size_down": "caution", "pass": "allowed"}.get(gate, "missing")
        if size:
            size_txt = size
        elif status == "stand_down":
            size_txt = "Stand aside"
        else:
            size_txt = "Readiness size not known"
        why = f.get("why") if fstate and fstate != "missing" else None
        if not why:
            why = (f.get("why") or "readiness size not known") + f"; VIX gate: {gate or 'missing'}"
        eng = (g.get("engine") or f.get("engine") or {})
        out.append({"family": fam, "label": labels[fam], "status": status, "size": size_txt, "gate": gate,
                    "value": None, "why": why, "flips": f.get("flips") or g.get("flips"),
                    "engine": eng.get("text"), "snapshot": True,
                    "basis": "validated" if fam in ("a14", "cal") else "backtest band"})
    return out


def _stock_families(spy: dict, vol: dict, label: str | None) -> tuple[list[dict], dict]:
    term, front = vol.get("term"), vol.get("front")
    from trading_hub.index import board as _B   # the hub's own gate limits (TS_MAX 0.90, FRONT_MAX 0.96): one copy
    jade_ok = None if term is None or front is None else (term < _B.TS_MAX and front < _B.FRONT_MAX)
    jade = {"status": "missing" if jade_ok is None else ("allowed" if jade_ok else "stand_down"),
            "why": ("VIX gates missing" if jade_ok is None else
                    f"VIX/VIX3M {term:.3f} (needs < {_B.TS_MAX:.2f}) and VIX9D/VIX {front:.3f} (needs < {_B.FRONT_MAX:.2f})")}
    below50 = spy.get("above50") is False
    risk_off = (label or "").lower().startswith("risk-off")
    bull = "caution" if (below50 or risk_off) else "allowed"
    bull_why = ("SPY below its 50-day SMA" if below50 else "") + (" · " if below50 and risk_off else "") + \
        ("market regime Risk-off" if risk_off else "")
    bull_why = bull_why or "SPY above its 50-day SMA, regime not risk-off"
    rows = [
        {"key": "bull_zebra", "label": "Bullish ZEBRA", "status": bull, "why": bull_why, "desk": "reference", "reference": True},
        {"key": "bull_call", "label": "Bull Call Debit Spread", "status": bull, "why": bull_why, "desk": "hub"},
        {"key": "lazy", "label": "ITM Lazy PMCC / Call Diagonal", "status": bull, "why": bull_why, "desk": "reference", "reference": True},
        {"key": "csp", "label": "Cash-Secured Put / Wheel", "status": bull, "why": bull_why, "desk": "reference", "reference": True},
        {"key": "collar", "label": "Collar (shares + put, short call)", "status": "allowed" if not risk_off else "caution",
         "why": "Protective: fine in any tape; most useful when protecting gains" if not risk_off else "Risk-off: collar suits protecting held shares", "desk": "study"},
        {"key": "jade", "label": "Jade Lizard", "status": jade["status"],
         "why": jade["why"], "desk": "hub rule"},
        {"key": "calfly", "label": "Double Calendar / Flyagonal", "status": "allowed" if (term is not None and term < 0.90 and (vol.get("vix") or 99) < 17) else ("missing" if term is None else "stand_down"),
         "reference": True, "why": "Needs VIX < 17 and VIX/VIX3M < 0.90 (desk rule)" + ("" if vol.get("vix") is None else f"; now VIX {vol['vix']:.1f}, ratio {term:.3f}" if term is not None else ""), "desk": "study"},
        {"key": "bear_zebra", "label": "Bearish ZEBRA", "status": "allowed" if (below50 or risk_off) else "caution",
         "why": "Bearish: fits a weak tape" if (below50 or risk_off) else "Tape not weak: bearish structures are a watch list", "desk": "reference", "reference": True},
        {"key": "back_ratio", "label": "Call Back-Ratio Hedge", "status": "allowed" if (below50 or risk_off or (vol.get("vix") or 0) >= 18) else "caution",
         "why": "Hedge: cheapest to set up on green days; crash + V-bounce protection", "desk": "study"},
    ]
    rejected = [
        {"key": "big", "label": "Big Lizard", "why": "Rejected in the hub's Step 1 backtest"},
        {"key": "dpmcc", "label": "Tom King Dynamic PMCC", "why": "Rejected in the hub's Step 1 backtest"},
        {"key": "bwb", "label": "21 DTE Put BWB (stocks)", "why": "Rejected in the hub's Step 1 backtest"},
        {"key": "trap111", "label": "111 / 112 Trap", "why": "Rejected: no edge after real quotes"},
    ]
    return rows, {"rejected": rejected, "jade": jade}


def _compute_regime(st) -> dict:
    from trading_hub.api import market as M
    from trading_hub.index import board
    from trading_hub.index.service import store_of
    store = store_of(st)
    vol = board.vol_now(store)
    spy = _spy(store)
    reg = _safe(M.get_regime) or {}
    banner = (reg or {}).get("banner") or {}
    label = banner.get("label")
    breadth = _safe(M.get_breadth) or {}
    sectors = _safe(M.get_sectors) or {}
    volp = _safe(M.get_volatility) or {}
    idx = _index_families(st)
    stocks, extra = _stock_families(spy, vol, label)
    open_idx = [f for f in idx if f["status"] in ("allowed", "caution")]
    if vol.get("term") is None:
        index_state, index_why = "missing", "VIX / VIX3M not loaded: missing never counts as a pass"
    elif not open_idx:
        index_state = "stand_down"
        index_why = "Every index family is stopped: " + "; ".join(f"{f['label']}: {f['why']}" for f in idx[:2])
    elif all(f["status"] == "caution" for f in open_idx) or len(open_idx) < len(idx):
        index_state = "caution"
        stopped = [f["label"] for f in idx if f["status"] == "stand_down"]
        index_why = (f"VIX/VIX3M {vol['term']:.3f}: " + ("stopped: " + ", ".join(stopped) if stopped else "size down")) + \
            (f"; VIX9D/VIX {vol['front']:.3f}" if vol.get("front") is not None else "")
    else:
        index_state, index_why = "allowed", f"VIX/VIX3M {vol['term']:.3f}: all index families open"
    bull_rows = [s for s in stocks if s["key"] in ("bull_zebra", "bull_call", "lazy", "csp")]
    if spy.get("above50") is None:
        stocks_state, stocks_why = "missing", "SPY daily bars not loaded"
    elif spy["above50"] is False:
        stocks_state = "caution"
        stocks_why = f"SPY {spy['close']} is below its 50-day SMA {spy['sma50']}: bullish stock entries need a fresh reclaim; hedges / bearish fit better"
    elif (label or "").lower().startswith("risk-off"):
        stocks_state, stocks_why = "caution", "Market regime Risk-off: be picky, smaller size"
    else:
        stocks_state, stocks_why = "allowed", f"SPY above its 50-day SMA ({spy.get('vs50_pct'):+.1f}%)"
    if all(s["status"] == "stand_down" for s in bull_rows) and stocks_state != "missing":
        stocks_state = "stand_down"
    br = {}
    for k, v in ((breadth or {}).get("series") or {}).items():
        if k in ("BR.SPX.20", "BR.SPX.50", "BR.SPX.200"):
            br[k] = {"label": v.get("label"), "now": v.get("now"), "then5": v.get("then5"), "date": v.get("date"),
                     "spark": [h.get("v") for h in (v.get("hist") or [])[-60:]]}
    sec = [{"sym": r.get("sym"), "name": r.get("name"), "d1": r.get("d1"), "d5": r.get("d5"), "rs": r.get("rs"),
            "ab50": r.get("ab50")} for r in ((sectors or {}).get("rows") or [])]
    curve = (volp or {}).get("curve") or {}
    return {
        "built": clock.now_et().isoformat(timespec="seconds"),
        "vol": {k: vol.get(k) for k in ("vix", "vix3m", "vix9d", "term", "front", "src", "asof")},
        "vol_shape": (volp or {}).get("shape"), "ivts_band": (volp or {}).get("ivts_band"),
        "term_curve": {"names": curve.get("names"), "now": curve.get("now"), "week": curve.get("week")},
        "spy": spy, "market_label": label, "market_tone": banner.get("tone"), "market_lean": banner.get("lean"),
        "indexes": banner.get("indexes"),
        "breadth": br, "sectors": sec,
        "index": {"state": index_state, "why": index_why, "families": idx},
        "stocks": {"state": stocks_state, "why": stocks_why, "families": stocks, **extra},
        "gates": {"term": vol.get("term"), "front": vol.get("front"),
                  "term_ok": None if vol.get("term") is None else vol["term"] < 0.90,
                  "front_ok": None if vol.get("front") is None else vol["front"] < 0.96},
    }


def regime(st, refresh: bool = False) -> dict:
    """Shared RegimeState: computed once, reused by /index and /stocks until the TTL runs out."""
    with _LOCK:
        if refresh or _REGIME["data"] is None or time.time() - _REGIME["at"] > REGIME_TTL_S:
            _REGIME.update(at=time.time(), data=_compute_regime(st))
        data = dict(_REGIME["data"])
        data["age_s"] = round(time.time() - _REGIME["at"], 1)
        data["override"] = dict(_OVERRIDE)
    return data


def set_override(workspace: str, value: str | None) -> dict:
    if workspace not in _OVERRIDE and workspace != "all":
        raise ValueError("workspace must be index, stocks or all")
    if value not in (None, "", "allow", "stand_down"):
        raise ValueError("override must be allow, stand_down or null")
    with _LOCK:
        for w in (_OVERRIDE if workspace == "all" else [workspace]):
            _OVERRIDE[w] = value or None
        return dict(_OVERRIDE)


def effective(reg: dict, workspace: str) -> dict:
    base = reg[workspace]["state"]
    ov = (reg.get("override") or {}).get(workspace)
    if ov == "allow":
        return {"state": "allowed", "why": f"Manual override: allowed (Markets says {base.replace('_', ' ')})", "override": ov, "base": base}
    if ov == "stand_down":
        return {"state": "stand_down", "why": f"Manual override: stand down (Markets says {base.replace('_', ' ')})", "override": ov, "base": base}
    return {"state": base, "why": reg[workspace]["why"], "override": None, "base": base}


# ------------------------------------------------------------------------------------------------ positions
def positions(st, refresh: bool = False) -> dict:
    """Shared PositionsCache: the Risk inputs (live marks, or the labelled demo book) priced by the risk model."""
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


def _dte(expiry: str | None, today: date) -> int | None:
    if not expiry:
        return None
    try:
        return (date.fromisoformat(str(expiry)[:10]) - today).days
    except ValueError:
        return None


def breakevens(levels: list[float], ys: list[float]) -> list[float]:
    out = []
    scale = max((abs(y) for y in ys), default=0.0) or 1.0
    eps = scale * 1e-4
    for i in range(1, len(ys)):
        a, b = ys[i - 1], ys[i]
        if abs(a) <= eps and abs(b) <= eps:
            continue
        if abs(a) <= eps:
            out.append(levels[i - 1])
        elif (a < 0) != (b < 0):
            out.append(levels[i - 1] + (levels[i] - levels[i - 1]) * (-a) / (b - a))
    res = []
    for x in out:
        if not res or abs(x - res[-1]) > 1e-6:
            res.append(round(x, 2))
    return res


def terminal(legs: list[dict], entry_usd: float, shares: int = 0, share_cost: float = 0.0) -> dict | None:
    """Exact expiry extremes of legs that share one expiry: P&L is a straight line between strikes, so it is read at 0,
    at every strike and from the slope beyond the last one. None when the legs span expiries (that needs a model).
    22 Dec 2026 (Meta Muse review): min/max over the drawn price range missed any strike outside it, so a short 80 /
    long 70 put spread at spot 100 showed "max loss +$200"."""
    if not legs or len({str(lg["expiry"]).replace("-", "")[:8] for lg in legs}) != 1:
        return None

    def pnl(s: float) -> float:
        v = sum(lg["qty"] * (max(s - lg["strike"], 0.0) if lg["right"] == "C" else max(lg["strike"] - s, 0.0)) for lg in legs)
        return v * MULT - entry_usd + shares * (s - share_cost)
    ks = sorted({float(lg["strike"]) for lg in legs})
    slope = sum(lg["qty"] for lg in legs if lg["right"] == "C") * MULT + shares
    pts = [0.0, *ks]
    ys = [pnl(s) for s in pts]
    hi, lo = max(ys), min(ys)
    if slope and ys[-1] * slope < 0:     # the last breakeven sits beyond the top strike
        pts.append(ks[-1] - 2 * ys[-1] / slope)
        ys.append(pnl(pts[-1]))
    return {"max_profit": None if slope > 0 else round(hi, 2), "max_loss": None if slope < 0 else round(lo, 2),
            "unbounded_up": slope > 0, "unbounded_loss": slope < 0,
            "breakevens": [b for b in breakevens(pts, ys) if b > 0]}


def _same_curve(a, b) -> bool:
    """A T+ step that is the expiry curve (<= 3 DTE graphs list expiry as a step too): don't draw it twice."""
    return bool(a) and bool(b) and len(a) == len(b) and all(abs(x - y) < 0.005 for x, y in zip(a, b))


def profile_from_graph(g: dict) -> dict:
    """Normalised Risk Profile: x = underlying price, T+0 and expiration P&L, breakevens, extremes, Greeks."""
    if not g or g.get("status") != "ok":
        return {"status": "missing", "why": (g or {}).get("why") or "not priced"}
    levels = g.get("levels") or [g["spot"] * (1 + x) for x in g["xs"]]
    steps = g.get("steps") or []
    t0 = next((s["ys"] for s in steps if s.get("days") == 0), None) or g.get("today")
    exp = g.get("expiry")
    exact = None
    legs = (g.get("trade") or {}).get("legs") or []
    if exp and legs and all(lg.get("strike") is not None and lg.get("right") in ("C", "P") for lg in legs):
        raw = terminal(legs, 0.0)
        if raw is not None:   # the entry cost is whatever lines the exact payoff up with the graph's own expiry curve
            def flat(s):
                return MULT * sum(lg["qty"] * (max(s - lg["strike"], 0.0) if lg["right"] == "C" else max(lg["strike"] - s, 0.0)) for lg in legs)
            off = [flat(s) - y for s, y in zip(levels, exp)]
            if max(off) - min(off) <= 1.0 + 0.002 * (max(exp) - min(exp)):
                exact = terminal(legs, sum(off) / len(off))
    return {"status": "ok", "model": True, "spot": g.get("spot"), "x": [round(v, 2) for v in levels],
            "t0": [round(v, 2) for v in (t0 or [])], "expiry": [round(v, 2) for v in (exp or [])],
            "steps": [{"label": s.get("label"), "days": s.get("days"), "ys": [round(v, 2) for v in s["ys"]]}
                      for s in steps if s.get("days") != 0 and not _same_curve(s.get("ys"), exp)][:3],
            "breakevens": breakevens(levels, exp or []), "breakevens_t0": breakevens(levels, t0 or []),
            "max_profit": round(max(exp), 2) if exp else None, "max_loss": round(min(exp), 2) if exp else None,
            "greeks": g.get("greeks"), "worst": g.get("worst"), **(exact or {})}


def _flags(p: dict | None, dte: int | None, reg_state: str, reg_why: str) -> list[dict]:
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
    if reg_state == "stand_down":
        flags.append({"kind": "REGIME", "tone": "r", "text": "Markets: STAND DOWN. " + reg_why})
    elif reg_state == "caution":
        flags.append({"kind": "REGIME", "tone": "a", "text": "Markets: CAUTION. " + reg_why})
    if not flags:
        flags.append({"kind": "HOLD", "tone": "n", "text": (plan.get("why") or "No exit rule hit")})
    return flags


def clash_positions(st) -> tuple[dict | None, str]:
    """Positions for the leg-clash check: the live C1 cycle when it has run, else the Risk book's open legs
    (live marks, or the labelled demo book) across EVERY linked account. Returns (positions, source)."""
    live = st.extras.get("positions")
    if live and live.get("legs") is not None:
        return live, "live positions"
    from trading_hub.risk import inputs
    data = _safe(inputs.current, st)
    if not data:
        return None, "none"
    legs = []
    for t in data.get("trades") or []:
        und = str(t.get("underlying") or "").upper()
        for lg in t.get("legs") or []:
            if lg.get("right") not in ("C", "P") or not lg.get("qty") or lg.get("strike") is None:
                continue
            legs.append({"account": t.get("account") or "", "underlying": und,
                         "tradingClass": str(lg.get("root") or und).upper(), "right": lg["right"],
                         "strike": float(lg["strike"]), "qty": float(lg["qty"]),
                         "expiry": str(lg.get("expiry") or "").replace("-", "")[:8]})
    src = "Risk book (demo)" if data.get("demo") else "Risk book"
    return {"legs": legs, "source": src}, src


def stage_clash_guard(st, body: dict) -> dict | None:
    """Workspace staging: refuse (TicketError) a ticket whose legs clash with ANY linked account's open legs,
    using the live positions cycle or, before it has run, the Risk book. tickets.create then re-checks as usual."""
    from trading_hub import tickets
    from trading_hub.index import conflicts
    pos, src = clash_positions(st)
    source = str(body.get("source") or "")
    symbol = str(body.get("symbol") or "").strip().upper()
    tickets.check_symbol(source, symbol)
    classes = tickets.classes_for(source, symbol)
    legs = [tickets._leg(lg, symbol, classes) for c in body.get("combos") or [] if isinstance(c, dict)
            for lg in (c.get("legs") or []) if isinstance(lg, dict)]
    chk = conflicts.position_check(pos, st.settings, None, symbol)
    if body.get("closing") is True:   # a close is the opposite side by design; tickets.create checks you hold it
        return {"status": chk.status, "source": src, "scope": "all accounts", "flags": []}
    found = conflicts.find_conflicts(legs, chk, bool(conflicts.cfg(st.settings).get("skip_same_side", False)))
    blocking = [c for c in found if c.blocking]
    if blocking:
        raise tickets.TicketError("leg clash, not staged: " + "; ".join(c.text for c in blocking[:3])
                                  + f" (checked against {src}, all accounts)")
    return {"status": chk.status, "source": src, "scope": "all accounts", "flags": [c.text for c in found]}


def _position_rows(st, kind: str, account: str | None) -> dict:
    reg = regime(st)
    pos = positions(st)
    today = clock.us_date()
    rows = []
    for item in pos.get("trades") or []:
        g = item["graph"]
        tr = g.get("trade") or {}
        und = str(tr.get("underlying") or "").upper()
        is_index = und in INDEX_UNDERLYINGS
        if (kind == "index") != is_index:
            continue
        if account and account.upper() not in ("ALL", "") and tr.get("account") != account.upper():
            continue
        legs = tr.get("legs") or []
        first = min((str(lg.get("expiry"))[:10] for lg in legs), default=None)
        dte = _dte(first, today)
        p = pos["plans"].get(tr.get("id"))
        eff = effective(reg, "index" if is_index else "stocks")
        prof = profile_from_graph(g)
        lots = None
        rows.append({
            "id": tr.get("id"), "name": tr.get("name"), "account": tr.get("account"), "underlying": und,
            "strategy": tr.get("strategy"), "spot": tr.get("spot"), "pnl_now": tr.get("pnl_now"),
            "total_pct": tr.get("total_pct"), "margin": tr.get("margin"), "entered": tr.get("entered"),
            "dit": tr.get("dit_now"), "dte": dte, "first_exp": first, "lots": lots,
            "plan": {k: ((p or {}).get("plan") or {}).get(k) for k in ("act", "label", "why", "tp", "stop", "exits")},
            "legs": [{k: lg.get(k) for k in ("qty", "strike", "right", "expiry", "open_price", "mid", "iv_src")}
                     | {"tradingClass": lg.get("root") or und} for lg in legs],   # SPXW must close as SPXW, not SPX
            "flags": _flags(p, dte, eff["state"] if eff["state"] != "missing" else "ok", eff["why"]),
            "profile": prof,
        })
    order = {"SL": 0, "PT": 1, "EXIT": 1, "REGIME": 2, "ADJUST": 3, "DTE": 4, "HOLD": 9}
    rows.sort(key=lambda r: min(order.get(f["kind"], 5) for f in r["flags"]))
    return {"status": pos["status"], "why": pos.get("why"), "demo": pos.get("demo"), "source": pos.get("source"),
            "as_of": pos.get("as_of"), "rows": rows}


def regime_exit_alerts(st) -> list[dict]:
    out = []
    for kind in ("index", "stocks"):
        for r in _position_rows(st, kind, None)["rows"]:
            bad = [f for f in r["flags"] if f["kind"] in ("SL", "EXIT", "REGIME", "PT")]
            if bad:
                out.append({"id": r["id"], "name": r["name"], "account": r["account"], "workspace": kind,
                            "flags": bad, "pnl_now": r["pnl_now"], "total_pct": r["total_pct"]})
    return out


# ------------------------------------------------------------------------------------------------ markets payload
def markets_payload(st, refresh: bool = False) -> dict:
    t0 = time.perf_counter()
    reg = regime(st, refresh)
    alerts = regime_exit_alerts(st)
    pos = positions(st)
    return {**reg, "clocks": clocks(), "tws": tws_status(st), "exit_alerts": alerts,
            "positions_status": pos["status"], "positions_demo": pos.get("demo"),
            "index_effective": effective(reg, "index"), "stocks_effective": effective(reg, "stocks"),
            "took_ms": round((time.perf_counter() - t0) * 1000, 1),
            "note": "Research / education only, not personalised financial advice."}


# ------------------------------------------------------------------------------------------------ index
def index_manage(st, account: str | None = None) -> dict:
    reg = regime(st)
    d = _position_rows(st, "index", account)
    return {**d, "regime": effective(reg, "index"), "clocks": clocks(), "tws": tws_status(st)}


def _board_rows(st, account: str | None) -> dict:
    from trading_hub import snapshot
    d = snapshot.for_account(st, account)
    return d["board"]


def _clash_all_accounts(st, rows: list[dict]) -> dict:
    """A13 across EVERY linked account (scope None), whatever account is picked."""
    from trading_hub.index import conflicts
    summary = {}
    pos, src = clash_positions(st)
    for sym in INDEXES:
        chk = conflicts.position_check(pos, st.settings, None, sym)
        summary[sym] = {"status": chk.status, "scope": "all accounts", "source": src,
                        "held": len(chk.held)}
        sub = [r for r in rows if str(r.get("sym")).upper().startswith(sym)]
        conflicts.annotate(sub, chk, st.settings)
    return summary


def index_new(st, account: str | None = None, sym: str | None = None, scanned: bool = False,
              inspect: bool = False) -> dict:
    reg = regime(st)
    eff = effective(reg, "index")
    base = {"regime": eff, "families": reg["index"]["families"], "clocks": clocks(), "tws": tws_status(st),
            "account": account or "MGN"}
    if eff["state"] == "stand_down" and not inspect:
        return {**base, "stand_down": True, "scanned": False, "rows": [],
                "why": "STAND DOWN: " + eff["why"] + ". No option chain scan was run."}
    if not scanned:
        return {**base, "stand_down": False, "scanned": False, "rows": [],
                "why": "Press Scan SPX, Scan RUT, or Scan FLY to load candidates."}
    t0 = time.perf_counter()
    b = _board_rows(st, account)
    rows = [dict(r) for r in (b.get("rows") or [])]
    if sym:
        su = sym.upper()
        if su == "FLY":
            rows = [r for r in rows if r.get("family") in FLY_FAMILIES]
        else:
            rows = [r for r in rows if str(r.get("sym")).upper().startswith(su)]
    clash = _clash_all_accounts(st, rows)
    fam_status = {f["family"]: f["status"] for f in reg["index"]["families"]}
    acct = (account or "MGN").upper()
    out = []
    for r in rows:
        legs = r.get("legs") or []
        fam = "cal" if r.get("family") in ("call_cal", "put_cal") else r.get("family")
        s = smsf.check(r.get("sym") or "SPX", legs, st.settings) if acct == "SMSF" else None
        blocked = bool(r.get("blocked")) or bool(s and s.get("status") == "Blocked")
        out.append({
            "id": r["id"], "family": r.get("family"), "kind": r.get("kind"), "sym": r.get("sym"),
            "strikes": r.get("strikes"), "expiry": r.get("expiry"), "dte": r.get("dte"), "cost": r.get("cost"),
            "max_loss": r.get("max_loss"), "theta": r.get("theta"), "pop": r.get("pop"), "score": r.get("score"),
            "source": r.get("source"), "price_source": r.get("price_source"), "family_status": fam_status.get(fam),
            "conflicts": r.get("conflicts") or [], "clash_blocked": bool(r.get("blocked")),
            "smsf": s, "blocked": blocked,
            "legs": [{k: lg.get(k) for k in ("qty", "right", "strike", "expiry", "tradingClass", "mid")} for lg in legs],
        })
    out.sort(key=lambda x: (x["blocked"], x["family_status"] == "stand_down", -(x["score"] or 0)))
    return {**base, "stand_down": False, "scanned": True, "rows": out, "clash_check": clash,
            "chain_ts": b.get("chain_ts"), "sym": sym, "took_ms": round((time.perf_counter() - t0) * 1000, 1),
            "why": None if out else "No candidates in the last board build: fetch the SPX/RUT chains (Scan with TWS connected)."}


FLY_FAMILIES = ("fly", "put_bwb", "put_cal", "call_cal")
SCAN_MODES = ("SPX", "RUT", "FLY")


async def index_scan(st, sym: str, account: str | None, override_scan: bool = False) -> dict:
    """On-demand single-scope scan: SPX fetches only SPX, RUT fetches only RUT, FLY fetches only SPX FLY chains."""
    sym = str(sym or "SPX").upper()
    reg = regime(st)
    eff = effective(reg, "index")
    if eff["state"] == "stand_down" and not override_scan:
        return index_new(st, account, sym, scanned=False)
    t_scan = time.perf_counter()
    fetched, errors = [], []
    if tws_status(st)["connected"]:
        from trading_hub.api import index as I
        if sym == "FLY":
            for s in FLY_FAMILIES:
                try:
                    await I.refresh_fly_chain(s, account)
                    fetched.append(s)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{s}: {getattr(e, 'detail', e)}")
        else:
            try:
                await I.refresh_index_chain(symbols=(sym,))
                fetched.append(sym)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{sym} chain: {getattr(e, 'detail', e)}")
        invalidate()
    scan_s = round(time.perf_counter() - t_scan, 1)
    out = index_new(st, account, sym, scanned=True, inspect=override_scan)
    if override_scan and eff["state"] == "stand_down":
        out["inspected"] = True   # Override: inspect anyway. Viewing only; the regime stays STAND DOWN.
    out["fetched"] = fetched
    out["fetch_errors"] = errors
    out["scanned_sym"] = sym
    out["scan_s"] = scan_s
    out["chain_source"] = f"TWS ({sym} fetched in {scan_s:.1f} s)" if fetched else "last saved chain build (TWS offline: no fetch)"
    return out


def index_profile(st, rid: str, account: str | None = None) -> dict:
    from trading_hub.index import board
    b = _board_rows(st, account)
    row = next((r for r in b.get("rows") or [] if r["id"] == rid), None)
    g = board.graph(rid)
    if (not g or g.get("status") != "ok") and row:
        g = _safe(board.graph, rid) or g
    prof = profile_from_graph(g)
    return {"id": rid, "profile": prof, "row": {k: row.get(k) for k in ("kind", "sym", "strikes", "expiry", "dte", "cost", "max_loss")} if row else None}


# ------------------------------------------------------------------------------------------------ payoff for modelled legs
def _years(expiry: str, now: datetime) -> float:
    e = str(expiry)
    d = datetime.strptime(e[:8], "%Y%m%d").date() if "-" not in e else date.fromisoformat(e[:10])
    return pricing.years_to_expiry(d, now)


def payoff(legs: list[dict], spot: float, entry: float, now: datetime | None = None, shares: int = 0,
           share_cost: float | None = None, rng: float | None = None) -> dict:
    """T+0 and expiration P&L for arbitrary legs (qty signed, per share prices). entry = net debit (+) / credit (-).
    shares: long shares in the structure (collar), share_cost defaults to spot. Model prices (Black-Scholes)."""
    now = clock.now_et(now)
    if not legs and not shares:
        return {"status": "missing", "why": "no legs"}
    ivs = [lg.get("iv") for lg in legs if lg.get("iv")]
    base_iv = (sum(ivs) / len(ivs)) if ivs else 0.3
    width = rng or min(0.35, max(0.12, 2.2 * base_iv * math.sqrt(max(_years(min(str(lg["expiry"]) for lg in legs), now), 7 / 365)))) if legs else 0.25
    n = 121
    cost = share_cost if share_cost is not None else spot
    exact = terminal(legs, entry * MULT, shares, cost)
    marks = [float(lg["strike"]) for lg in legs] + ((exact or {}).get("breakevens") or [])   # always inside the graph
    x_lo = max(0.01, min([spot * (1 - width)] + [m * 0.98 for m in marks]))
    x_hi = max([spot * (1 + width)] + [min(m, spot * 3) * 1.02 for m in marks])
    xs = [x_lo + (x_hi - x_lo) * i / (n - 1) for i in range(n)]
    first = min((_years(lg["expiry"], now) for lg in legs), default=30 / 365)
    t0, ex = [], []
    for S in xs:
        v_now = 0.0
        v_exp = 0.0
        for lg in legs:
            T = _years(lg["expiry"], now)
            iv = lg.get("iv") or base_iv
            v_now += lg["qty"] * pricing.bs_price(S, lg["strike"], T, 0.04, 0.0, iv, lg["right"])
            Trem = max(T - first, 0.0)
            if Trem <= 1.5 / 365:
                v_exp += lg["qty"] * (max(S - lg["strike"], 0.0) if lg["right"] == "C" else max(lg["strike"] - S, 0.0))
            else:
                v_exp += lg["qty"] * pricing.bs_price(S, lg["strike"], Trem, 0.04, 0.0, iv, lg["right"])
        sh = shares * (S - cost)
        t0.append((v_now - entry) * MULT + sh)
        ex.append((v_exp - entry) * MULT + sh)
    g = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    for lg in legs:
        gg = pricing.bs_greeks(spot, lg["strike"], _years(lg["expiry"], now), 0.04, 0.0, lg.get("iv") or base_iv, lg["right"])
        for k in g:
            g[k] += lg["qty"] * gg[k] * MULT
    g["delta"] += shares
    return {"status": "ok", "model": True, "spot": round(spot, 2), "x": [round(v, 2) for v in xs],
            "t0": [round(v, 2) for v in t0], "expiry": [round(v, 2) for v in ex], "steps": [],
            "breakevens": breakevens(xs, ex), "breakevens_t0": breakevens(xs, t0),
            "max_profit": round(max(ex), 2), "max_loss": round(min(ex), 2),
            "unbounded_up": bool(ex[-1] > ex[-2] + 1e-6 and (ex[-1] - ex[-2]) > 0.5 * (xs[-1] - xs[-2]) * MULT * 0.5),
            "greeks": {k: round(v, 4) for k, v in g.items()},
            "calendar": len({str(lg["expiry"]) for lg in legs}) > 1, **(exact or {})}


# ------------------------------------------------------------------------------------------------ stocks: Stage 1 screen
DESK_STRATEGIES = {
    "bull_zebra": "Bullish ZEBRA", "bear_zebra": "Bearish ZEBRA", "lazy": "ITM Lazy PMCC", "diagonal": "Call Diagonal (PMCC)",
    "csp": "Cash-Secured Put / Wheel", "collar": "Collar", "jade": "Jade Lizard", "bull_call": "Bull Call Debit Spread",
    "calfly": "Double Calendar / Flyagonal", "back_ratio": "Call Back-Ratio Hedge",
}
_SCREEN_CACHE: dict = {}


def watchlists(st) -> dict[str, list[str]]:
    from trading_hub.stocks import universe
    out = {}
    for name, text in universe.builtin_watchlists().items():
        out[name] = [y for y, _tv, _s in universe.parse_watchlist(text)]
    return out


def _bars_df(store, sym: str):
    b = store.bars(sym, adj=True)
    if b is None or len(b) < 60:
        b = store.bars(sym)
    if b is None or len(b) < 60:
        alt = sym.replace(".", "-")
        b = store.bars(alt, adj=True)
        if b is None or len(b) < 60:
            b = store.bars(alt)
    if b is None or len(b) < 60:
        return None
    return b.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})


def _bars_bulk(store, symbols: list[str], tail: int = 320) -> dict:
    """Load daily bars for many symbols in a single SQLite query (avoids 100-400 per-ticker round-trips)."""
    import pandas as pd
    if not symbols:
        return {}
    if not hasattr(store, "query"):
        return {s: df for s in symbols if (df := _bars_df(store, s)) is not None}
    keys: list[str] = []
    seen_k: set[str] = set()
    cands: dict[str, list[str]] = {}
    for sym in symbols:
        alt = sym.replace(".", "-")
        opts = [sym + "|adj", sym] + ([alt + "|adj", alt] if alt != sym else [])
        cands[sym] = opts
        for k in opts:
            if k not in seen_k:
                seen_k.add(k)
                keys.append(k)
    by_key: dict[str, list[dict]] = {}
    # SQLite parameter limit safety: chunk at 400 keys
    for i in range(0, len(keys), 400):
        chunk = keys[i:i + 400]
        ph = ",".join("?" for _ in chunk)
        rows = store.query(f"SELECT symbol, date, o, h, l, c, v FROM bars_daily WHERE symbol IN ({ph}) ORDER BY symbol, date", tuple(chunk))
        for r in rows:
            by_key.setdefault(r["symbol"], []).append(r)
    out = {}
    for sym, opts in cands.items():
        picked = None
        for k in opts:
            rs = by_key.get(k)
            if rs and len(rs) >= 60:
                picked = rs[-tail:] if tail and len(rs) > tail else rs
                break
        if not picked:
            continue
        df = pd.DataFrame(picked)
        df.index = pd.to_datetime(df.pop("date"))
        df = df.drop(columns=["symbol"], errors="ignore")
        out[sym] = df.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
    return out


def _iv_hist(st) -> dict:
    try:
        with st.lock:
            rows = st.con.execute("SELECT ticker, atm_iv, date FROM iv_hist ORDER BY date").fetchall()
        return {r[0]: {"iv": r[1], "date": r[2]} for r in rows}
    except Exception:  # noqa: BLE001
        return {}


def _desk_pick(cs, iv_regime: str, fam: dict, spy_weak: bool) -> tuple[str | None, list[str], str]:
    """Desk-style router: chart state x IV regime -> #1 play and backups (study rules, labelled heuristic)."""
    stt = cs.state
    rich, cheap = iv_regime == "Rich", iv_regime == "Cheap"
    fstat = {f["key"]: f["status"] for f in fam}
    if stt == "Downtrend / Avoid":
        if spy_weak:
            return "bear_zebra", ["back_ratio"], "Downtrend while SPY is weak: bearish ZEBRA fits the tape (study rule)"
        return None, ["back_ratio"], "Downtrend: no bullish structure; hedge only"
    if stt == "Fresh Breakout":
        order = ["lazy", "csp", "bull_call"] if rich else ["bull_zebra", "bull_call", "lazy"]
    elif stt == "Jumped / Extended Today":
        order = ["bull_call", "csp", "lazy"] if not cheap else ["bull_call", "bull_zebra", "lazy"]
    elif stt == "Pullback to Support":
        order = ["csp", "jade", "bull_call"] if rich else (["bull_zebra", "bull_call", "csp"] if cheap else ["csp", "bull_call", "lazy"])
    elif stt == "Range / Chop":
        order = ["jade", "csp", "collar"] if rich else (["lazy", "diagonal", "collar"] if cheap else ["collar", "lazy", "csp"])
    else:
        return None, [], f"Chart state '{stt}': no clean Desk setup"
    order = [k for k in order if fstat.get(k, fstat.get("lazy") if k == "diagonal" else None) != "stand_down"] or order
    return order[0], order[1:3], f"{stt} with {iv_regime} IV"


def stocks_screen(st, lists: list[str] | None = None, account: str | None = None, limit: int = 40) -> dict:
    from trading_hub.core import respcache
    from trading_hub.index.service import store_of
    from trading_hub.stocks import options_data as OD
    from trading_hub.stocks import options_screen as OS
    from trading_hub.stocks.service import settings_for
    t0 = time.perf_counter()
    reg = regime(st)
    eff = effective(reg, "stocks")
    names = lists or ["Liquid 100", "Sector ETFs"]
    acct = (account or "MGN").upper()
    cache_key = (tuple(names), acct, limit, respcache.generation(), reg.get("built"),
                 tuple(sorted((reg.get("override") or {}).items())))
    with _LOCK:
        hit = _SCREEN_CACHE.get(cache_key)
    if hit is not None:
        return {**hit, "clocks": clocks(), "tws": tws_status(st), "took_ms": round((time.perf_counter() - t0) * 1000, 1), "cached": True}
    store = store_of(st)
    wl = watchlists(st)
    tick = []
    for n in names:
        for t in wl.get(n, []):
            if t not in tick and not t.startswith("^"):
                tick.append(t)
    S = settings_for(st.settings)
    ivh = _iv_hist(st)
    spy_weak = reg["spy"].get("above50") is False
    fam = reg["stocks"]["families"]
    rows, missing = [], []
    vix = reg["vol"].get("vix")
    bars_map = _bars_bulk(store, list(dict.fromkeys(["SPY"] + tick)))
    spy_df = bars_map.get("SPY")
    for t in tick:
        df = bars_map.get(t)
        if df is None:
            missing.append(t)
            continue
        cs = _safe(OS.classify, t, df, S, None, vix)
        if cs is None:
            missing.append(t)
            continue
        iv = ivh.get(t)
        ivr = _safe(OD.iv_regime, iv["iv"] if iv else None, cs.hv20, [], S, hv60=cs.hv60) or {}
        iv_reg = ivr.get("regime") or "Normal"
        iv_basis = "ATM IV from the saved IV sweep" if iv else "HV20 proxy (no saved IV)"
        if not iv:
            iv_reg = "Normal"
        pick, backups, why = _desk_pick(cs, iv_reg, fam, spy_weak)
        c = df["Close"].astype(float)
        rs = None
        if spy_df is not None and len(c) > 21:
            rs = ((c.iloc[-1] / c.iloc[-21] - 1) - (spy_df["Close"].iloc[-1] / spy_df["Close"].iloc[-21] - 1)) * 100
        v = df["Volume"].astype(float)
        rvol = float(v.iloc[-1] / v.iloc[-51:-1].mean()) if len(v) > 51 and v.iloc[-51:-1].mean() else None
        lo20, hi20 = float(df["Low"].iloc[-20:].min()), float(df["High"].iloc[-20:].max())
        pos20 = (cs.close - lo20) / (hi20 - lo20) * 100 if hi20 > lo20 else None
        score = float(cs.score or 0) + (0.5 if rs and rs > 0 else 0) + (0.3 if rvol and rvol > 1.2 else 0)
        if pick is None:
            score -= 5
        smsf_note = None
        if acct == "SMSF" and pick in ("lazy", "diagonal"):
            smsf_note = "SMSF: check the diagonal in IBKR's order preview"
        rows.append({
            "ticker": t, "state": cs.state, "close": round(cs.close, 2), "date": cs.date, "score": round(score, 2),
            "iv": iv["iv"] if iv else None, "iv_date": iv["date"] if iv else None, "hv20": round(cs.hv20, 1) if cs.hv20 else None,
            "iv_regime": iv_reg, "iv_basis": iv_basis, "rs20": round(rs, 1) if rs is not None else None,
            "rvol": round(rvol, 2) if rvol else None, "pos20": round(pos20, 0) if pos20 is not None else None,
            "lo20": round(lo20, 2), "hi20": round(hi20, 2), "pick": pick,
            "pick_label": DESK_STRATEGIES.get(pick) if pick else None,
            "backups": [{"key": b, "label": DESK_STRATEGIES.get(b, b)} for b in backups], "why": why,
            "reasons": (cs.reasons or [])[:2], "spark": [round(float(x), 2) for x in c.iloc[-30:]],
            "tier": cs.tier, "smsf_note": smsf_note, "held": False,
        })
    rows.sort(key=lambda r: -r["score"])
    eligible = [r for r in rows if r["pick"]]
    bars_as_of = max((r["date"] for r in rows if r.get("date")), default=None)
    res = {"status": "ok", "regime": eff, "families": fam, "rejected": reg["stocks"]["rejected"],
           "lists": names, "available_lists": {k: len(v) for k, v in wl.items()}, "account": acct,
           "rows": rows[:limit], "eligible": len(eligible), "screened": len(rows), "no_bars": missing[:60],
           "no_bars_n": len(missing), "bars_as_of": bars_as_of, "stand_down": eff["state"] == "stand_down",
           "clocks": clocks(), "tws": tws_status(st), "took_ms": round((time.perf_counter() - t0) * 1000, 1),
           "basis": "Stage 1 uses saved daily bars + the saved IV sweep only: no option chain is read. Strategy routing follows the Desk study rules (heuristic)."}
    with _LOCK:
        if len(_SCREEN_CACHE) >= 32:
            _SCREEN_CACHE.pop(next(iter(_SCREEN_CACHE)))
        _SCREEN_CACHE[cache_key] = res
    return res


# ------------------------------------------------------------------------------------------------ stocks: Stage 2 profile
def _third_friday(y: int, m: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(4 - d.weekday()) % 7)
    return d + timedelta(days=14)


def _friday_after(today: date, days: int) -> date:
    d = today + timedelta(days=days)
    while d.weekday() != 4:
        d += timedelta(days=1)
    return d


def _monthly_after(today: date, days: int) -> date:
    target = today + timedelta(days=days)
    tf = _third_friday(target.year, target.month)
    if tf < target:
        y, m = (target.year + (target.month == 12), target.month % 12 + 1)
        tf = _third_friday(y, m)
    return tf


def _k_for_delta(S, T, sig, target, right, step):
    from trading_hub.stocks.options_structures import _strike_for_delta
    k, d = _strike_for_delta(S, T, 0.04, sig, target, step)
    return k, d


def _step(spot: float) -> float:
    return 0.5 if spot < 25 else 1.0 if spot < 100 else 2.5 if spot < 250 else 5.0 if spot < 600 else 10.0


def desk_legs(key: str, spot: float, sig: float, today: date) -> tuple[list[dict], int, str]:
    """Desk Planner legs (HTML v17) at Black-Scholes deltas. Returns (legs, shares, note)."""
    step = _step(spot)

    def leg(qty, right, delta, dte):
        exp = _monthly_after(today, dte)
        T = max((exp - today).days, 1) / 365
        # _strike_for_delta works on CALL delta: a put with |delta| d sits where the call delta is 1 - d
        k, d = _k_for_delta(spot, T, sig, delta if right == "C" else 1 - delta, right, step)
        if right == "P":
            d = d - 1
        px = pricing.bs_price(spot, k, T, 0.04, 0.0, sig, right)
        return {"qty": qty, "right": right, "strike": float(k), "expiry": exp.strftime("%Y%m%d"),
                "dte": (exp - today).days, "iv": sig, "mid": round(px, 2), "delta": round(d, 2)}

    if key == "bull_zebra":
        return [leg(2, "C", 0.70, 35), leg(-1, "C", 0.50, 35)], 0, "2x ~70-delta ITM call / sell 1x ~50-delta call, ~35 DTE"
    if key == "bear_zebra":
        return [leg(2, "P", 0.70, 35), leg(-1, "P", 0.50, 35)], 0, "2x ~70-delta ITM put / sell 1x ~50-delta put, ~35 DTE"
    if key == "bull_call":
        return [leg(1, "C", 0.60, 40), leg(-1, "C", 0.30, 40)], 0, "Buy ~60-delta call / sell ~30-delta call, ~40 DTE"
    if key in ("lazy", "diagonal"):
        leaps_dte = 300 if key == "lazy" else 90
        a = leg(1, "C", 0.80, leaps_dte)
        short_dte = 7 if key == "lazy" else 30
        exp = today + timedelta(days=short_dte)
        while exp.weekday() != 4:
            exp += timedelta(days=1)
        T = max((exp - today).days, 1) / 365
        k, d = _k_for_delta(spot, T, sig, 0.67 if key == "lazy" else 0.30, "C", step)
        b = {"qty": -1, "right": "C", "strike": float(k), "expiry": exp.strftime("%Y%m%d"), "dte": (exp - today).days,
             "iv": sig, "mid": round(pricing.bs_price(spot, k, T, 0.04, 0.0, sig, "C"), 2), "delta": round(d, 2)}
        return [a, b], 0, ("Buy ~80-delta LEAPS call / sell weekly ~67-delta ITM call" if key == "lazy"
                           else "Buy ~80-delta ~90 DTE call / sell ~30-delta ~30 DTE call")
    if key == "csp":
        return [leg(-1, "P", 0.20, 30)], 0, "Sell ~20-delta put, ~30 DTE (cash-secured)"
    if key == "collar":
        return [leg(1, "P", 0.30, 180), leg(-1, "C", 0.25, 180)], 100, "100 shares + buy ~30-delta put + sell ~25-delta call, ~6 months"
    if key == "jade":
        p = leg(-1, "P", 0.25, 45)
        c1 = leg(-1, "C", 0.25, 45)
        c2 = dict(c1, qty=1, strike=float(c1["strike"] + max(step, round(spot * 0.05 / step) * step)))
        T = c1["dte"] / 365
        c2["mid"] = round(pricing.bs_price(spot, c2["strike"], T, 0.04, 0.0, sig, "C"), 2)
        return [p, c1, c2], 0, "Sell ~25-delta put + bear call spread wider than... credit > call width, 39-60 DTE"
    if key == "calfly":
        a = leg(-1, "C", 0.30, 14)
        a["expiry"] = _friday_after(today, 14).strftime("%Y%m%d")
        a["dte"] = (_friday_after(today, 14) - today).days
        a["mid"] = round(pricing.bs_price(spot, a["strike"], a["dte"] / 365, 0.04, 0.0, sig, "C"), 2)
        b = leg(1, "C", 0.30, 28)
        b["strike"] = a["strike"]
        T = b["dte"] / 365
        b["mid"] = round(pricing.bs_price(spot, b["strike"], T, 0.04, 0.0, sig, "C"), 2)
        p1 = leg(-1, "P", 0.30, 14)
        p1.update(expiry=a["expiry"], dte=a["dte"])   # keep the ~30-delta PUT strike (a real double calendar)
        p1["mid"] = round(pricing.bs_price(spot, p1["strike"], p1["dte"] / 365, 0.04, 0.0, sig, "P"), 2)
        p2 = leg(1, "P", 0.30, 28)
        p2["strike"] = p1["strike"]
        p2["mid"] = round(pricing.bs_price(spot, p2["strike"], p2["dte"] / 365, 0.04, 0.0, sig, "P"), 2)
        return [a, b, p1, p2], 0, "Double calendar: sell ~14 DTE / buy ~28 DTE at the ~30-delta call and put strikes"
    if key == "back_ratio":
        return [leg(-1, "C", 0.40, 28), leg(2, "C", 0.20, 28)], 0, "Sell 1x ~40-delta call / buy 2x ~20-delta calls, 28 DTE"
    raise ValueError(f"unknown strategy {key}")


def _chain_mid(chain: dict, lg: dict) -> dict | None:
    exp = str(lg["expiry"])
    iso = f"{exp[:4]}-{exp[4:6]}-{exp[6:8]}"
    exps = chain.get("expiries") or {}
    best = None
    for k in exps:
        if best is None or abs((date.fromisoformat(k[:10]) - date.fromisoformat(iso)).days) < abs((date.fromisoformat(best[:10]) - date.fromisoformat(iso)).days):
            best = k
    if best is None:
        return None
    side = "calls" if lg["right"] == "C" else "puts"
    rows = (exps[best] or {}).get(side) or []
    if not rows:
        return None
    row = min(rows, key=lambda r: abs(float(r["strike"]) - float(lg["strike"])))
    return {"expiry": best.replace("-", "")[:8], "strike": float(row["strike"]), "mid": row.get("mid"),
            "bid": row.get("bid"), "ask": row.get("ask"), "iv": row.get("iv"), "delta": row.get("delta")}


def desk_chain_settings(S: dict, OD) -> dict:
    """Chain settings for the Desk profile: the PV buckets plus the ITM diagonal's short (14-21 DTE) and LEAPS buckets
    and a ~10-21 DTE bucket for the Double Calendar's front legs, so every Desk strategy finds its own expiry."""
    S2 = OD.with_itm_buckets(S)
    b = dict(OD.cfg(S2).get("expiry_buckets") or {"near": [24, 45], "mid": [55, 95], "far": [110, 150]})
    b.setdefault("desk_short", [10, 21])
    return {**S2, "options": {**OD.cfg(S2), "expiry_buckets": b}}


def _exp8(lg: dict) -> str:
    return str(lg["expiry"]).replace("-", "")[:8]


def structure_problem(key: str, legs: list[dict]) -> str | None:
    """Why a built Desk strategy is not the trade it claims to be, else None (18 Dec 2026: MU legs all snapped to 900).
    Duplicate (expiry, strike, right) legs cancel or repeat; calendars / diagonals need front < back expiry; same-expiry
    spreads, ZEBRAs, ratios and lizards need distinct, correctly ordered strikes."""
    if not legs:
        return "no legs"
    seen = set()
    for lg in legs:
        k = (_exp8(lg), float(lg["strike"]), str(lg["right"]).upper()[:1])
        if k in seen:
            return (f"two legs share the same contract ({k[1]:g}{k[2]} {k[0]}): they would cancel or repeat, "
                    "because the chain had no separate strike / expiry for this leg")
        seen.add(k)

    def pick(right, sign, qty=None):
        return [lg for lg in legs if lg["right"] == right and (lg["qty"] > 0) == (sign > 0) and (qty is None or abs(lg["qty"]) == qty)]

    exps = {_exp8(lg) for lg in legs}
    if key in ("calfly", "lazy", "diagonal"):
        shorts, longs = [lg for lg in legs if lg["qty"] < 0], [lg for lg in legs if lg["qty"] > 0]
        if not shorts or not longs or max(_exp8(lg) for lg in shorts) >= min(_exp8(lg) for lg in longs):
            return "the front (short) and back (long) legs are not on different expiries (front must expire before back)"
        if key == "calfly":
            for r in ("C", "P"):
                sh, lo = pick(r, -1), pick(r, +1)
                if len(sh) != 1 or len(lo) != 1:
                    return "a double calendar needs one short and one long on each of the call and put side"
        return None
    if len(exps) != 1 and key != "collar":
        return "legs that should share one expiry landed on different expiries"
    if key in ("bull_call", "bull_zebra"):
        L, Sh = pick("C", +1), pick("C", -1)
        if len(L) != 1 or len(Sh) != 1 or not float(L[0]["strike"]) < float(Sh[0]["strike"]):
            return "the long call must sit below the short call"
    elif key == "bear_zebra":
        L, Sh = pick("P", +1), pick("P", -1)
        if len(L) != 1 or len(Sh) != 1 or not float(L[0]["strike"]) > float(Sh[0]["strike"]):
            return "the long puts must sit above the short put"
    elif key == "back_ratio":
        Sh, L = pick("C", -1), pick("C", +1)
        if len(L) != 1 or len(Sh) != 1 or not float(Sh[0]["strike"]) < float(L[0]["strike"]):
            return "the sold call (~40 delta) must sit below the two bought calls (~20 delta)"
    elif key == "jade":
        Sc, Lc, P = pick("C", -1), pick("C", +1), pick("P", -1)
        if len(Sc) != 1 or len(Lc) != 1 or len(P) != 1 or not float(Sc[0]["strike"]) < float(Lc[0]["strike"]):
            return "the Jade Lizard needs a short call below a long call, plus a short put"
    elif key == "collar":
        P, C = pick("P", +1), pick("C", -1)
        if len(P) != 1 or len(C) != 1 or not float(P[0]["strike"]) < float(C[0]["strike"]):
            return "the protective put must sit below the covered call"
    return None


def stock_profile(st, ticker: str, strategy: str | None = None, account: str | None = None, chain_mode: str = "auto",
                  loop=None) -> dict:
    """Stage 2: ONE ticker's chain (TWS when connected), else a modelled Black-Scholes chain, clearly badged.
    `loop` is the app's event loop (the one TWS runs on): this runs in a worker thread, which has no loop of its own."""
    from trading_hub.index.service import store_of
    from trading_hub.stocks import options_data as OD
    from trading_hub.stocks import options_screen as OS
    from trading_hub.stocks.service import settings_for
    from trading_hub.index import conflicts
    t0 = time.perf_counter()
    ticker = ticker.upper()
    reg = regime(st)
    eff = effective(reg, "stocks")
    S = settings_for(st.settings)
    df = _bars_df(store_of(st), ticker)
    if df is None:
        return {"status": "missing", "why": f"No saved daily bars for {ticker}", "ticker": ticker}
    cs = OS.classify(ticker, df, S, None, reg["vol"].get("vix"))
    spot = float(cs.close)
    ivh = _iv_hist(st).get(ticker)
    sig = ((ivh or {}).get("iv") or cs.hv20 or 30.0) / 100
    ivr = _safe(OD.iv_regime, ivh["iv"] if ivh else None, cs.hv20, [], S, hv60=cs.hv60) or {}
    pick, backups, why = _desk_pick(cs, (ivr.get("regime") if ivh else "Normal") or "Normal", reg["stocks"]["families"],
                                    reg["spy"].get("above50") is False)
    key = strategy or pick or "bull_call"
    if key not in DESK_STRATEGIES:
        return {"status": "error", "why": f"unknown strategy {key}", "ticker": ticker}
    chain, badge, tws_err = None, None, None
    tws_up = tws_status(st)["connected"]
    if chain_mode != "model" and tws_up:
        try:
            from trading_hub.stocks import data as D
            reader = D.reader_from_state(st, loop) if loop is not None else None
            if reader:
                chain_S = desk_chain_settings(S, OD)
                chain = OD.tws_chain(ticker, chain_S, reader, spot, hv=cs.hv20 or sig * 100)
                badge = {"kind": "live", "text": "TWS live chain (this ticker only)"}
        except Exception as e:  # noqa: BLE001
            chain, badge = None, None
            tws_err = f"{type(e).__name__}: {e}"
    if chain is None:
        chain = OD.synthetic_chain(ticker, spot, sig * 100, desk_chain_settings(S, OD))
        badge = {"kind": "model", "text": "MODELLED prices: Black-Scholes on " + ("saved ATM IV" if ivh else "HV20") +
                 f" {sig * 100:.1f}% (" + (f"live chain failed: {tws_err}" if tws_err else "TWS offline or no chain")
                 + "). Check live quotes in TWS before staging."}
    today = clock.us_date()
    acct = (account or "MGN").upper()
    strategies = []
    for k in [key] + [b for b in ([pick] if pick else []) + backups + list(DESK_STRATEGIES) if b != key]:
        if k in [s["key"] for s in strategies]:
            continue
        try:
            legs, shares, note = desk_legs(k, spot, sig, today)
        except Exception as e:  # noqa: BLE001
            continue
        quoted = 0
        for lg in legs:
            q = _chain_mid(chain, lg) if badge["kind"] == "live" else None
            if q and q.get("mid"):
                lg.update(expiry=q["expiry"], strike=q["strike"], mid=round(float(q["mid"]), 2),
                          iv=(q["iv"] / 100 if q.get("iv") and q["iv"] > 3 else q.get("iv")) or lg["iv"], src="TWS")
                quoted += 1
            else:
                lg["src"] = "model"
        problem = structure_problem(k, legs)
        entry = sum(lg["qty"] * (lg["mid"] or 0) for lg in legs)
        prof = payoff(legs, spot, entry, shares=shares, share_cost=spot)
        s = smsf.check(ticker, legs, st.settings) if acct == "SMSF" else None
        chk = conflicts.position_check(clash_positions(st)[0], st.settings, None, ticker)
        found = conflicts.find_conflicts([dict(lg, tradingClass=ticker) for lg in legs], chk,
                                         False)
        fam = next((f for f in reg["stocks"]["families"] if f["key"] == k or (k == "diagonal" and f["key"] == "lazy")), None)
        strategies.append({
            "key": k, "label": DESK_STRATEGIES[k], "note": note, "legs": legs, "shares": shares,
            "net": round(entry, 2), "net_usd": round(entry * MULT, 0), "profile": prof,
            "smsf": s, "conflicts": [c.as_dict() if hasattr(c, "as_dict") else str(c) for c in found],
            "clash_blocked": any(getattr(c, "blocking", False) for c in found),
            "clash_status": chk.status,
            "regime_status": (fam or {}).get("status"), "regime_why": (fam or {}).get("why"),
            "reference": bool((fam or {}).get("reference")),
            "quoted_legs": quoted,
            "unavailable": problem is not None, "unavailable_why": problem,
            "stage": {"source": "stocks", "symbol": ticker, "account": acct, "strategy": k, "quantity": 1,
                      "price_source": "LIVE" if badge["kind"] == "live" and quoted == len(legs) else "MODELLED",
                      "name": f"{DESK_STRATEGIES[k]} {ticker}",
                      "combos": [{"name": DESK_STRATEGIES[k], "limit": round(entry, 2),
                                  "legs": [{"qty": lg["qty"], "right": lg["right"], "strike": lg["strike"], "expiry": lg["expiry"]} for lg in legs]}]},
        })
    return {"status": "ok", "ticker": ticker, "spot": round(spot, 2), "bar_date": cs.date, "chart_state": cs.state,
            "reasons": (cs.reasons or [])[:3], "hv20": round(cs.hv20, 1) if cs.hv20 else None,
            "iv": ivh["iv"] if ivh else None, "pick": pick, "pick_label": DESK_STRATEGIES.get(pick) if pick else None,
            "pick_why": why, "selected": key, "badge": badge, "chain_source": chain.get("source"),
            "strategies": strategies, "regime": eff, "account": acct, "rejected": reg["stocks"]["rejected"],
            "clocks": clocks(), "tws": tws_status(st), "took_ms": round((time.perf_counter() - t0) * 1000, 1)}


def stocks_manage(st, account: str | None = None) -> dict:
    reg = regime(st)
    d = _position_rows(st, "stocks", account)
    return {**d, "regime": effective(reg, "stocks"), "clocks": clocks(), "tws": tws_status(st)}
