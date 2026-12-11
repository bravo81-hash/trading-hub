"""FLY scans on the hub (F5, F6, F9, H6, SMSF variants). from: FLY engine.py.

One scan = market (C4's SPX/VIX history) → regime → candidates from the stored TWS chain for that strategy
(LIVE) or FLY's model chain when none was fetched (MODEL, labelled everywhere) → quote quality → score →
pick with the A13 position check → today's verdict → alternatives #2..N. Read-only: candidates carry `legs`
for Stage (C10) to read later; nothing here builds an order.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import pandas as pd

from trading_hub.core import clock, smsf
from trading_hub.market.regime import analyse_regime, regime_banners

from . import alternatives as A
from . import live
from . import strategies as S
from .market import MarketSnapshot, now_labels, pick_expiries, snapshot_from_store, synthetic_chain
from .settings import load_settings
from .structures import (Structure, apply_sym_vs_bwb_tag, assess_quote_quality, build_one, pnl_grid, recommend,
                         score_structure, structure_to_row)
from .verdict import DECISION_NO, LABELS, events_within, session_status, todays_verdict

STRATEGIES = S.ALL_STRATEGIES


# from: FLY engine.py:73
def _dedupe(structures: list[Structure]) -> list[Structure]:
    seen, out = set(), []
    for s in structures:
        key = (s.front_exp, s.back_exp, int(round(s.skip)))
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def _ordered(items: list, pick) -> list:
    """The pick first, then by score (FLY _ranked_table / ranked_table)."""
    rest = sorted((x for x in items if pick is None or x.id != pick.id), key=lambda x: -float(x.score))
    return ([pick] if pick is not None else []) + rest


# from: FLY engine.py:149
def _conflict_aware(items, settings, pcheck, recommend_fn) -> dict:
    conflicts = A.conflicts_for(items, pcheck, A.skip_same_side(settings["_hub"]))
    rec = A.choose_with_conflicts(items, recommend_fn, conflicts)
    rec["conflicts"] = conflicts
    return rec


# from: FLY engine.py:161
def _conflict_note(verdict, rec: dict) -> None:
    note = rec.get("conflict_note")
    if not note or verdict is None:
        return
    verdict.reasons.insert(0, note)
    if rec.get("all_conflict"):
        verdict.decision, verdict.label = DECISION_NO, LABELS[DECISION_NO]
        chip = "Every candidate conflicts with a position"
    else:
        chip = "Pick changed: a leg conflicts with a position"
    verdict.chips = [chip] + [c for c in verdict.chips if c != chip][:2]


def _fly_structures(blob, market, settings, account_mode, today, notes) -> list[Structure]:
    """Every DTE pair × BWB skip, from the stored chain (LIVE) or the model chain (MODEL)."""
    out = []
    if blob:
        pairs = [(f, blob["exp"][f], b, blob["exp"][b]) for f, b in blob["pairs"]]
        frame = lambda rt, e: live.frame(blob, rt, e)  # noqa: E731
    else:
        targets = sorted({t for p in settings["dte_pairs"] for t in p})
        got = pick_expiries(today, targets, settings.get("prefer_monthly", True))
        pairs = []
        for f_t, b_t in settings["dte_pairs"]:
            (fe, fd, _, fk), (be, bd, _, bk) = got[f_t], got[b_t]
            if fe != be:
                pairs.append((fe, {"dte": fd, "monthly": fk == "monthly"}, be, {"dte": bd, "monthly": bk == "monthly"}))
        cache: dict = {}

        def frame(rt, e):
            if (rt, e) not in cache:
                info = next(i for x, i in [(p[0], p[1]) for p in pairs] + [(p[2], p[3]) for p in pairs] if x == e)
                cache[(rt, e)] = synthetic_chain(market.spot, e, info["dte"], rt, market.term, market.r, market.q,
                                                 settings, trading_class="SPX" if info["monthly"] else "SPXW")
            return cache[(rt, e)]
    smsf_mode = account_mode == "SMSF"
    for f_exp, f_info, b_exp, b_info in pairs:
        puts, calls_f = frame("P", f_exp), frame("C", f_exp)
        calls_b = calls_f if smsf_mode else frame("C", b_exp)
        puts_b = frame("P", b_exp) if smsf_mode else None
        if puts.empty or calls_f.empty or (not smsf_mode and calls_b.empty):
            notes.append(f"Empty chain for {f_exp}/{b_exp}; skipped.")
            continue
        for skip in settings["bwb_skips"]:
            try:
                out.append(build_one(f_exp, f_info["dte"], b_exp, b_info["dte"], puts, calls_f, calls_b, skip=skip,
                                     settings=settings, front_kind="monthly" if f_info["monthly"] else "weekly",
                                     back_kind="monthly" if b_info["monthly"] else "weekly",
                                     account_mode=account_mode, puts_back=puts_b))
            except Exception as exc:  # noqa: BLE001  one pair failing must not lose the rest; shown in notes
                notes.append(f"Could not build {f_info['dte']}/{b_info['dte']} skip={skip}: {exc}")
    return out


def _strategy_cands(strategy, blob, market, regime, settings, account_mode, today, notes):
    params = S.strategy_params(strategy, settings)
    rights = ["P"] if strategy in (S.PUT_BWB, S.PUT_CAL) else ["C"]
    if blob:
        need = sorted((S.Expiry(e, int(i["dte"]), "monthly" if i["monthly"] else "weekly", i["tradingClass"])
                       for e, i in blob["exp"].items()), key=lambda e: e.dte)
        chains = {}
        for e in need:
            for rt in rights:
                df = live.frame(blob, rt, e.exp)
                if not df.empty:
                    chains[(rt, e.exp)] = df
    else:
        need = S.needed_expiries(strategy, S.demo_expiry_grid(today, bool(params.get("include_weeklies"))), settings)
        chains = {(rt, e.exp): synthetic_chain(market.spot, e.exp, e.dte, rt, market.term, market.r, market.q, settings,
                                               trading_class=e.trading_class) for e in need for rt in rights}
    ctx = S.context_from(regime, market, settings, today)
    if not ctx.event_calendar and strategy in S.CALENDARS:
        notes.append("No event dates are loaded (the economic calendar feed is down and index.fly.event_calendar is "
                     "empty), so the calendar conditions leave events out: check FOMC/CPI/NFP yourself.")
    return S.build_candidates(strategy, need, chains, ctx, settings, account_mode), ctx, params, need


def _leg(lg) -> dict:
    return {"qty": lg.qty, "right": lg.right, "strike": lg.strike, "expiry": lg.expiry, "tradingClass": lg.tradingClass,
            "conId": lg.conId or None,
            "dte": lg.dte, "mid": lg.mid, "bid": lg.bid, "ask": lg.ask, "delta": lg.delta, "theta": lg.theta,
            "vega": lg.vega, "iv": lg.iv, "source": lg.source}


def _num(v):
    return None if v is None or (isinstance(v, float) and not math.isfinite(v)) else v


def _item(x, conflicts: dict, hub_settings: dict, account_mode: str) -> dict:
    """One structure / candidate for the page: table row, legs, greeks, conflicts, SMSF status."""
    row = structure_to_row(x) if isinstance(x, Structure) else S.candidate_to_row(x)
    cs = conflicts.get(x.id) or []
    legs = [_leg(lg) for lg in x.legs]
    out = {"id": x.id, "row": {k: _num(v) for k, v in row.items()}, "legs": legs,
           "greeks": {k: _num(v) for k, v in x.net_greeks_dollars().items()}, "score": _num(float(x.score)),
           "data_quality": x.data_quality, "quality_notes": list(x.quality_notes), "quotes_ok": bool(x.quotes_ok),
           "reasons": list(x.reasons), "regime_tag": x.regime_tag,
           "conflicts": [c.as_dict() for c in cs], "blocked": any(c.blocking for c in cs),
           "smsf": smsf.check("SPX", legs, hub_settings) if smsf.is_smsf(account_mode) else None}
    if not isinstance(x, Structure):
        out["conditions"] = [{"label": a, "ok": bool(b), "value": c} for a, b, c in x.conditions]
        out["filters"] = {k: {kk: _num(vv) if not isinstance(vv, (str, bool)) else vv for kk, vv in v.items()}
                          if isinstance(v, dict) else v for k, v in x.filters.items()}
        out["kind_label"], out["notation"] = x.kind_label, x.notation
    return out


def _verdict(v) -> dict | None:
    if v is None:
        return None
    s = v.session
    return {"decision": v.decision, "label": v.label, "kind": v.structure_kind, "name": v.structure_name,
            "pick_id": v.pick_id, "legs": v.legs, "chips": list(v.chips), "reasons": list(v.reasons),
            "session": None if s is None else {"open": s.open, "label": s.label, "message": s.message, "time_et": s.time_et},
            "data_quality": v.data_quality, "quotes_ok": v.quotes_ok, "heuristic": v.heuristic_note, "favored": v.favored}


def market_events(store, now=None, days: int = 120) -> tuple[list[dict], str]:
    """{date, name} high-impact US releases from C4's economic calendar for the event conditions."""
    from datetime import timedelta

    from trading_hub.market import econ
    t = clock.now_et(now)
    try:
        c = econ.calendar(store, t.date().isoformat(), (t.date() + timedelta(days=days)).isoformat(), widen=False, now=now)
    except Exception as e:  # noqa: BLE001  feed down: the conditions leave events out and say so
        return [], f"unavailable ({type(e).__name__})"
    big = [e for e in c.get("result") or [] if not any(k.lower() in e.get("title", "").lower() for k in econ.NOT_BIG)
           and (e.get("kind") in econ.BIG_KINDS or any(k.lower() in e.get("title", "").lower() for k in econ.BIG))]
    return [{"date": e["date"][:10], "name": e.get("title") or "event"} for e in big], c.get("feed") or "ok"


