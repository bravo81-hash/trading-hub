"""F7 calendar scanner and H4 strategy gates (TimeEdge, Triple Calendar, TimeZone). Ported from OD `desk/analytics.py`.

Every front/back pair on the latest recorded surface (C4 recorder, 15:40 ET) ranked by contango, its z-score against
the CBOE maturity-matched history (SPX) or your own recorded days (from 20 days on), forward vol and its premium over
the front IV and over 20-day realised. Gates fold in the Calendar-Scanner card rules plus the two filters from the
backtest (VIX/VIX3M below 0.90, index above its 20-day average) and no high-impact release within 3 days.

Validated: the 0.90 VIX/VIX3M line and the 20-day trend filter (2009-2026 backtest, model). Heuristic: the card rules.
A check whose input is missing is shown as unknown (`ok: None`), never as a pass.
"""
from __future__ import annotations

import math
import threading

import numpy as np
import pandas as pd

from trading_hub.core.volmath import forward_vol, interp_total_variance, zscore
from trading_hub.market import econ, vix_readiness
from trading_hub.market.surface import LOOKBACK, _hist, latest_snapshot, realized
from trading_hub.review.backtest import ivts_band, put_price
from trading_hub.sources.cboe import CBOE_TENORS

CAL_STOPS = (0.15, 0.20)  # TimeEdge card: stop at 15-20% of the debit
_FRAME: dict = {}
_CACHE: dict = {}
_BUILD = threading.Lock()  # one rebuild at a time; concurrent requests wait and reuse it


def _db_key(store):
    """Cache key for a store: its connection, not the Store object (the API makes a new Store per request,
    so keying on id(store) rebuilt the CBOE history on every request: seen live, 15 s per Index pick)."""
    return getattr(store, "con", store)  # the object itself: held in the key, so its id can't be reused


def _iso(yyyymmdd: str) -> str:
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"


# from: OD desk/analytics.py:69
def _cboe_interp_frame(store):
    """Arrays for maturity-matched interpolation: rows with the full 9d..1y CBOE curve."""
    key = (_db_key(store), store.get_meta("cboe_refreshed"))
    with _BUILD:
        if _FRAME.get("key") != key:
            df = store.cboe_curve_frame()
            df = df[[n for n, _ in CBOE_TENORS if n in df]].dropna()
            _FRAME.update(key=key, dates=df.index.tolist(),
                          tenors=np.array([t for _, t in CBOE_TENORS], dtype=float) / 365.0,
                          vals=df.to_numpy(dtype=float) / 100.0 if df.shape[1] == len(CBOE_TENORS) else np.empty((0, len(CBOE_TENORS))))
        return _FRAME["dates"], _FRAME["tenors"], _FRAME["vals"]


# from: OD desk/analytics.py:80
def _interp_rows(tenors, vals, t):
    """Total-variance interpolation at maturity t (years), vectorised over every row."""
    if t <= tenors[0]:
        return vals[:, 0].copy()
    if t >= tenors[-1]:
        return vals[:, -1].copy()
    j = int(np.searchsorted(tenors, t))
    t1, t2 = tenors[j - 1], tenors[j]
    w1, w2 = vals[:, j - 1] ** 2 * t1, vals[:, j] ** 2 * t2
    w = w1 + (w2 - w1) * (t - t1) / (t2 - t1)
    return np.sqrt(np.maximum(w, 1e-12) / t)


# from: OD desk/analytics.py:96
def cboe_pair_contango(store, front_dte, back_dte) -> pd.Series:
    """Maturity-matched SPX contango history (vol pts) for a front/back DTE pair from CBOE indices."""
    key = (_db_key(store), int(front_dte), int(back_dte), store.get_meta("cboe_refreshed"))
    if key in _CACHE:
        return _CACHE[key]
    dates, tenors, vals = _cboe_interp_frame(store)
    if not len(vals):
        return pd.Series(dtype=float)
    f = _interp_rows(tenors, vals, max(front_dte, 1) / 365.0)
    b = _interp_rows(tenors, vals, back_dte / 365.0)
    s = pd.Series((b - f) * 100.0, index=dates).dropna()
    if len(_CACHE) > 500:  # pairs of one snapshot are a few dozen; old snapshots' entries go
        _CACHE.clear()
    _CACHE[key] = s
    return s


