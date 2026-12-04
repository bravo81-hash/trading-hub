"""One Index board (4 Dec redesign): every SPX/RUT candidate from every structure in one ranked list, on one score.

Sources (unchanged, called as they are): A14 put BWB (F1+F4, OD model on the fetched chain, with the 2009+ replay),
F49 tent (F2), and FLY's four scanners (F5/F6: fly + call diagonal, put BWB, put and call calendars; live chain when
fetched, else FLY's model chain). Each row is re-measured the same way so the structures compare:

- every row's legs are priced with the hub's risk model (risk/model.py) at the chain's mids and IVs;
- expected P&L and P(profit) at the planned exit come from a lognormal spread of the index at the legs' average IV
  (model, not validated), exit = day 14 or a week before the first expiry, whichever is sooner;
- history = the 2009+ replay of the same 1/-2/1 put shape in today's VIX/VIX3M band (validated, review/backtest),
  only for single-expiry put butterflies; other shapes show it as missing and the score is out of the rest;
- fit = the structure's own gates (A14/F4 filters, FLY's filters) and the A13 position conflicts.

The score weights are a heuristic (settings: index.board.weights). Nothing here places orders.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from trading_hub.core import clock
from trading_hub.risk import graph as G
from trading_hub.risk import model as M

from . import a14, f49
from . import service as S

SYMS = ("SPX", "RUT")
FAMILY = {"a14": "A14 put BWB", "f49": "F49 put fly", "fly": "Fly + call diagonal", "put_bwb": "Put BWB",
          "put_cal": "Put calendar", "call_cal": "Call calendar"}
GROUPS = {"a14": "a14", "f49": "f49", "fly": "fly", "put_bwb": "put_bwb", "put_cal": "cal", "call_cal": "cal"}
WEIGHTS = {"edge": 35, "pop": 20, "theta": 15, "history": 20, "fit": 10}
FULL = {"edge": 0.30, "theta": 0.50, "history": 0.30}  # % of max loss per day that scores full marks
EXIT_DAYS = 14
PER_SOURCE = 12  # best rows kept from each scanner and ticker
_Z = [-4 + 8 * i / 80 for i in range(81)]
_W = [math.exp(-z * z / 2) for z in _Z]
_LAST: dict[str, dict] = {}  # row id -> priced trade, for the risk graph


def weights(settings: dict | None) -> dict:
    w = ((((settings or {}).get("index") or {}).get("board") or {}).get("weights")) or {}
    return {k: float(w.get(k, v)) for k, v in WEIGHTS.items()}


# ------------------------------------------------------------------ legs -> one priced trade
def _chain_leg(sb: dict | None, lg: dict) -> dict:
    """A14/F49 legs carry no price: the fetched chain's mid and IV for that contract (None when not quoted)."""
    row = next((r for r in (sb or {}).get("rows", []) if r["expiry"] == lg["expiry"] and r["strike"] == lg["strike"]
                and r["right"] == lg["right"]), None) if sb else None
    return {**lg, "mid": (row or {}).get("mid"), "iv": (row or {}).get("iv")}


def trade_of(rid: str, sym: str, spot: float | None, legs: list[dict]) -> dict:
    """A not-yet-opened trade at the mids: P&L 0 today, priced by the risk model like an open one."""
    out = []
    for lg in legs:
        iv = lg.get("iv")
        iv = iv / 100 if iv is not None and iv > 3 else iv  # FLY quotes IV in percent
        out.append({"qty": float(lg["qty"]), "strike": float(lg["strike"]), "right": lg["right"], "expiry": lg["expiry"],
                    "root": lg.get("tradingClass") or sym, "open_price": lg.get("mid"),
                    "mark": {"mid": lg.get("mid"), "iv": iv, "quote": "live"}})
    return {"id": rid, "name": rid, "underlying": sym, "account": "candidate", "spot": spot, "legs": out}


