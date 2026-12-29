"""Strategy map, index side. The axes are the two volatility gates the backtest kept (docs/research/INDEX_BACKTESTS.md
s5): VIX/VIX3M (x, every family, under board.TS_MAX) and VIX9D/VIX (y, A14, under board.FRONT_MAX). SKEW under
board.SKEW_WARN is an amber warning only.

7 Dec 2026 (Grok, Bhavik: "the hub already has the fly app's rules"): every index structure is placed and rated
from the hub's own rules, the same code the Rule cards run:
- A14 and F49: the board's backtest gates (board.TS_MAX, board.FRONT_MAX).
- Fly + call diagonal, put BWB, put calendar, call calendar: the board's VIX/VIX3M gate (board.build puts it in
  front of every family), FLY's regime conditions (fly/strategies.bwb_conditions / calendar_conditions, the VIX3M
  band in fly/structures.score_structure) and FLY's own verdict (fly/engine.scan, the Rule card's Yes / Marginal /
  No). The verdict is the last word, so the map cannot say "fits" where the Rule card says skip.
Where the rules say nothing about an axis (VIX9D/VIX for everything but A14), the placement uses leg-by-leg
reasoning, marked heuristic: it can raise a caution, never turn a rule pass into a fail.
Missing data is missing, never a pass. Read-only.
"""
from __future__ import annotations

import logging

import math

from trading_hub.core import clock, smsf
from trading_hub.session.check import WATCH, WATCH_WHY, paused, watched

from . import a14
from . import board as B
from . import service as S

TRAIL = 4
FRONT_HEUR = 1.0      # VIX9D above VIX: FLY's own stress banner (market/regime.regime_banners); heuristic for the map
SCAN_TTL = 90         # seconds: the four FLY scans are the board's, re-run at most this often for the map

# family, label, short tag, legs, greeks signature, leg-based regime reasoning (only used where the rules are silent)
STRUCTS = [
    ("a14", "A14 put BWB", "best edge", "+1 / −2 / +1 put BWB, one expiry, skipped lower wing",
     "θ+ · vega− · Γ− · Δ+",
     "Short-gamma body below spot; the backtest gates already cover both axes."),
    ("f49", "F49 put fly", None, "+1 / −2 / +1 balanced put fly, one expiry",
     "θ+ · vega− · Γ− · Δ≈0",
     "Short-gamma body: VIX9D above VIX means the next week is priced to move fast through the body."),
    ("put_bwb", "Put BWB", "FLY · 30-150 DTE", "long put above, two ~25-30Δ shorts, cheaper long put further down",
     "θ+ · vega− · Γ− · Δ+",
     "Short gamma at the shorts with a fixed tail below the skip: a front-end inversion is the gap risk it can't hedge."),
    ("fly", "Fly + call diagonal", "FLY · core", "balanced/BWB put fly + short front call vs long back call",
     "θ+ · vega≈0 · Γ− · Δ≈0",
     "Short-gamma fly core; the long back-month call is an upside vega hedge. Front stress hits the core harder "
     "than the hedge pays."),
    ("put_cal", "Put calendar", "FLY · 2 expiries", "short front put, long later put (same or lower strike)",
     "θ+ · vega+ (back) · Γ− · Δ≈0 to −",
     "Long back-month vega, short front gamma: wants contango, a calm front month and a flat-to-slightly-down drift. "
     "A rich front helps the entry but a fast move away from the strike collapses the spread."),
    ("call_cal", "Call calendar", "FLY · 2 expiries", "short front call, long later call (same or higher strike)",
     "θ+ · vega+ (back) · Γ− · Δ≈0 to +",
     "Long back-month vega, short front gamma: likes a slow grind up with low front IV. Front stress usually comes "
     "with a sell-off, which leaves the call spread stranded."),
]


def _ratio(a, b):
    return round(a / b, 3) if a and b else None


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _trail(store) -> list[dict]:
    """The last TRAIL daily closes before today (oldest first), both ratios from the same dates."""
    try:
        v, v3, v9 = store.dseries("VIX"), store.dseries("VIX3M"), store.dseries("VIX9D")
    except Exception:  # noqa: BLE001
        return []
    idx = v.index.intersection(v3.index).intersection(v9.index)
    out = []
    for d in list(idx)[-(TRAIL + 1):-1]:
        out.append({"date": d.strftime("%Y-%m-%d"), "term": _ratio(float(v[d]), float(v3[d])), "front": _ratio(float(v9[d]), float(v[d]))})
    return out