# from: OD desk/analytics.py:109
def _recorded_pair_contango(store, symbol, front_dte, back_dte) -> pd.Series:
    rows = store.query("SELECT date, tenor, atm_iv FROM tenor_daily WHERE symbol=? AND atm_iv IS NOT NULL ORDER BY date", (symbol,))
    by: dict = {}
    for r in rows:
        by.setdefault(r["date"], []).append((r["tenor"] / 365.0, r["atm_iv"]))
    out = {}
    for d, pts in by.items():
        a = interp_total_variance(pts, front_dte / 365.0)
        b = interp_total_variance(pts, back_dte / 365.0)
        if a and b:
            out[d] = (b - a) * 100
    return pd.Series(out, dtype=float)


# from: OD desk/analytics.py:133
def _put_calendar_debit(store, snap_id, e1, e2, fwd_hint):
    q = store.query("SELECT expiry, strike, mid FROM quotes WHERE snap_id=? AND right='P' AND mid IS NOT NULL AND expiry IN (?,?)",
                    (snap_id, e1, e2))
    a = {r["strike"]: r["mid"] for r in q if r["expiry"] == e1}
    b = {r["strike"]: r["mid"] for r in q if r["expiry"] == e2}
    common = [k for k in a if k in b]
    if not common:
        return None, None
    k = min(common, key=lambda x: abs(x - fwd_hint))
    return k, round(b[k] - a[k], 2)


# from: OD desk/analytics.py:153
def strike_ivs(store, snap_id, front, back, spot, strike=None) -> list[dict]:
    """Front and back IV across strikes near the money, with forward vol, each smile interpolated onto one grid."""
    def smile(expiry):
        q = store.query("""SELECT strike, AVG(iv) iv, MAX(dte) dte FROM quotes WHERE snap_id=? AND expiry=? AND iv IS NOT NULL
                           GROUP BY strike ORDER BY strike""", (snap_id, expiry))
        return [r["strike"] for r in q], [r["iv"] for r in q], q[0]["dte"] if q else None
    fk, fv, fd = smile(front)
    bk, bv, bd = smile(back)
    if len(fk) < 2 or len(bk) < 2:
        return []
    step = max(round(spot * 0.01 / 5) * 5, 5)
    mid = strike or round(spot / 5) * 5
    keep = [k for k in (mid + i * step for i in range(-6, 5)) if max(fk[0], bk[0]) <= k <= min(fk[-1], bk[-1])]
    out = []
    for k, f, b in zip(keep, np.interp(keep, fk, fv), np.interp(keep, bk, bv)):
        fwd = forward_vol(float(f), fd / 365, float(b), bd / 365)
        out.append({"strike": k, "front": round(float(f) * 100, 2), "back": round(float(b) * 100, 2),
                    "spread": round(float(b - f) * 100, 2), "fwd": None if fwd is None else round(fwd * 100, 2)})
    return out