def measure(trade: dict, now: datetime, max_loss: float | None = None, rv: float | None = None) -> dict:
    """Uniform numbers for one candidate: exit day, expected P&L and P(profit) there, max loss, theta, all model.

    The index is spread at its 20-day realised vol (else 0.8 x the legs' IV, OD's fallback) and the legs repriced at
    their own IV: the edge is IV against realised movement. At IV for both the expected P&L would be about zero."""
    t = M.prep(trade, now)
    if not t["priced"]:
        return {"priced": False, "why": t["unpriced_why"]}
    left = (t["first_exp"] - now).total_seconds() / 86400
    h = max(1.0, min(EXIT_DAYS, left - 7)) if left > 8 else max(0.5, left / 2)
    at = now + timedelta(days=h)
    vols = [lg["vol"] for lg in t["legs"]]
    move_vol = rv if rv else 0.8 * sum(vols) / len(vols)
    sig = move_vol * math.sqrt(h / 365)
    s0 = t["spot"]
    pnl = [M.value(t, s0 * math.exp(sig * z - sig * sig / 2), at) - t["model0"] for z in _Z]
    tw = sum(_W)
    exp_pnl = sum(p * w for p, w in zip(pnl, _W)) / tw
    pop = sum(w for p, w in zip(pnl, _W) if p > 0) / tw
    # the larger of the scanner's figure and the model's worst at the first expiry over ±40%: a scanner's "max loss" can
    # be one leg group's floor (FLY's put floor) while the whole trade can lose more
    grid = [s0 * (0.6 + 0.8 * i / 160) for i in range(161)]
    model_ml = -min(M.value(t, s, t["first_exp"]) - t["model0"] for s in grid)
    max_loss = max(model_ml, max_loss) if max_loss is not None and math.isfinite(max_loss) else model_ml
    g = M.greeks(t, now)
    return {"priced": True, "exit_days": round(h, 1), "move_vol": move_vol, "move_basis": "RV20" if rv else "0.8 × IV (no RV20)", "exp_pnl": exp_pnl, "pop": pop, "max_loss": max(max_loss, 1.0),
            "theta": g["theta"], "delta_1pct": g["dollar_delta_1pct"], "vega": g["vega"],
            "cost": sum(lg["qty"] * M.MULT * lg["open_price"] for lg in t["legs"]),
            "first_exp": t["first_exp"].date().isoformat(), "dte": max(0, round(left))}


# ------------------------------------------------------------------ score
def _clip(x):
    return max(0.0, min(1.0, x))


def score(m: dict, hist_day: float | None, gates: list[dict], blocked: bool, w: dict) -> dict:
    """0-100 on the same scale for every structure. A part that can't be measured is left out (never 0)."""
    ml = m["max_loss"]
    edge = 100 * m["exp_pnl"] / ml / m["exit_days"]
    theta = 100 * m["theta"] / ml
    ok_g = [g for g in gates if g.get("ok") is not None]
    fit = (sum(1 for g in ok_g if g["ok"]) / len(ok_g) if ok_g else 1.0) * (0.4 if blocked else 1.0)
    parts = {
        "edge": {"label": "Expected P&L per day held", "raw": edge, "unit": "% of max loss / day", "basis": "model",
                 "v": _clip(edge / FULL["edge"])},
        "pop": {"label": "P(profit) at exit", "raw": 100 * m["pop"], "unit": "%", "basis": "model",
                "v": _clip((m["pop"] - 0.40) / 0.45)},
        "theta": {"label": "Theta ÷ max loss", "raw": theta, "unit": "% / day", "basis": "model", "v": _clip(theta / FULL["theta"])},
        "history": {"label": "History in today's VIX band", "raw": hist_day, "unit": "% of risk / day since 2009",
                    "basis": "validated", "v": None if hist_day is None else _clip(hist_day / FULL["history"])},
        "fit": {"label": "Gates and position fit", "raw": 100 * fit, "unit": "% of gates pass", "basis": "rules", "v": fit},
    }
    have = {k: p for k, p in parts.items() if p["v"] is not None}
    tot_w = sum(w[k] for k in have) or 1.0
    for k, p in parts.items():
        p["weight"] = w[k]
        p["points"] = None if p["v"] is None else round(100 * w[k] / tot_w * p["v"], 1)
        p["out_of"] = None if p["v"] is None else round(100 * w[k] / tot_w, 1)
    return {"score": round(sum(p["points"] for p in have.values())), "parts": parts}


# ------------------------------------------------------------------ rows from each scanner
def _bwb_hist(sym: str, spot: float, dte: int, upper: float, short: float, lower: float, D) -> float | None:
    if D is None:
        return None
    c = {"sym": sym, "dte": dte, "upper": upper, "short": short, "lower": lower, "upper_pct": 100 * (upper / spot - 1)}
    try:
        a14.hist_scores([c], D)
    except Exception:  # noqa: BLE001 - history is optional; shown as missing
        return None
    return c.get("hist_day")


