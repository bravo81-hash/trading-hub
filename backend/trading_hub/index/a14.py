"""F1: A14 scanner, put broken-wing butterflies on SPX and RUT. Ported from OD `desk/a14.py` (model unchanged).

Structure (1 lot): +1 upper put (U above the short), -2 short puts, +1 lower put (L below the short), L >= U.
Pricing: a focused live chain from TWS (puts on a 25-point SPX / 10-point RUT grid plus near-the-money calls), own IV
from mids off the put-call-parity forward (market.surface.fit_rows), a per-expiry smile (OTM puts below the forward, OTM
calls above), and every leg priced from that smile so one stale quote does not drive the ranking.
Scenario at the planned exit (T+H days): sticky-strike Black-76 on the smile; odds from a lognormal with the chosen
volatility (20-day realised by default). Model, not a backtest: `hist_*` fields are the replay since 2009 (review/backtest).

The chain is read on the shared read-only connection (client 50) and kept in market meta `index_chain`.
"""
from __future__ import annotations

import json
import logging
import math
from datetime import date, datetime, timedelta

import numpy as np

from trading_hub.core import clock
from trading_hub.market.surface import fit_rows
from trading_hub.review import a14_scoring as rules
from trading_hub.review.backtest import put_price

log = logging.getLogger(__name__)

GRID = {"SPX": {"step": 25, "lo": 0.92, "far": 0.84, "hi": 1.02, "up": [50, 75, 100, 125], "extra": [25, 50, 75]},
        "RUT": {"step": 10, "lo": 0.89, "far": 0.80, "hi": 1.02, "up": [30, 40, 50, 60, 75], "extra": [10, 20, 30, 50]}}
# "far": how low the puts go on expiries in the rule's entry window, for the F49 tent's lower long (index/f49.py)
STRESS_MOVE, STRESS_VOL = -0.05, 0.05  # stress at the exit date: index -5%, every strike's IV +5 vol points
DEFAULT_HOLD = 14  # days to the modelled exit when your closed A14s don't give a typical hold for that DTE
META_KEY = "index_chain"
HIST_MIN_N = 80  # use today's VIX/VIX3M band when it has at least this many past entries, else all entries
DTE_BUCKETS = [(0, 21, "≤21"), (22, 45, "22–45"), (46, 70, "46–70"), (71, 999, "71+")]


def _dte(expiry: str, today: date) -> int:
    return (datetime.strptime(expiry, "%Y%m%d").date() - today).days


# from: OD desk/a14.py:57
def expiries(params: dict, lo: int, hi: int, today: date) -> list[str]:
    """Fridays (or the Thursday of a Friday holiday) and month-end expiries in the DTE window."""
    out = []
    for e in sorted(params):
        d = datetime.strptime(e, "%Y%m%d").date()
        if not (lo <= _dte(e, today) <= hi):
            continue
        nxt = d + timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += timedelta(days=1)
        if d.weekday() == 4 or nxt.month != d.month or rules.weekly(d):
            out.append(e)
    return out


# from: OD desk/a14.py:75 (fetch_chain; async on the shared connection instead of its own client)
async def fetch_chain(chain, symbols=("SPX", "RUT"), dte_min=7, dte_max=110, now: datetime | None = None) -> dict:
    """{ts, symbols: {sym: {spot, rows}}, missing: [...]}; ``chain`` is a market.chain.TwsChain."""
    now = now or clock.now_et()
    today = clock.us_date(now)
    out = {"ts": now.isoformat(timespec="seconds"), "symbols": {}, "missing": []}
    for sym in symbols:
        g = GRID[sym]
        spot, params = await chain.option_params_for(sym)
        if not spot:
            out["missing"].append(f"{sym}: no index price")
            continue
        grid, back, cls_of = [], {}, {}
        for e in expiries(params, dte_min, dte_max, today):
            cls, strikes, ib_e = params[e]
            back[ib_e], cls_of[ib_e] = e, cls
            lo = g["far"] if rules.DTE_LO <= _dte(e, today) <= rules.DTE_HI else g["lo"]
            grid += [(ib_e, k, "P", cls) for k in strikes if k % g["step"] == 0 and lo * spot <= k <= g["hi"] * spot]
            grid += [(ib_e, k, "C", cls) for k in strikes if k % g["step"] == 0 and 0.995 * spot <= k <= g["hi"] * spot]
        rows = await chain.quotes(sym, grid)
        for r in rows:
            r["trading_class"] = cls_of.get(r["expiry"])
            r["expiry"] = back.get(r["expiry"], r["expiry"])
            r["dte"] = max(_dte(r["expiry"], today), 0)
        fit_rows(rows, spot)
        n_iv = sum(1 for r in rows if r.get("iv"))
        if not n_iv:
            out["missing"].append(f"{sym}: no quotes with an IV")
            continue
        out["symbols"][sym] = {"spot": spot, "ts": out["ts"], "rows": [{k: r.get(k) for k in ("expiry", "dte", "strike", "right", "trading_class",
                                                                            "bid", "ask", "mid", "iv", "ib_iv", "fwd", "mdt")} for r in rows]}
    return out