# from: OD desk/analytics.py:175
def calendar_scan(store, symbol="SPX", front_min=3, front_max=45, gap_min=5, gap_max=60, entry_days: dict | None = None,
                  now=None) -> dict:
    snap, es = latest_snapshot(store, symbol)
    if not snap:
        return {"error": f"No {symbol} surface recorded yet: Market records it at 15:40 ET when TWS is connected."}
    rv20 = realized(store, symbol, 20)
    rec_days = store.query("SELECT COUNT(DISTINCT date) n FROM tenor_daily WHERE symbol=?", (symbol,))[0]["n"]
    rel = econ.releases(store, now)
    pairs = []
    for i, f in enumerate(es):
        if not (front_min <= f["dte"] <= front_max):
            continue
        for b in es[i + 1:]:
            gap = b["dte"] - f["dte"]
            if gap < gap_min or gap > gap_max:
                continue
            fv, bv = f["atm_iv"], b["atm_iv"]
            fwd = forward_vol(fv, f["t"], bv, b["t"])
            cont = (bv - fv) * 100
            z = zsrc = None
            if symbol == "SPX":
                hist = cboe_pair_contango(store, f["dte"], b["dte"])
                if len(hist) > 60:
                    z = zscore(hist.iloc[-LOOKBACK - 1:-1].tolist(), float(hist.iloc[-1]))
                    zsrc = "CBOE matched"
            if rec_days >= 20:
                rh = _recorded_pair_contango(store, symbol, f["dte"], b["dte"])
                if len(rh) >= 20:
                    z = zscore(rh.iloc[:-1].tolist(), float(rh.iloc[-1]))
                    zsrc = "recorded"
            k, debit = _put_calendar_debit(store, snap["id"], f["expiry"], b["expiry"], snap["spot"])
            pairs.append({"front": f["expiry"], "back": b["expiry"], "fdte": int(f["dte"]), "bdte": int(b["dte"]),
                          "front_iv": round(fv * 100, 2), "back_iv": round(bv * 100, 2), "contango": round(cont, 2),
                          "z": None if z is None else round(z, 2), "zsrc": zsrc, "z_prov": zsrc == "CBOE matched",
                          "fwd_vol": None if fwd is None else round(fwd * 100, 2),
                          "fwd_premium": None if fwd is None else round(fwd * 100 - fv * 100, 2),
                          "fwd_vs_rv": None if fwd is None or not rv20 else round(fwd * 100 - rv20, 2),
                          "strike": k, "debit": debit, **econ.releases_past(rel, _iso(f["expiry"]), now)})
    return {"symbol": symbol, "date": snap["date"], "ts": snap["ts"], "spot": snap["spot"], "rv20": rv20,
            "recorded_days": rec_days, "pairs": pairs, "gates": strategy_gates(store, symbol, pairs, entry_days, now),
            "releases": {"ok": rel["ok"], "ts": rel["ts"], "to": rel["to"]}}


def _nearest_pair(pairs, fd, bd):
    if not pairs:
        return None
    return min(pairs, key=lambda p: abs(p["fdte"] - fd) * 2 + abs(p["bdte"] - bd))


def _alts(pairs, fd, bd, pick, n=3):
    """The next pairs nearest the card's DTEs after its pick: a few alternatives instead of every pair on the surface."""
    rest = [p for p in pairs if p is not pick]
    rest.sort(key=lambda p: abs(p["fdte"] - fd) * 2 + abs(p["bdte"] - bd))
    return rest[:n]


def _entry_note(entry_days: dict | None) -> str:
    """Your closed calendar-family trades by US entry weekday (C7 journal), best and worst day."""
    d = entry_days or {}
    if not d:
        return ""
    best = max(d.items(), key=lambda kv: kv[1]["pnl"])
    worst = min(d.items(), key=lambda kv: kv[1]["pnl"])

    def f(kv):
        return (f"{kv[0]} {kv[1]['n']} trades {'−' if kv[1]['pnl'] < 0 else ''}${abs(kv[1]['pnl']):,.0f}, "
                f"{round(100 * kv[1]['win_rate'])}% win")
    return f" · your record by entry day: best {f(best)}; worst {f(worst)}"


def _check(label, ok, value) -> dict:
    return {"label": label, "ok": ok, "value": value}


def _all(checks) -> bool | None:
    """True only when every check passed; None when none failed but one is unknown."""
    vals = [c["ok"] for c in checks]
    return False if any(v is False for v in vals) else (None if any(v is None for v in vals) else True)