def _gates_of(filters: dict | None) -> list[dict]:
    return [{"name": k, "ok": v.get("ok"), "value": v.get("value"), "rule": v.get("rule")} for k, v in (filters or {}).items()]


def _strikes(legs: list[dict]) -> str:
    puts = [lg for lg in legs if lg["right"] == "P"]
    calls = [lg for lg in legs if lg["right"] == "C"]
    s = " / ".join(f"{lg['strike']:g}" for lg in puts)
    if calls:
        s += (" + " if s else "") + "/".join(f"{lg['strike']:g}C" for lg in calls)
    return s


def _exp_label(legs: list[dict]) -> str:
    es = sorted({lg["expiry"] for lg in legs})
    fmt = lambda e: (lambda d: f"{d.day} {d:%b %y}")(datetime.strptime(e, "%Y%m%d"))  # noqa: E731  (day without zero-padding, portable)
    return " / ".join(fmt(e) for e in es)


def rows_a14(st, blob, now) -> list[dict]:
    store = S.store_of(st)
    J = S.journal(st)
    from . import pick
    stats = pick.a14_stats(J["rows"], S.trends(store))
    D = S.backtest_data(st)
    out = []
    for sym in SYMS:
        sb = (blob or {}).get("symbols", {}).get(sym)
        res = a14.scan(blob, rv=S.rv20(store), typical=pick.typical_hold(stats), symbols=(sym,), settings=st.settings)
        if "error" in res or not sb:
            continue
        cands = res["candidates"]
        a14.hist_scores(cands, D)
        cands.sort(key=lambda c: -(c.get("exp_day") or -1e9))
        for c in cands[:PER_SOURCE]:
            out.append({"family": "a14", "sym": sym, "spot": sb["spot"], "legs": [_chain_leg(sb, lg) for lg in c["legs"]],
                        "rule": bool(c.get("rule")), "hist_day": c.get("hist_day"), "gates": _gates_of(c.get("filters")),
                        "max_loss": c.get("risk"), "source": "model", "src": c,
                        "notes": [f"Shorts {c.get('short_pct', 0):.1f}% below spot, wings {c['U']:g}/{c['L']:g}."]})
    return out


def rows_f49(st, blob, now) -> list[dict]:
    store = S.store_of(st)
    D = S.backtest_data(st)
    res = f49.scan(blob, S.readiness_sizes(store), S.nav_min(st))
    out = []
    for sym, v in res.items():
        sb = (blob or {}).get("symbols", {}).get(sym)
        for c in (v.get("cands") or [])[:PER_SOURCE]:
            gates = [{"name": "target reachable", "ok": bool(c.get("reach")), "value": c.get("target_usd"), "rule": "+7% target inside the tent"},
                     {"name": "quoted", "ok": bool(c.get("quoted")), "value": None, "rule": "every leg quoted on the chain"}]
            out.append({"family": "f49", "sym": sym, "spot": sb["spot"] if sb else None,
                        "legs": [_chain_leg(sb, lg) for lg in c["legs"]], "rule": bool(c.get("rule")),
                        "hist_day": _bwb_hist(sym, sb["spot"], int(c["dte"]), c["upper"], c["short"], c["lower"], D) if sb else None,
                        "gates": gates, "max_loss": c.get("risk"), "source": "model", "src": c,
                        "notes": [f"Shorts {abs(c.get('below_pct', 0)):.1f}% below spot ({c.get('x')} straddles)."]})
    return out