TS_KEY = "index_chain_ts"  # the chain's fetch time on its own, so the decision snapshot's key needn't parse the blob
SYM_TS_KEY = "index_chain_sym_ts"  # {"SPX": ts, "RUT": ts}: each index's own fetch time, for the same reason


def save_chain(store, blob: dict) -> None:
    store.set_meta(META_KEY, json.dumps(blob))
    store.set_meta(TS_KEY, str(blob.get("ts") or ""))
    store.set_meta(SYM_TS_KEY, json.dumps({s: sym_ts(blob, s) for s in blob.get("symbols") or {}}))


def load_chain(store) -> dict | None:
    raw = store.get_meta(META_KEY)
    return json.loads(raw) if raw else None


def sym_ts(blob: dict | None, sym: str) -> str | None:
    """When THIS index's quotes were read. SPX and RUT can be fetched on their own, so the chain's own time is only the
    newest of the two (chains saved before 22 Dec 2026 have just that one time)."""
    d = ((blob or {}).get("symbols") or {}).get(sym)
    return (d.get("ts") or blob.get("ts")) if d else None


def saved_ts(store) -> dict[str, str | None]:
    """{index: when its saved quotes were read}, without reading the quotes. A chain saved by an older hub is read once."""
    raw = store.get_meta(SYM_TS_KEY)
    if raw:
        return json.loads(raw)
    blob = load_chain(store)
    return {s: sym_ts(blob, s) for s in (blob or {}).get("symbols") or {}}


def oldest_ts(blob: dict | None) -> str | None:
    """The oldest index on the chain: what an "is it fresh" line for both must be judged by."""
    ts = [t for t in (sym_ts(blob, s) for s in ((blob or {}).get("symbols") or {})) if t]
    return min(ts, key=datetime.fromisoformat) if ts else (blob or {}).get("ts")


# from: OD desk/a14.py:132
def smiles(sym_blob: dict) -> dict:
    """{expiry: dict(F, T, dte, ks, ivs, cls, strikes)} from OTM quotes (puts below the forward, calls above)."""
    by: dict = {}
    for r in sym_blob["rows"]:
        by.setdefault(r["expiry"], []).append(r)
    out = {}
    for e, rows in by.items():
        F = next((r["fwd"] for r in rows if r.get("fwd")), sym_blob["spot"])
        pts: dict = {}
        for r in rows:
            iv = r.get("iv")
            if not iv:
                continue
            if (r["right"] == "P" and r["strike"] <= F * 1.004) or (r["right"] == "C" and r["strike"] >= F * 0.996):
                pts.setdefault(r["strike"], []).append(iv)
        if len(pts) < 4:
            continue
        ks = np.array(sorted(pts))
        ivs = np.array([float(np.mean(pts[k])) for k in ks])
        d = rows[0]["dte"]
        out[e] = {"F": F, "dte": d, "T": max(d, 0.5) / 365.0, "ks": ks, "ivs": ivs, "cls": rows[0].get("trading_class"),
                  "strikes": sorted({r["strike"] for r in rows if r["right"] == "P"})}
    return out


MIN_RISK = 0.05   # points: a put BWB whose worst case comes out smaller than this was priced off a bad smile or quote


def iv_at(sm: dict, k):
    return np.interp(k, sm["ks"], sm["ivs"])  # flat beyond the quoted wings