def scan(strategy: str, store, hub_settings: dict, account_mode: str, positions: dict | None,
         now: datetime | None = None, events: list[dict] | None = None, scope: str | None = None,
         V: dict | None = None) -> dict:
    """The payload for /api/index/fly. Raises LookupError when SPX/VIX history is missing.
    ``scope``: whose positions the leg-clash check reads (an alias; None = every account, as FLY did)."""
    if strategy not in STRATEGIES:
        raise ValueError(f"strategy must be one of {', '.join(STRATEGIES)}")
    now = clock.now_et(now)
    today = clock.us_date(now)
    acct = "SMSF" if smsf.is_smsf(account_mode) else "MGN"
    settings = load_settings(hub_settings, events)
    settings["_hub"] = hub_settings
    blob = live.load(store, strategy, acct)
    market: MarketSnapshot = snapshot_from_store(store, settings, live_spot=(blob or {}).get("spot"), V=V)
    if market.term.vix3m is None:
        raise LookupError("VIX3M history is not loaded yet: the FLY scores and calendar conditions need it")
    regime = analyse_regime(market.spx, market.vix, market.vix9d, market.vix3m, market.vix6m, settings,
                            as_of=market.as_of, source=market.source)
    mode = "LIVE" if blob else "DEMO"
    notes: list[str] = list((blob or {}).get("notes") or [])
    pcheck = A.position_check_for(positions, hub_settings, scope)
    base = {"strategy": strategy, "label": S.STRATEGY_LABELS[strategy], "account": account_mode, "account_kind": acct,
            "source": "live" if blob else "model", "chain_ts": (blob or {}).get("ts"), "spot": market.spot,
            "as_of": market.as_of, "banners": [list(b) for b in regime_banners(regime)],
            "position_check": pcheck.as_dict(), "clock": list(now_labels(now)), "model": True,
            "validated": False, "basis": "Rules are FLY's heuristics (not backtested); the big-move signals are validated."}
    if not S.is_allowed(strategy, acct):
        rec = {"headline": f"{S.STRATEGY_LABELS[strategy]} is not available in {acct}.", "pick": None, "fit": False,
               "reasons": [S.SMSF_BLOCK_REASON], "ranked": [], "passed_over": None}
        v = todays_verdict(pick=None, recommendation=rec, regime=regime, mode=mode)
        v.reasons.insert(0, S.SMSF_BLOCK_REASON)
        return {**base, "status": "blocked", "why": S.SMSF_BLOCK_REASON, "verdict": _verdict(v), "items": [],
                "alternatives": [], "notes": notes + [S.SMSF_BLOCK_REASON]}
    if strategy == S.FLY:
        items = _fly_structures(blob, market, settings, acct, today, notes)
        items = [score_structure(assess_quote_quality(x, market.spot, market.term, market.r, market.q, settings),
                                 settings, regime.vix3m, regime.cluster) for x in items]
        items = apply_sym_vs_bwb_tag(_dedupe(items), settings, regime.vix3m)
        rec = _conflict_aware(items, settings, pcheck, lambda xs: recommend(xs, settings, regime.vix3m, regime.cluster, regime.n_on))
        ev = None
    else:
        items, ctx, params, need = _strategy_cands(strategy, blob, market, regime, settings, acct, today, notes)
        for c in items:
            assess_quote_quality(c, market.spot, market.term, market.r, market.q, settings)
            S.refresh_metrics(c, ctx, settings, params)
        rec = _conflict_aware(items, settings, pcheck, lambda xs: S.recommend_candidates(xs, strategy, ctx))
        ev = events_within(today, 2, ctx.event_calendar)
        notes.append(f"{S.STRATEGY_LABELS[strategy]}: {len(items)} candidates across {len(need)} SPX expiries.")
    pick = rec.get("pick")
    v = todays_verdict(pick=pick, recommendation=rec, regime=regime, session=session_status(now),
                       data_quality=pick.data_quality if pick is not None else "Model",
                       quotes_ok=pick.quotes_ok if pick is not None else True, events=ev, mode=mode, settings=settings)
    _conflict_note(v, rec)
    ordered = _ordered(items, pick)
    conflicts = rec["conflicts"]
    alts = A.build_alternatives(ordered, pick, A.alt_count(settings), conflicts)
    if not blob:
        notes.append("MODEL: no TWS chain fetched for this scan, so prices and greeks are FLY's Black-Scholes model with "
                     "a VIX-based skew, not quotes. Fetch the chain for live prices.")
    return {**base, "status": "ok", "headline": rec.get("headline"), "fit": rec.get("fit"),
            "why": list(rec.get("reasons") or []), "conflict_note": rec.get("conflict_note"),
            "passed_over": getattr(rec.get("passed_over"), "id", None),
            "verdict": _verdict(v), "pick_id": pick.id if pick is not None else None,
            "items": [_item(x, conflicts, hub_settings, account_mode) for x in ordered],
            "alternatives": [{"rank": a["rank"], "id": a["id"], "differs": a["differs"], "shared_legs": a["shared_legs"],
                              "shares_short_with_pick": a["shares_short_with_pick"]} for a in alts],
            "alt_hidden": A.hidden_conflict_count(ordered, pick, conflicts), "notes": notes,
            "events": [{"date": str(e["date"]), "name": e.get("name")} for e in (ev or [])]}