def rows_fly(st, account, now) -> tuple[list[dict], dict]:
    from trading_hub.index.fly import engine as FE
    store = S.store_of(st)
    D = S.backtest_data(st)
    out, verdicts = [], {}
    try:
        ev = S._cached("fly_events", lambda: FE.market_events(store)[0])
    except Exception:  # noqa: BLE001
        ev = []
    for strat in ("fly", "put_bwb", "put_cal", "call_cal"):
        try:
            r = FE.scan(strat, store, st.settings, account, st.extras.get("positions"), events=ev)
        except (LookupError, ValueError) as e:
            verdicts[strat] = {"status": "missing", "why": str(e)}
            continue
        verdicts[strat] = {"status": r.get("status"), "headline": r.get("headline"), "why": r.get("why"),
                           "source": r.get("source"), "banners": r.get("banners"), "pick_id": r.get("pick_id")}
        for it in (r.get("items") or [])[:PER_SOURCE]:
            legs = it.get("legs") or []
            row = it.get("row") or {}
            hist = None
            puts = sorted((lg for lg in legs if lg["right"] == "P"), key=lambda lg: -lg["strike"])
            if strat == "put_bwb" and len(puts) == 3 and len({lg["expiry"] for lg in puts}) == 1:
                hist = _bwb_hist("SPX", r["spot"], int(puts[0].get("dte") or 0), puts[0]["strike"], puts[1]["strike"], puts[2]["strike"], D)
            fl = row.get("Filters_OK")
            gates = []
            if isinstance(fl, str) and "/" in fl:
                a, b = (int(x) for x in fl.split("/"))
                gates = [{"name": f"filter {i + 1}", "ok": i < a, "value": None, "rule": "FLY filter"} for i in range(b)]
            ml = row.get("Max_Loss_$")
            out.append({"family": strat, "sym": "SPX", "spot": r.get("spot"), "legs": legs, "rule": it.get("id") == r.get("pick_id"),
                        "hist_day": hist, "gates": gates, "max_loss": abs(ml) if isinstance(ml, (int, float)) else None,
                        "source": r.get("source") or "model", "src": {"id": it.get("id"), "fly_score": it.get("score"),
                                                                       "regime_fit": row.get("Regime_Fit")},
                        "blocked": bool(it.get("blocked")), "notes": [x for x in (it.get("reasons") or [])][:4]})
    return out, verdicts


# ------------------------------------------------------------------ the board
def build(st, account: str | None = None, now: datetime | None = None) -> dict:
    now = clock.now_et(now)
    store = S.store_of(st)
    blob = a14.load_chain(store)
    acct = S.account_mode(st, account)
    w = weights(st.settings)
    raw = rows_a14(st, blob, now) + rows_f49(st, blob, now)
    fly_rows, verdicts = rows_fly(st, acct, now)
    raw += fly_rows
    rv = S.rv20(store)
    rows, unpriced = [], []
    for i, r in enumerate(raw):
        rid = f"{r['family']}-{r['sym']}-{i}"
        trade = trade_of(rid, r["sym"], r["spot"], r["legs"])
        m = measure(trade, now, r.get("max_loss"), rv.get(r["sym"]))
        if not m["priced"]:
            unpriced.append({"id": rid, "family": r["family"], "why": m["why"]})
            continue
        if r["family"] in ("a14", "f49"):
            S.decorate(st, [r["src"]], r["sym"], acct)
            r["blocked"] = bool(r["src"].get("blocked"))
        sc = score(m, r.get("hist_day"), r["gates"], bool(r.get("blocked")), w)
        _LAST[rid] = trade
        rows.append({"id": rid, "family": r["family"], "group": GROUPS[r["family"]], "kind": FAMILY[r["family"]],
                     "sym": r["sym"], "strikes": _strikes(r["legs"]), "expiry": _exp_label(r["legs"]),
                     "first_exp": m["first_exp"], "dte": m["dte"], "cost": m["cost"], "max_loss": m["max_loss"],
                     "theta": m["theta"], "pop": m["pop"], "exp_pnl": m["exp_pnl"], "exit_days": m["exit_days"], "move_basis": m["move_basis"],
                     "delta_1pct": m["delta_1pct"], "vega": m["vega"], "gates": r["gates"], "rule": r["rule"],
                     "blocked": bool(r.get("blocked")), "conflicts": (r["src"] or {}).get("conflicts") or [],
                     "smsf": (r["src"] or {}).get("smsf"), "source": r["source"], "notes": r.get("notes") or [],
                     "legs": [{k: lg.get(k) for k in ("qty", "right", "strike", "expiry", "tradingClass", "mid")} for lg in r["legs"]],
                     **sc})
    rows.sort(key=lambda x: -x["score"])
    for k, x in enumerate(rows):
        x["rank"] = k + 1
    return {"status": "ok" if rows else "missing",
            "why": None if rows else "No candidates yet: fetch the chain (TWS) and load the Market history.",
            "rows": rows, "unpriced": unpriced, "heat": heat(rows), "picks": picks(rows), "verdicts": verdicts,
            "weights": w, "account": acct, "chain_ts": (blob or {}).get("ts"), "context": context(st, blob, now),
            "basis": "Score: heuristic weights. Edge, P(profit), theta: model prices at the chain's mids and IVs. "
                     "History: 2009+ replay (validated), put butterflies only."}