# An index close-to-close move this large is a bad print, not a market move: SPX's worst day (19 Oct 1987) was a
# log return of -0.229. Such returns are left out of realised vol so one bad close can't inflate it.
MAX_INDEX_LOG_RETURN = 0.25


# from: OD desk/a14.py:161
def realised_vol(closes, n: int = 20) -> float | None:
    """Annualised close-to-close vol (a fraction) over the last n returns. A return beyond
    MAX_INDEX_LOG_RETURN is treated as a bad close and skipped (Grok's 6 Dec audit)."""
    s = [float(x) for x in closes if x is not None and not math.isnan(float(x)) and float(x) > 0]
    if len(s) < n + 1:
        return None
    lr = np.diff(np.log(np.array(s[-(n + 1):])))
    good = lr[np.abs(lr) <= MAX_INDEX_LOG_RETURN]
    if len(good) < len(lr):
        log.warning("realised vol: skipped %d index return(s) beyond ±%.0f%% as bad closes", len(lr) - len(good), 100 * MAX_INDEX_LOG_RETURN)
    if len(good) < max(2, n - 2):
        return None
    return float(np.std(good, ddof=1) * math.sqrt(252))


def bucket(d):
    return next((lab for lo, hi, lab in DTE_BUCKETS if d is not None and lo <= d <= hi), None)


# from: OD desk/a14.py:185
def hold_days(d: int, exit_days=None, typical: dict | None = None) -> int:
    """Days to the modelled exit: a fixed number, or (None / 'auto') your typical hold for this entry DTE."""
    if exit_days in (None, "auto"):
        exit_days = round((typical or {}).get(bucket(d)) or DEFAULT_HOLD)
    return int(min(int(exit_days), max(d - 1, 1)))


# from: OD desk/a14.py:399
def trend(closes, on: str | None = None) -> dict | None:
    """Underlying vs its 20-session average and its 5-session change. ``closes``: pd.Series indexed by ISO date."""
    s = closes.dropna()
    if on:
        s = s[s.index <= on]
    if len(s) < 21:
        return None
    last = float(s.iloc[-1])
    return {"date": s.index[-1], "close": last, "vs_sma20": 100 * (last / float(s.iloc[-20:].mean()) - 1),
            "ret5": 100 * (last / float(s.iloc[-6]) - 1)}