def _events(store) -> list[dict]:
    from trading_hub.index.fly import engine as FE
    try:
        return S._cached("fly_events", lambda: FE.market_events(store)[0])
    except Exception:  # noqa: BLE001  feed down: FLY's conditions leave events out, as its scan does
        return []


def _fly_regime(st, store):
    """FLY's own context (regime + conditions inputs), or (None, None, why) when SPX / VIX history is missing."""
    from trading_hub.index.fly import strategies as FS
    from trading_hub.index.fly.market import snapshot_from_store
    from trading_hub.index.fly.settings import load_settings
    from trading_hub.market.regime import analyse_regime
    try:
        settings = load_settings(st.settings, _events(store))     # the economic calendar, as FLY's scan reads it
        m = snapshot_from_store(store, settings)
        if m.term.vix3m is None:
            raise LookupError("VIX3M history is not loaded yet")
        reg = analyse_regime(m.spx, m.vix, m.vix9d, m.vix3m, m.vix6m, settings, as_of=m.as_of, source=m.source)
        return reg, FS.context_from(reg, m, settings, clock.us_date()), settings, None
    except Exception as e:  # noqa: BLE001  missing history: FLY's rules show as missing, never as a pass
        return None, None, None, f"{type(e).__name__}: {e}"


def _fly_conditions(key: str, reg, ctx, settings: dict) -> list[dict]:
    """FLY's regime-level conditions for one structure, from the same functions its scanner calls. Chain-level tests
    (the shorts' richness for a BWB, the fly's debit % of width) are left to FLY's verdict."""
    from datetime import timedelta
    from trading_hub.index.fly import strategies as FS
    if key == "fly":
        v3 = _num(reg.vix3m)
        vc = settings["vix3m"]
        dc = settings["debit_pct"]
        return [{"name": "VIX3M band", "ok": None if v3 is None else True, "value": v3, "src": "FLY rule",
                 "rule": (f"VIX3M {v3:.1f}: " + ("high band, a balanced fly is favoured when its debit is at or under "
                          f"{dc['sym_cheap']}% of the wing" if v3 >= vc["high"] else "") +
                          (" / " if vc["high"] <= v3 < vc["moderate_max"] else "") +
                          (f"moderate band, a broken wing is favoured when the balanced fly costs over {dc['bwb_expensive']}%"
                           if v3 < vc["moderate_max"] else "")) if v3 is not None else "no VIX3M"}]   # a 3+ cluster only caps FLY's verdict at Marginal: it shows as 'wait' via the verdict
    cfg = FS.strategy_params(key, settings)["conditions"]
    if key == "put_bwb":
        conds = FS.bwb_conditions(ctx, float("nan"), cfg)[1:]          # [0] is the shorts' richness: chain-level
    else:
        conds = FS.calendar_conditions(ctx, (ctx.today + timedelta(days=30)).strftime("%Y%m%d"), cfg)   # a ~30 DTE front: the 7-day event window is what it tests
    return [{"name": n, "ok": bool(ok), "value": None, "src": "FLY condition", "rule": txt} for n, ok, txt in conds]


def _snapshot_verdicts(st, account: str | None) -> dict | None:
    """13 Dec (sync audit #1): the decision snapshot's board already ran FLY's scans for this account; read them, so the
    map, the Index cards and Session Check show the same yes / no. None when that board has none (then scan here)."""
    keys = B.fly_strategies(st.settings)
    try:
        from trading_hub import snapshot
        v = (snapshot.for_account(st, account).get("board") or {}).get("verdicts") or {}
    except Exception:  # noqa: BLE001
        return None
    if not v or not all(isinstance(v.get(k), dict) and ("decision" in v[k] or v[k].get("status") == "missing") for k in keys):
        return None
    return {k: ({"status": "missing", "why": v[k].get("why")} if v[k].get("status") == "missing" else
                {"status": v[k].get("status"), "decision": v[k].get("decision"), "label": v[k].get("label"),
                 "reasons": list(v[k].get("reasons") or [])[:3], "name": v[k].get("name"), "source": v[k].get("source")})
            for k in keys}