def heat(rows: list[dict]) -> dict:
    """Best score per structure-and-ticker (rows) and first expiry (columns)."""
    cols = sorted({r["first_exp"] for r in rows})
    keys = sorted({(r["family"], r["sym"]) for r in rows}, key=lambda k: (list(FAMILY).index(k[0]), k[1]))
    grid = []
    for fam, sym in keys:
        cells = []
        for e in cols:
            best = max((r for r in rows if r["family"] == fam and r["sym"] == sym and r["first_exp"] == e),
                       key=lambda r: r["score"], default=None)
            cells.append({"score": best["score"], "id": best["id"]} if best else None)
        grid.append({"name": f"{FAMILY[fam]} · {sym}", "family": fam, "sym": sym, "cells": cells})
    return {"cols": cols, "rows": grid}


def picks(rows: list[dict]) -> list[dict]:
    """The top row of each group, for the cards above the list."""
    out = []
    for g, label in (("a14", "A14 put BWB"), ("f49", "F49 put fly"), ("fly", "Fly + call diagonal"), ("cal", "Calendars")):
        best = next((r for r in rows if r["group"] == g), None)
        if not best:
            out.append({"group": g, "label": label, "id": None, "verdict": "No candidate"})
            continue
        bad = [x["name"] for x in best["gates"] if x.get("ok") is False]
        out.append({"group": g, "label": label, "id": best["id"], "what": f"{best['sym']} {best['strikes']}",
                    "score": best["score"], "tone": "r" if best["blocked"] else "a" if bad else "g",
                    "verdict": "Blocked by an open position" if best["blocked"] else
                    (f"Gate fails: {bad[0]}" if bad else f"Score {best['score']} · gates pass")})
    return out


def context(st, blob, now) -> dict:
    store = S.store_of(st)
    out: dict = {"symbols": {}}
    for sym in SYMS:
        sb = (blob or {}).get("symbols", {}).get(sym)
        if not sb:
            out["symbols"][sym] = None
            continue
        atm = [r for r in sb["rows"] if r.get("iv") and abs(r["strike"] / sb["spot"] - 1) < 0.01]
        iv = sum(r["iv"] for r in atm) / len(atm) if atm else None
        out["symbols"][sym] = {"spot": sb["spot"], "iv": iv,
                               "week_sd": sb["spot"] * iv * math.sqrt(7 / 365) if iv else None}
    try:
        vix, v3 = store.dseries("VIX").dropna(), store.dseries("VIX3M").dropna()
        out["vix"] = float(vix.iloc[-1]) if len(vix) else None
        out["vix3m"] = float(v3.iloc[-1]) if len(v3) else None
    except Exception:  # noqa: BLE001
        out["vix"] = out["vix3m"] = None
    out["iv_pct"] = {sym: iv_percentile(store, src) for sym, src in (("SPX", "VIX"), ("RUT", "RVX"))}
    out["sizes"] = S.readiness_sizes(store)
    try:
        from trading_hub.index.fly import engine as FE
        ev = S._cached("fly_events", lambda: FE.market_events(store)[0])
        today = clock.us_date(now)
        out["events"] = [e for e in ev if 0 <= (datetime.fromisoformat(e["date"]).date() - today).days <= 21][:4]
    except Exception:  # noqa: BLE001
        out["events"] = None
    out["entry_day"] = a14.rules.entry_day(clock.us_date(now))
    return out


def iv_percentile(store, symbol: str, days: int = 252) -> dict | None:
    """IV percentile: share of the last year's closes of the vol index below today's (VIX for SPX, RVX for RUT).
    Percentile, not IV rank: one spike can pin the min-max rank low for a year. None when under 120 days are loaded."""
    try:
        s = store.dseries(symbol)
    except Exception:  # noqa: BLE001
        return None
    s = s.iloc[-days:]
    if len(s) < 120:
        return None
    now = float(s.iloc[-1])
    hist = s.iloc[:-1]
    return {"pct": round(100 * float((hist < now).mean())), "iv": now, "days": len(hist), "source": symbol,
            "rank": round(100 * (now - float(hist.min())) / (float(hist.max()) - float(hist.min())))
            if float(hist.max()) > float(hist.min()) else None}


def graph(rid: str, now: datetime | None = None) -> dict:
    """The 5-step risk graph of one board row (last board build)."""
    t = _LAST.get(rid)
    if t is None:
        return {"status": "missing", "why": "That candidate is no longer on the board: reload the list."}
    return G.trade_graph(t, clock.now_et(now), rng=0.08)