# from: OD desk/a14.py:193
def scan(blob: dict | None, *, rv: dict | None = None, typical: dict | None = None, symbols=("SPX", "RUT"),
         dte_min=rules.DTE_LO, dte_max=rules.DTE_HI, exit_days=None, vol_basis="rv20", vol_custom=None,
         min_credit=-1.0, up_lo=-1.5, up_hi=1.0, settings: dict | None = None) -> dict:
    """Every put BWB on the fetched chain in the DTE window, ranked later by the caller. ``rv``: {sym: 20-day realised}.
    Each candidate also carries FLY's skew test (`body_rich`) and $-greek filters (F4), from `index.bwb_filters`."""
    filters = {**BWB_FILTERS, **((settings or {}).get("index", {}) or {}).get("bwb_filters", {})}
    if not blob:
        return {"error": "No chain yet: press Fetch chain (TWS must be connected)."}
    rv = rv or {}
    cands, heat = [], {}
    meta = {"ts": blob["ts"], "symbols": {}, "missing": list(blob.get("missing") or [])}
    for sym in symbols:
        sb = blob["symbols"].get(sym)
        if not sb:
            continue
        g, S0 = GRID[sym], sb["spot"]
        sms = smiles(sb)
        meta["symbols"][sym] = {"spot": S0, "rv20": rv.get(sym), "expiries": len(sms)}
        for e, sm in sorted(sms.items()):
            if not (dte_min <= sm["dte"] <= dte_max):
                continue
            in_rule = rules.DTE_LO <= sm["dte"] <= rules.DTE_HI and rules.weekly(datetime.strptime(e, "%Y%m%d").date())
            ks = np.array(sm["strikes"])
            kset = set(ks.tolist())
            ups = ks[(ks >= S0 * (1 + up_lo / 100)) & (ks <= S0 * (1 + up_hi / 100))]
            combos = [(u, u - U, u - U - (U + x)) for u in ups for U in g["up"] for x in g["extra"]
                      if (u - U) in kset and (u - U - (U + x)) in kset]
            if not combos:
                continue
            C = np.array(combos, dtype=float)  # columns: upper, short, lower
            T, F0 = sm["T"], sm["F"]
            ivs = iv_at(sm, C)
            px = put_price(F0, C, T, ivs)
            credit = 2 * px[:, 1] - px[:, 0] - px[:, 2]
            U = C[:, 0] - C[:, 1]
            L = C[:, 1] - C[:, 2]
            max_profit = U + credit
            # 22 Dec 2026: the worst case of a put BWB can't be a gain. A smile that says so is an interpolation error
            # (or a bad quote), and a $5 floor on its risk used to size it at thousands of lots: drop it instead.
            worst = np.maximum(L - U - credit, -credit)
            risk = np.maximum(worst, MIN_RISK)

            def val(F, t, bump=0.0, C=C, ivs=ivs):
                return (put_price(F, C, t, ivs + bump) * np.array([1, -2, 1])).sum(axis=1)
            v0 = val(F0, T)
            dF = F0 * 0.001
            delta = (val(F0 + dF, T) - val(F0 - dF, T)) / (2 * dF) * 100
            gamma = (val(F0 + dF, T) - 2 * v0 + val(F0 - dF, T)) / dF ** 2 * 100
            theta = (val(F0, max(T - 1 / 365, 1e-6)) - v0) * 100
            vega = (val(F0, T, 0.01) - v0) * 100
            h = hold_days(sm["dte"], exit_days, typical)
            Th = max(T - h / 365, 1e-6)
            stress = ((put_price(F0 * (1 + STRESS_MOVE), C, Th, ivs + STRESS_VOL) * np.array([1, -2, 1])).sum(axis=1) - v0) * 100
            atm = float(iv_at(sm, F0))
            sd_h = atm * math.sqrt(h / 365)
            x = np.linspace(-4 * sd_h, 3 * sd_h, 71)
            Fh = F0 * np.exp(x)
            vh = (put_price(Fh[None, :, None], C[:, None, :], Th, ivs[:, None, :]) * np.array([1, -2, 1])).sum(axis=2)
            pnl_h = (vh - v0[:, None]) * 100  # $ per lot
            sig = {"rv20": rv.get(sym) or atm * 0.8, "iv": atm}.get(vol_basis, (vol_custom or 15) / 100)
            sig_h = sig * math.sqrt(h / 365)
            w = np.exp(-0.5 * ((x + 0.5 * sig_h ** 2) / sig_h) ** 2)
            w /= w.sum()
            exp_pnl = pnl_h @ w
            pop = (pnl_h > 0) @ w
            pos = pnl_h >= 0
            tent_lo = np.where(pos.any(axis=1), x[np.argmax(pos, axis=1)], np.nan)
            tent_hi = np.where(pos.any(axis=1) & ~pos[:, -1], x[len(x) - 1 - np.argmax(pos[:, ::-1], axis=1)], np.nan)
            i1 = int(np.argmin(np.abs(x + sd_h)))
            for j in range(len(C)):
                if worst[j] < MIN_RISK or (min_credit is not None and credit[j] < min_credit):
                    continue
                short_pct = 100 * (C[j, 1] / S0 - 1)
                c = {"sym": sym, "expiry": e, "cls": sm["cls"], "dte": sm["dte"], "upper": float(C[j, 0]),
                     "short": float(C[j, 1]), "lower": float(C[j, 2]),
                     "U": float(U[j]), "L": float(L[j]), "credit": round(float(credit[j]), 2),
                     "max_profit": round(float(max_profit[j]) * 100), "risk": round(float(risk[j]) * 100),
                     "ror": float(max_profit[j] / risk[j]), "delta": round(float(delta[j]), 2), "gamma": float(gamma[j]),
                     "theta": round(float(theta[j]), 2), "vega": round(float(vega[j]), 2),
                     "theta_risk": float(100 * theta[j] / (risk[j] * 100)), "exp_h": round(float(exp_pnl[j])),
                     "exp_risk": float(100 * exp_pnl[j] / (risk[j] * 100)), "pop_h": float(pop[j]),
                     "tent_lo": None if np.isnan(tent_lo[j]) else float(100 * (math.exp(tent_lo[j]) * F0 / S0 - 1)),
                     "tent_hi": None if np.isnan(tent_hi[j]) else float(100 * (math.exp(tent_hi[j]) * F0 / S0 - 1)),
                     "down1sd_h": round(float(pnl_h[j, i1])), "h": h,
                     "stress_h": round(float(stress[j])), "stress_risk": float(100 * stress[j] / (risk[j] * 100)),
                     "exp_day": float(100 * exp_pnl[j] / (risk[j] * 100)) / h,
                     "upper_pct": 100 * (C[j, 0] / S0 - 1), "short_pct": short_pct, "atm_iv": atm,
                     "short_sd": (C[j, 1] / F0 - 1) / (atm * math.sqrt(T)),
                     "usual": bool(S0 * 0.99 <= C[j, 0] <= S0 * 1.01 and -3.5 <= short_pct <= -0.5),
                     "rule": in_rule, "legs": legs(sm["cls"] or sym, e, C[j]),
                     "body_rich": body_rich(C[j], ivs[j])}
                c["filters"] = fly_filters(c, filters)
                cands.append(c)
                b = round(short_pct * 2) / 2
                cur = heat.setdefault((sym, e), {}).get(b)
                if cur is None or c["exp_risk"] > cur["exp_risk"]:
                    heat[(sym, e)][b] = {"exp_risk": c["exp_risk"], "label": f"{int(c['upper'])}/{int(c['short'])}/{int(c['lower'])}"}
    if not cands:
        return {"error": "No candidates in that window (is the chain empty for those expiries?).", **meta}
    meta["count"] = len(cands)
    heat_out = [{"sym": k[0], "expiry": k[1], "cells": {str(b): v for b, v in sorted(cells.items())}} for k, cells in sorted(heat.items())]
    return {**meta, "candidates": cands, "heat": heat_out,
            "params": {"exit_days": exit_days or "auto", "vol_basis": vol_basis, "hold": typical or {},
                       "stress": {"move": STRESS_MOVE, "vol": STRESS_VOL}}}