# from: OD desk/analytics.py:264 (a missing input is unknown here, OD counted it as a fail or a pass)
def strategy_gates(store, symbol, pairs, entry_days: dict | None = None, now=None) -> list[dict]:
    """Rule checks from Calendar-Scanner's STRATEGIES.md plus VIX/VIX3M below 0.90, the index above its 20-day
    average and no high-impact release within 3 days. Informational only."""
    from trading_hub.index import board
    V = board.vol_now(store, now=now)  # 11 Dec: the one reading (live with the chain, else the newest closes pair)
    vix, vix3m = V["vix"], V["vix3m"]
    known = vix is not None and vix3m is not None
    backwardation = (vix > vix3m) if known else None
    ivts = vix / vix3m if known and vix3m else None
    band = ivts_band(ivts)
    ev, feed = econ.big_events(store, now)
    tr = (vix_readiness.trend(store, symbol) or {}).get("vs_sma20")
    quiet = False if ev else (True if feed.get("state") == "ok" else None)
    no_back = _check("VIX below VIX3M (no backwardation)", None if backwardation is None else not backwardation,
                     f"VIX {vix:.2f} / VIX3M {vix3m:.2f} ({V['said'] if V['src'] == 'live' else 'close ' + str(V['asof'])})" if known else "–")
    common = [_check("VIX/VIX3M below 0.90 (since 2009, calendars entered at 0.90+ lost on average; model)",
                     None if ivts is None else ivts < 0.90, f"{ivts:.3f} · {band['label']}" if ivts else "–"),
              _check(f"{symbol} above its 20-day average (below it, calendars lost on average since 2009; model)",
                     None if tr is None else tr > 0, f"{tr:+.1f}%" if tr is not None else "–"),
              _check("No CPI / FOMC / payrolls / PCE / GDP within 3 days", quiet,
                     ", ".join(sorted({e["title"] for e in ev})) if ev else ("none" if quiet else "release calendar unavailable"))]
    day = _entry_note(entry_days)
    gates = []
    if symbol == "SPX":
        p = _nearest_pair(pairs, 15, 22)
        alts = _alts(pairs, 15, 22, p)
        if p:
            checks = [_check("Back IV − front IV ≤ 1.0 pt", p["contango"] <= 1.0, f"{p['contango']:+.2f} pts"), no_back] + common
            gates.append({"name": "TimeEdge", "pair": p, "alts": alts, "dte": [15, 22], "checks": checks, "pass": _all(checks),
                          "rule": "ATM put calendar, ~15 / 22 DTE, late-session entry (card: Thursday ~3:30 pm ET)" + day
                          + " · stop 15–20% of debit"})
        p = _nearest_pair(pairs, 21, 28)
        alts = _alts(pairs, 21, 28, p)
        if p:
            checks = [no_back] + common
            gates.append({"name": "Triple Calendar", "pair": p, "alts": alts, "dte": [21, 28], "checks": checks, "pass": _all(checks),
                          "rule": "3 put calendars ATM and ±expected move, 21 / 28 DTE" + day})
    if symbol == "RUT":
        p = _nearest_pair(pairs, 15, 43)
        alts = _alts(pairs, 15, 43, p)
        if p:
            checks = [no_back, _check("Front not above back (calendar in contango)", p["contango"] >= 0, f"{p['contango']:+.2f} pts")] + common
            gates.append({"name": "TimeZone", "pair": p, "alts": alts, "dte": [15, 43], "checks": checks, "pass": _all(checks),
                          "rule": "RUT 14Δ 20-wide PCS + 40Δ put calendar, ~15 / 43 DTE" + day + " · stop ~5%"})
    return gates


# from: OD desk/analytics.py:312
def pair_detail(store, symbol, front, back) -> dict:
    snap, es = latest_snapshot(store, symbol)
    f = next((e for e in es if e["expiry"] == front), None)
    b = next((e for e in es if e["expiry"] == back), None)
    if not f or not b:
        return {"error": "That expiry pair is not in the latest snapshot."}
    out = {"symbol": symbol, "front": front, "back": back, "fdte": int(f["dte"]), "bdte": int(b["dte"]),
           "spot": snap["spot"], "rv20": realized(store, symbol, 20)}
    k = _put_calendar_debit(store, snap["id"], front, back, snap["spot"])[0]
    out.update(strike=k, strikes=strike_ivs(store, snap["id"], front, back, snap["spot"], k))
    if symbol == "SPX":
        out["matched"] = _hist(cboe_pair_contango(store, f["dte"], b["dte"]), 504)
        out["matched_src"] = "CBOE VIX9D/VIX/VIX3M/VIX6M/VIX1Y, interpolated to these maturities"
    out["matched_recorded"] = _hist(_recorded_pair_contango(store, symbol, f["dte"], b["dte"]), 504)
    rows = store.query("""SELECT a.date, a.atm_iv fa, b.atm_iv ba FROM expiry_summary a JOIN expiry_summary b
                          ON a.snap_id=b.snap_id AND b.expiry=? WHERE a.symbol=? AND a.expiry=? ORDER BY a.date""", (back, symbol, front))
    out["actual"] = [{"d": r["date"], "v": round((r["ba"] - r["fa"]) * 100, 3)} for r in rows if r["fa"] and r["ba"]]
    return out