def _fly_verdicts(st, account: str | None) -> dict:
    """FLY's own scan for each structure (the Rule card's verdict): the snapshot board's (one scan for every tab), else
    run here, cached briefly: four model scans are not free."""
    got = _snapshot_verdicts(st, account)
    if got is not None:
        return got
    from trading_hub.index.fly import engine as FE
    store = S.store_of(st)
    acct = S.account_mode(st, account)
    scope = S.clash_scope(account)

    def run():
        ev = _events(store)
        out = {}
        for k in B.fly_strategies(st.settings):
            try:
                r = FE.scan(k, store, st.settings, acct, st.extras.get("positions"), events=ev, scope=scope)
            except Exception as e:  # noqa: BLE001  missing history or a model failure: shown as missing
                out[k] = {"status": "missing", "why": f"{type(e).__name__}: {e}"}
                continue
            vd = r.get("verdict") or {}
            out[k] = {"status": r.get("status"), "decision": vd.get("decision"), "label": vd.get("label"),
                      "reasons": list(vd.get("reasons") or [])[:3], "name": vd.get("name"), "source": r.get("source")}
        return out
    from trading_hub import snapshot
    sid = snapshot.get(st).id   # 12 Dec: a new decision snapshot re-runs FLY's verdicts at once (was up to 90 s behind)
    pre = f"smap_fly:{acct}:{scope}:"
    with S._LOCK:   # keep only this snapshot's entry
        for k in [k for k in S._CACHE if isinstance(k, str) and k.startswith(pre) and k != pre + sid]:
            S._CACHE.pop(k, None)
    return S._cached(pre + sid, run, ttl=SCAN_TTL)


def _state(rules: list[dict], verdict: dict | None) -> str:
    """fit / wait / skip / missing. Any rule fail or a 'No' verdict = skip; a Marginal verdict = wait."""
    if any(r["ok"] is False for r in rules) or (verdict or {}).get("decision") == "no":
        return "skip"
    if any(r["ok"] is None for r in rules) or (verdict is not None and verdict.get("decision") is None):
        return "missing"
    if (verdict or {}).get("decision") == "marginal":
        return "wait"
    return "fit"