# F4: FLY's put BWB filters (strategies.py DEFAULTS[put_bwb]), in $ per lot as FLY reads them
BWB_FILTERS = {"delta_abs_max_usd": 15.0, "theta_min_usd": 5.0, "vega_min_usd": -500.0, "vega_max_usd": 50.0,
               "debit_pct_max": 25.0, "max_loss_usd_max": 9000.0, "body_rich_min_volpts": -0.3}


# from: FLY strategies.py:575 (body_rich_volpts; strikes and smile IVs instead of Leg objects)
def body_rich(K, ivs) -> float | None:
    """Shorts' IV minus the straight line between the wings' IVs at the short strike, vol points. Positive: the shorts
    are rich against the wings (a cheaper butterfly). A skew that tilts evenly leaves it unchanged."""
    up, sh, lo = (float(x) for x in K)
    iu, ish, il = (float(x) * 100 for x in ivs)
    if up <= lo:
        return None
    w = (sh - lo) / (up - lo)
    return round(ish - (il + w * (iu - il)), 3)


# from: FLY strategies.py:491 (_check_filters, put BWB side)
def fly_filters(c: dict, f: dict) -> dict:
    """{name: {ok, value, rule}}: FLY's filters on one candidate. Heuristic (FLY: no backtest)."""
    debit_pct = -c["credit"] / c["U"] * 100 if c["U"] else None
    br = c.get("body_rich")
    return {
        "delta": {"ok": abs(c["delta"]) <= f["delta_abs_max_usd"], "value": c["delta"], "rule": f"|Δ| ≤ ${f['delta_abs_max_usd']:.0f}/pt"},
        "theta": {"ok": c["theta"] >= f["theta_min_usd"], "value": c["theta"], "rule": f"θ ≥ ${f['theta_min_usd']:.0f}/day"},
        "vega": {"ok": f["vega_min_usd"] <= c["vega"] <= f["vega_max_usd"], "value": c["vega"],
                 "rule": f"ν in ${f['vega_min_usd']:.0f}..${f['vega_max_usd']:.0f}"},
        "debit %": {"ok": None if debit_pct is None else debit_pct <= f["debit_pct_max"], "value": debit_pct,
                    "rule": f"debit ≤ {f['debit_pct_max']:.0f}% of the upper width"},
        "max loss": {"ok": c["risk"] <= f["max_loss_usd_max"], "value": c["risk"], "rule": f"max loss ≤ ${f['max_loss_usd_max']:,.0f}"},
        "skew": {"ok": None if br is None else br >= f["body_rich_min_volpts"], "value": br,
                 "rule": f"shorts' IV ≥ {f['body_rich_min_volpts']:+.1f} vol pts against the line between the wings"},
    }