def risk(strategy: str, item_id: str, store, hub_settings: dict, account_mode: str, positions: dict | None,
         iv_shock: float = 0.0, now: datetime | None = None, events: list[dict] | None = None) -> dict:
    """P&L curves (T+0, T+N, front expiry) for one candidate of a fresh scan. from: FLY engine.make_risk_grid."""
    res = _scan_objects(strategy, store, hub_settings, account_mode, now, events)
    x = next((i for i in res["items"] if i.id == item_id), None)
    if x is None:
        return {"status": "missing", "why": "that candidate is not in the current scan (the chain may have changed)"}
    m, settings = res["market"], res["settings"]
    if isinstance(x, Structure):
        df = pnl_grid(x, m.spot, m.term, m.r, m.q, settings, iv_shock=iv_shock, extra_days=[30])
    else:
        df = S.candidate_pnl_grid(x, m.spot, m.term, m.r, m.q, settings, iv_shock=iv_shock,
                                  extra_days=[min(30, max(1, x.front_dte // 2))])
    cols = [c for c in df.columns if c != "spot"]
    return {"status": "ok", "spot": m.spot, "x": [float(v) for v in df["spot"]],
            "series": [{"name": c, "data": [_num(float(v)) for v in df[c]]} for c in cols],
            "strikes": sorted({lg.strike for lg in x.legs}), "iv_shock": iv_shock, "model": True}


def _scan_objects(strategy, store, hub_settings, account_mode, now, events) -> dict[str, Any]:
    """The scan's candidate objects (for the risk graph), without the A13 pass."""
    now = clock.now_et(now)
    acct = "SMSF" if smsf.is_smsf(account_mode) else "MGN"
    settings = load_settings(hub_settings, events)
    settings["_hub"] = hub_settings
    blob = live.load(store, strategy, acct)
    market = snapshot_from_store(store, settings, live_spot=(blob or {}).get("spot"))
    regime = analyse_regime(market.spx, market.vix, market.vix9d, market.vix3m, market.vix6m, settings,
                            as_of=market.as_of, source=market.source)
    notes: list[str] = []
    today = clock.us_date(now)
    if strategy == S.FLY:
        items = _fly_structures(blob, market, settings, acct, today, notes)
    else:
        items = _strategy_cands(strategy, blob, market, regime, settings, acct, today, notes)[0]
    return {"items": items, "market": market, "settings": settings}


def overview(store, hub_settings: dict, account_mode: str, positions: dict | None, now=None, events=None,
             scope: str | None = None) -> dict:
    """F9 "Scan all strategies": one row per strategy with its verdict and best pick. from: FLY scan_all_overview."""
    rows = []
    for key in STRATEGIES:
        try:
            r = scan(key, store, hub_settings, account_mode, positions, now, events, scope=scope)
        except (LookupError, ValueError) as e:
            rows.append({"strategy": key, "label": S.STRATEGY_LABELS[key], "status": "missing", "why": str(e)})
            continue
        p = next((i for i in r.get("items") or [] if i["id"] == r.get("pick_id")), None)
        rows.append({"strategy": key, "label": r["label"], "status": r["status"], "source": r["source"],
                     "verdict": (r.get("verdict") or {}).get("label"), "decision": (r.get("verdict") or {}).get("decision"),
                     "pick": p["id"] if p else None, "theta_usd": p["greeks"]["theta_usd"] if p else None,
                     "vega_usd": p["greeks"]["vega_usd"] if p else None,
                     "max_loss_usd": p["row"].get("Max_Loss_$") if p else None, "score": p["score"] if p else None,
                     "blocked": p["blocked"] if p else None})
    return {"rows": rows, "account": account_mode}


def table(items: list[dict]) -> pd.DataFrame:  # for tests and the CLI
    return pd.DataFrame([i["row"] for i in items])