def build(st, account: str | None = None) -> dict:
    store = S.store_of(st)
    blob = a14.load_chain(store)
    from trading_hub import snapshot
    V = snapshot.get(st).vol or None  # 11 Dec: the decision snapshot's one reading, as every other tab
    term, src, v, v3 = B.vol_ratio(store, blob, "VIX", "VIX3M", V)  # one source per ratio, never live over a close
    front, _, v9, _ = B.vol_ratio(store, blob, "VIX9D", "VIX", V)
    term, front = _ratio(term, 1.0), _ratio(front, 1.0)
    sk = B._last(store, "SKEW")
    t_ok = None if term is None else term < B.TS_MAX
    f_ok = None if front is None else front < B.FRONT_MAX
    acct = S.account_mode(st, account)
    is_smsf = smsf.is_smsf(acct)
    def ts_rule_for(fam):
        g = B.ts_gate_for(fam, term, src, v3)
        return {"name": "VIX/VIX3M", "ok": g["ok"], "warn": g.get("warn", False), "value": term, "src": "board gate (backtest 2009-26)",
                "rule": g["rule"], "flips": g["flips"]}
    ts_rule = ts_rule_for("a14")
    fg = next(g for g in B._a14_vol_gates(store, blob) if g["name"] == "VIX9D/VIX")
    fr_rule = {"name": "VIX9D/VIX", "ok": f_ok, "value": front, "src": "board gate (backtest 2009-26)",
               "rule": f"under {B.FRONT_MAX}: A14, held out of sample", "flips": fg.get("flips")}
    heur = {"name": "VIX9D/VIX", "ok": None if front is None else front < FRONT_HEUR, "value": front, "src": "heuristic",
            "rule": f"under {FRONT_HEUR}: above it FLY's banner calls the front end inverted, a stress signal"}

    sc = B.scare_gate(store, V)
    scare = {"name": sc["name"], "ok": None if sc["value"] is None else not sc["warn"], "value": sc["value"], "src": "warning (model test)", "rule": sc.get("text") or sc["rule"]}
    reg, ctx, fsettings, fly_why = _fly_regime(st, store)
    verdicts = _fly_verdicts(st, account) if fly_why is None else {}

    fams = []
    off = paused(st.settings)      # the paused calendars are left off the map
    for fam, label, tag, legs, greeks, reasoning in STRUCTS:
        if B.GROUPS[fam] in off:
            continue
        locked = is_smsf and fam == "call_cal"      # FLY's own allowed_strategies: the only index structure SMSF can't hold
        if fam == "a14":
            rules, heuristics, verdict, zone = [ts_rule, fr_rule], [], None, {"x_max": B.TS_MAX, "y_max": B.FRONT_MAX, "y_basis": "rule"}
        elif fam == "f49":
            rules, heuristics, verdict, zone = [ts_rule_for(fam)], [heur, scare], None, {"x_max": B.TS_HARD, "y_max": FRONT_HEUR, "y_basis": "heuristic"}
        else:
            if fly_why is None:
                fc = _fly_conditions(fam, reg, ctx, fsettings)
            else:
                fc = [{"name": "FLY conditions", "ok": None, "value": None, "src": "FLY condition", "rule": fly_why}]
            rules = [ts_rule_for(fam)] + fc
            heuristics = [heur]
            vd = verdicts.get(fam)
            verdict = None if vd is None else ({"decision": None, "label": "missing", "reasons": [vd.get("why")]}
                                               if vd.get("status") == "missing" else vd)
            if verdict is None:
                verdict = {"decision": None, "label": "missing", "reasons": [fly_why or "no FLY scan"]}
            zone = {"x_max": B.TS_HARD if fam in B.TS_SOFT else B.TS_MAX, "y_max": FRONT_HEUR, "y_basis": "heuristic"}
        state = "locked" if locked else _state(rules, verdict)
        fail = next((r for r in rules if r["ok"] is False), None)
        amber = next((r for r in rules if r.get("warn")), None)
        short = ("SMSF: not allowed" if locked else f"✗ {fail['name']}" if fail else
                 f"one size down: {amber['name']}" if amber and state == "fit" else
                 (verdict or {}).get("label") if verdict and state in ("skip", "wait") else
                 "data missing" if state == "missing" else "fits now")
        if fam in watched(st.settings) and state == "fit":
            state, short = "watch", WATCH.lower()
        caution = [h for h in heuristics if h["ok"] is False]
        fams.append({"family": fam, "label": label, "tag": tag, "legs": legs, "greeks": greeks, "reasoning": reasoning,
                     "zone": zone, "rules": rules, "flips": next((r["flips"] for r in rules if r.get("flips")), None), "heuristics": heuristics, "verdict": verdict, "state": state,
                     "fits": None if state == "missing" else state == "fit", "short": short, "locked": locked,
                     "caution": bool(caution), "placement": "rule" if zone["y_basis"] == "rule" else "rule + heuristic",
                     "why": (smsf.CASH_INDEX_NOTE if locked else
                             "; ".join(f"{r['name']} {'✓' if r['ok'] else '✗' if r['ok'] is False else '?'}" for r in rules)),
                     "smsf_note": ("SMSF: FLY swaps the call diagonal for a short call vertical, a call debit spread or a "
                                   "put calendar/diagonal" if is_smsf and fam == "fly" else None)})
    # 13 Dec (sync audit #1): the same FLY pill the Index cards and Session Check show (session.engine_of on the same
    # scan; both calendars carry the Calendars family's engine, as the cards do)
    try:
        from trading_hub.session import service as SSV
        for f in fams:
            parent = {"put_cal": "cal", "call_cal": "cal"}.get(f["family"], f["family"])
            f["engine"] = SSV.engine_of(verdicts, parent) if parent in SSV.ENGINE_OF else None
    except Exception:  # noqa: BLE001 - the map still shows its own states
        logging.getLogger(__name__).exception("strategy map engine")
    ok = term is not None and front is not None
    return {"status": "ok" if ok else "missing",
            "why": None if ok else "no VIX / VIX3M / VIX9D levels yet: run a market update",
            "account": acct, "source": src,
            "now": {"term": term, "front": front, "vix": v, "skew": sk, "vix3m": v3, "vix9d": v9},
            "gates": [{"name": "VIX/VIX3M", "value": term, "limit": B.TS_MAX, "ok": t_ok},
                      {"name": "VIX9D/VIX", "value": front, "limit": B.FRONT_MAX, "ok": f_ok},
                      {"name": "SKEW", "value": sk, "limit": B.SKEW_WARN, "ok": None, "warn": sk is not None and sk < B.SKEW_WARN}],
            "limits": {"term": B.TS_MAX, "term_hard": B.TS_HARD, "front": B.FRONT_MAX, "skew": B.SKEW_WARN, "front_heur": FRONT_HEUR},
            "families": fams, "untested": [], "trail": _trail(store), "fly_missing": fly_why,
            "basis": "Gates validated by the 2009-26 backtest; FLY's conditions and verdict are its rule-based heuristics "
                     "(the Rule cards); the VIX9D/VIX cap for non-A14 structures is leg-based reasoning (heuristic)."}