def legs(cls: str, expiry: str, K) -> list[dict]:
    """The three put legs in the shape the conflict check, SMSF rules and Stage read."""
    return [{"qty": q, "right": "P", "strike": float(k), "expiry": expiry, "tradingClass": cls}
            for q, k in zip((1, -2, 1), K)]


# from: OD desk/a14.py:296 (_hist_scores; backtest data passed in)
def hist_scores(cands: list[dict], D: dict | None, ivts: float | None = None) -> dict:
    """Each candidate replayed since 2009 (review/backtest.shape_score) in today's VIX/VIX3M band. Adds hist_* fields.
    ``ivts``: today's reading from the snapshot (board.vol_now), so the band is the one every gate uses; without it,
    the last close in the backtest data."""
    from trading_hub.review import backtest
    if D is None:
        return {"error": "Backtest data not loaded (index history from Market is needed)."}
    band = backtest.ivts_band(float(ivts if ivts else D["vix"][-1] / D["vix3m"][-1]))
    sds: dict = {}
    for c in cands:
        k = (c["sym"], int(c["dte"]))
        if k not in sds:
            sds[k] = backtest.sd_now(D, *k)
        sd = sds[k]
        S0 = c["upper"] / (1 + c["upper_pct"] / 100)
        x = [round(math.log(K / S0) / sd, 2) for K in (c["upper"], c["short"], c["lower"])]
        sc = backtest.shape_score(D, c["sym"], int(c["dte"]), x)
        b = sc.get(band["band"])
        use = b if b and b["n"] >= HIST_MIN_N else sc["all"]
        c["hist_all"], c["hist_band"] = sc["all"], b
        c["hist_basis"] = "band" if use is b else "all"
        if use:
            c.update(hist_day=use["per_day"], hist_avg=use["avg"], hist_win=use["win"], hist_ptgt=use["p_target"],
                     hist_pstop=use["p_stop"], hist_days=use["days"], hist_p5=use["p5"], hist_big=use["big_loss"])
    return {"band": band["band"], "label": band["label"], "min_n": HIST_MIN_N,
            "rule": "target +5% (21 DTE or less) or +7%, stop −20%, out at 7 DTE, slow trades closed at the next green close"}


# from: OD desk/a14.py:327
def curve(blob: dict | None, sym, expiry, upper, short, lower, exit_days=None, typical=None) -> dict:
    """Risk-graph curves for one candidate: today, at the exit, stressed, at expiry ($ per lot vs spot)."""
    sb = (blob or {}).get("symbols", {}).get(sym)
    sm = smiles(sb).get(expiry) if sb else None
    if not sm:
        return {"error": "Expiry not in the fetched chain."}
    S0, F0, T = sb["spot"], sm["F"], sm["T"]
    C = np.array([upper, short, lower], dtype=float)
    ivs = iv_at(sm, C)
    wts = np.array([1, -2, 1])
    v0 = float((put_price(F0, C, T, ivs) * wts).sum())
    atm = float(iv_at(sm, F0))
    span = max(4 * atm * math.sqrt(T), 0.06)
    S = np.linspace(S0 * (1 - span), S0 * (1 + span * 0.6), 161)
    fwd_ratio = F0 / S0
    h = hold_days(sm["dte"], exit_days, typical)

    def at(t_left, bump=0.0):
        F = S * fwd_ratio ** (t_left / T if T else 0)
        return ((put_price(F[:, None], C[None, :], max(t_left, 1e-6), ivs[None, :] + bump) * wts).sum(axis=1) - v0) * 100

    em = S0 * atm * math.sqrt(T)
    return {"spot": S0, "S": S.round(2).tolist(), "now": at(T).round(1).tolist(), "exit": at(T - h / 365).round(1).tolist(),
            "stress": at(T - h / 365, STRESS_VOL).round(1).tolist(), "stress_vol": STRESS_VOL, "stress_move": STRESS_MOVE,
            "expiry": at(1e-6).round(1).tolist(), "h": h, "em": em, "em_h": S0 * atm * math.sqrt(h / 365), "atm_iv": atm,
            "strikes": [upper, short, lower]}