# from: OD desk/analytics.py:338
def calendar_curve(store, symbol, front, back, strike=None) -> dict:
    """P&L of the ATM put calendar vs spot ($ per lot): tomorrow, half way to the front expiry, at the front expiry, and
    tomorrow with IV 2 pts lower; plus the overnight moves that hit the card's stops. Black-76 on the recorded IVs."""
    snap, es = latest_snapshot(store, symbol)
    f = next((e for e in es if e["expiry"] == front), None)
    b = next((e for e in es if e["expiry"] == back), None)
    if not f or not b:
        return {"error": "That expiry pair is not in the latest snapshot."}
    S0 = snap["spot"]
    k, debit = _put_calendar_debit(store, snap["id"], front, back, strike or S0)
    rows = store.query("SELECT expiry, strike, iv, fwd FROM quotes WHERE snap_id=? AND iv IS NOT NULL AND expiry IN (?,?) ORDER BY strike",
                       (snap["id"], front, back))
    leg = {}
    for e, row in ((front, f), (back, b)):
        r = [x for x in rows if x["expiry"] == e]
        fw = next((x["fwd"] for x in r if x["fwd"]), None) or S0
        leg[e] = {"F": fw, "T": row["t"], "ks": [x["strike"] for x in r], "ivs": [x["iv"] for x in r], "atm": row["atm_iv"]}
    if k is None:  # the recorder keeps a delta ladder, so the two expiries often share no strike: model the ATM calendar
        k = float(round((strike or leg[front]["F"]) / 5) * 5)
    for L in leg.values():
        L["iv"] = float(np.interp(k, L["ks"], L["ivs"])) if len(L["ks"]) >= 2 else L["atm"]
    modelled = debit is None
    if modelled:
        debit = round(float(put_price(leg[back]["F"], k, leg[back]["T"], leg[back]["iv"])
                            - put_price(leg[front]["F"], k, leg[front]["T"], leg[front]["iv"])), 2)
    if not debit or debit <= 0:
        return {"error": "This pair prices at no debit (front IV well above back): no calendar to draw."}
    lf, lb = leg[front], leg[back]
    m = float(np.clip(4 * lf["iv"] * math.sqrt(max(lf["T"], 1 / 365)), 0.04, 0.12))
    S = np.linspace(S0 * (1 - m), S0 * (1 + m), 161)

    def val(days, dv=0.0, spots=S):
        t = days / 365
        Ff, Fb = spots * lf["F"] / S0, spots * lb["F"] / S0
        return (put_price(Fb, k, max(lb["T"] - t, 1e-6), lb["iv"] + dv) - put_price(Ff, k, max(lf["T"] - t, 1e-6), lf["iv"] + dv)) * 100

    v0 = float(val(0, spots=np.array([S0]))[0])
    half = max(round(f["dte"] / 2), 1)
    curves = {"tomorrow": val(1) - v0, "mid": val(half) - v0, "front_exp": val(f["dte"]) - v0, "tomorrow_ivdown": val(1, -0.02) - v0}
    stops = []
    fine = np.linspace(S0 * (1 - m), S0 * (1 + m), 801)
    tm = val(1, spots=fine) - v0
    for pct in CAL_STOPS:
        lvl = -pct * debit * 100
        hit = tm <= lvl
        dn = fine[(fine < S0) & hit]
        up = fine[(fine > S0) & hit]
        stops.append({"pct": pct, "level": round(lvl), "down": None if not len(dn) else round(float(100 * (dn.max() / S0 - 1)), 2),
                      "up": None if not len(up) else round(float(100 * (up.min() / S0 - 1)), 2)})
    return {"symbol": symbol, "date": snap["date"], "spot": S0, "strike": k, "debit": debit, "fdte": int(f["dte"]), "bdte": int(b["dte"]),
            "half": half, "S": S.round(2).tolist(), **{n: np.round(c, 1).tolist() for n, c in curves.items()},
            "em_front": S0 * lf["iv"] * math.sqrt(lf["T"]), "em_day": S0 * lf["iv"] * math.sqrt(1 / 365),
            "stops": stops, "iv_front": lf["iv"], "iv_back": lb["iv"], "modelled": modelled}