# from: OD desk/a14rules.py:107 (expiry_for)
def expiry_for(sms: dict) -> str | None:
    """The weekly expiry nearest ENTRY_DTE inside the entry window; the sooner one on a tie."""
    fri = {e: s for e, s in sms.items()
           if rules.DTE_LO <= s["dte"] <= rules.DTE_HI and rules.weekly(datetime.strptime(e, "%Y%m%d").date())}
    return min(fri, key=lambda e: (abs(fri[e]["dte"] - rules.ENTRY_DTE), fri[e]["dte"]), default=None)


# from: OD desk/a14rules.py:113 (strikes)
def rule_strikes(S, sd, geom, shift, avail):
    """The desk's shape (backtest.GEOM, in model sd units) on the listed strikes, lower wing at least as wide as the upper."""
    up0, Uw, Lw = geom
    ks = sorted(avail)

    def near(x):
        return min(ks, key=lambda k: abs(k - x))
    upper = S * (1 + (up0 + shift) * sd)
    short = upper * (1 - Uw * sd)
    u, s, low = near(upper), near(short), near(short - S * Lw * sd)
    while s - low < u - s and ks.index(low) > 0:
        low = ks[ks.index(low) - 1]
    return float(u), float(s), float(low)


STEP_SIZE = {"Full size": 1.0, "Three-quarter size": 0.75, "Half size": 0.5, "Quarter size": 0.25, "Stand aside": 0.0}


def lots(risk, nav, size, stop_pct=20.0):
    """Lots of a given worst case (US$ a lot) that fit the rule on this NAV at this readiness size."""
    return int(nav * rules.STOP_NAV / stop_pct * STEP_SIZE.get(size, 0.0) / risk) if risk > 0 and nav else 0


# from: OD desk/a14rules.py:132 (next_id)
def next_id(sym, blob, D, nav, tr: dict | None, stop_pct=20.0) -> dict | None:
    """What the rule opens today on this ticker, priced off the fetched chain. None without a chain or a Friday in the window."""
    from trading_hub.review import backtest
    sb = (blob or {}).get("symbols", {}).get(sym)
    if not sb or D is None:
        return None
    sms = smiles(sb)
    e = expiry_for(sms)
    if not e:
        return None
    sm, tr = sms[e], tr or {}
    shift = rules.tilt(tr.get("vs_sma20"))
    K = rule_strikes(sb["spot"], backtest.sd_now(D, sym, sm["dte"]), backtest.GEOM[sym], shift, sm["strikes"])
    if K is None or not (K[2] < K[1] < K[0]):   # sparse / truncated strikes can snap two legs together: no trade
        return None
    C, F, T = np.array(K), sm["F"], sm["T"]
    ivs = iv_at(sm, C)
    wts = np.array([1, -2, 1])

    def val(t, bump=0.0):
        return float((put_price(F, C, t, ivs + bump) * wts).sum())
    v0 = val(T)
    credit = -v0
    U, L = K[0] - K[1], K[1] - K[2]
    if max(L - U - credit, -credit) < MIN_RISK:
        return None   # priced as free money: bad smile or quote, never a trade to size
    risk = max(L - U - credit, -credit) * 100
    return {"sym": sym, "expiry": e, "dte": sm["dte"], "upper": K[0], "short": K[1], "lower": K[2], "U": U, "L": L,
            "credit": round(credit, 2), "risk": round(risk), "theta": round((val(max(T - 1 / 365, 1e-6)) - v0) * 100, 2),
            "vega": round((val(T, 0.01) - v0) * 100, 2), "tilt": shift, "vs20": tr.get("vs_sma20"),
            "lots": {k: lots(risk, nav, k, stop_pct) for k in STEP_SIZE} if nav else {},
            "legs": legs(sm["cls"] or sym, e, K)}
