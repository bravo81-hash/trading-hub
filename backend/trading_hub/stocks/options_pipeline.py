"""Options Structurer orchestration: chart states for the whole list -> finalists -> chains ->
1-2 defined-risk structures each, with the FA "already held" guardrail.

Research and education only, not personal financial advice. Look-only.
"""

from __future__ import annotations

import concurrent.futures
import time
from collections import Counter

from . import held as POS
from . import held_checks as HC
from . import options_data as OD
from . import options_screen as OS
from . import options_structures as OB
from . import universe as U
from .data import scan_fetched_at

INDEX_BARS = {"SPX": "^SPX", "RUT": "^RUT", "NDX": "^NDX"}     # cash indexes: bars from the index series
from .timeutil import both_zones


# from: pv scanner/options_pipeline.py:24
def _bars_for(tickers: list[str], settings: dict, mode: str):
    from .data import load_universe
    res = load_universe(settings, tickers, mode=mode)
    return _timed(settings, res)


def _timed(settings: dict, res) -> dict:
    """The frames, each with `attrs["bars_at"]`: when its newest bar was asked for (data.bar_kind reads it), or None when
    nobody knows. Never the time of this call: that would make an old bar the day's close."""
    from .data import bar_times
    at = bar_times(settings, res)
    for t, df in res.frames.items():
        df.attrs["bars_at"] = at.get(t)
    return res.frames


# from: pv scanner/options_pipeline.py:30
def run(*args, **kwargs) -> dict:
    """v2.4.2 (re-review H): the whole run holds the shared flag, so the background IV sweep pauses meanwhile."""
    from .iv_auto import options_run
    with options_run():
        return _run(*args, **kwargs)


# from: pv scanner/options_pipeline.py:37
def _run(bundle: dict, settings: dict, account: str = "MGN", tickers: list[str] | None = None,
        allowed_states: list[str] | None = None, hide_held: bool = False, demo: bool = False,
        tws=None, loaders: dict | None = None, positions: dict | None = None,
        bars_loader=None, progress=None, only_tickers: bool = False, universe: dict | None = None) -> dict:
    """Run the structurer. `tickers` are manual lookups (always included); `only_tickers` skips the finalists."""
    t0 = time.time()
    if tws is None and not demo and bundle.get("res") is not None and getattr(bundle["res"], "tws_port", None):
        tws = bundle["res"].tws_port
    pos = positions if positions is not None else POS.load(settings)
    held = set(pos["agg"])
    c = settings.get("options", {}) or {}
    states = OS.screen(bundle, settings)
    manual = [t.upper().strip() for t in (tickers or []) if t.strip()]
    uni_info = {"mode": c.get("universe_mode", "options")}
    want_uni = []
    if uni_info["mode"] == "options":
        uni = universe if universe is not None else U.options_universe(settings, held=sorted(held))
        picks = bundle.get("picks")
        pv_longs = set()
        if c.get("include_pv_longs", True) and picks is not None and not picks.empty and "side" in picks:
            pv_longs = set(picks.loc[picks["side"] == "LONG", "ticker"])
        keep = set(uni) | pv_longs
        states = [s for s in states if s.ticker in keep]
        for s in states:
            if s.ticker not in uni:
                s.also.append("From the volume scan's long list (not in your options universe): check the chain liquidity")
        want_uni = [t for t in uni if t not in {s.ticker for s in states}]
        uni_info.update(n_universe=len(uni), n_pv_longs=len(pv_longs - set(uni)))
    have = {s.ticker for s in states}
    missing = list(dict.fromkeys([t for t in manual if t not in have] + ([] if only_tickers else want_uni)))
    bars = {t: f for t, (f, _p) in (bundle.get("analysed") or {}).items()}
    bars_at = {t: scan_fetched_at(bundle, t) for t in bars}
    if missing and not demo:
        load = {INDEX_BARS.get(t, t): t for t in missing}
        try:
            frames = (bars_loader or _bars_for)(list(load), settings, bundle.get("mode", "auto"))
        except Exception as e:
            frames = {}
            uni_info["note"] = f"Bars for {len(missing)} options-universe names failed ({type(e).__name__})."
        vix = ((bundle.get("regime") or {}).get("vix") or {}).get("level")
        for src, t in load.items():
            if src in frames:
                bars[t] = frames[src]
                bars_at[t] = frames[src].attrs.get("bars_at")
                cs = OS.classify(t, frames[src], settings, (bundle.get("sizes") or {}).get(t), vix, None)
                if cs:
                    states.append(cs)
        states.sort(key=lambda x: (-x.score, x.ticker))
    uni_info["n_screened"] = len(states)
    fin = OS.finalists(states, settings, include=manual, hide=held if hide_held else None, allowed_states=allowed_states)
    if only_tickers:
        fin = [s for s in fin if s.ticker in manual]
    out_rows, errors = [], []

    def one(cs, state_override=None):
        return price_one(cs, settings, account, tws=tws, demo=demo, loaders=loaders, state_override=state_override,
                         positions=pos)

    def row_for(cs, chain, iv, prop):
        return build_row(cs, chain, iv, prop, pos, manual, bars_at=bars_at.get(cs.ticker))

    workers = 1 if (tws and not demo) else int((settings.get("options") or {}).get("workers", 4))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = {ex.submit(one, cs): cs for cs in fin}
        for k, fu in enumerate(concurrent.futures.as_completed(futs)):
            cs = futs[fu]
            if progress:
                progress((k + 1) / max(1, len(fin)), cs.ticker)
            try:
                cs, chain, iv, prop, watch = fu.result()
            except Exception as e:
                errors.append(f"{cs.ticker}: {type(e).__name__}: {e}")
                continue
            out_rows.append(build_row(cs, chain, iv, prop, pos, manual, watch, bars_at.get(cs.ticker)))
    order = {s.ticker: i for i, s in enumerate(fin)}
    out_rows.sort(key=lambda r: order.get(r["cs"]["ticker"], 999))
    out_rows = sort_by_status(out_rows)            # v2.4.4: PASS > CHECK > FAIL > none, stable within each group
    # v2.3 (review #14): index/ETF hedge window is its own panel; the ETFs keep a normal chart state above
    hedge_rows = []
    if not only_tickers:
        for cs in OS.hedges(states, settings)[: int((settings.get("options") or {}).get("hedge_panel_max", 3))]:
            try:
                cs2, chain, iv, prop, _w = one(cs, state_override=OS.HEDGE)
                row = row_for(cs2, chain, iv, prop)
                row["hedge_reasons"] = cs.hedge_reasons
                row["cs"]["chart_state"] = row["cs"]["state"]          # the ETF's own chart state (shown above)
                row["cs"]["state"] = OS.HEDGE
                hedge_rows.append(row)
            except Exception as e:
                errors.append(f"hedge {cs.ticker}: {type(e).__name__}: {e}")
    result = {
        "at": both_zones(), "account": account.upper(), "secs": round(time.time() - t0, 1), "rows": out_rows,
        "hedges": hedge_rows,
        "errors": errors, "state_counts": dict(Counter(s.state for s in states)), "n_screened": len(states),
        "states": [s.to_dict() for s in states], "positions": pos, "demo": demo,
        "data_source": "TWS (OPRA)" if tws and not demo else ("DEMO" if demo else "Yahoo"),
        "hide_held": hide_held, "universe": uni_info,
    }
    # v2.3 (review #10): paper-log every card and fill outcomes of earlier ones (never breaks a run)
    if not demo and (settings.get("options") or {}).get("journal", True):
        try:
            rec = (loaders or {}).get("journal")      # C7 Review injects the paper log (G10b/d); none here
            result["journal"] = rec(settings, result, hedge_rows, bars) if rec else None
        except Exception as e:
            result["journal"] = {"error": f"{type(e).__name__}: {e}"}
    return result


# from: pv scanner/options_pipeline.py:144
def _demo_vol_index(sym: str, settings: dict) -> dict:
    return {"sym": sym, "level": 13.8, "pctile": 18.0, "rank": 18.0, "n": 252, "demo": True}


# from: pv scanner/options_pipeline.py:148
def real_short(rows: list[dict], ticker: str, today: str, inc: dict | None = None) -> dict | None:
    """v2.4.6 (review Q1): the ITM diagonal's short call as it actually sits in the TWS positions (read-only rows).
    With a logged card: the short call with that expiry (and strike). Without one: a short call on the ticker that is
    paired with a longer-dated, lower-strike long call (a diagonal / PMCC), nearest expiry first. None when no match.
    Account labels are never copied out; `fill` is the per-share fill price (avg cost / multiplier)."""
    t = ticker.upper()
    sh = [r for r in rows if r.get("symbol") == t and r.get("secType") == "OPT" and r.get("right") == "C"
          and (r.get("qty") or 0) < 0 and r.get("expiry") and r["expiry"] >= today and r.get("strike")]
    lg = [r for r in rows if r.get("symbol") == t and r.get("secType") == "OPT" and r.get("right") == "C"
          and (r.get("qty") or 0) > 0 and r.get("expiry") and r.get("strike")]
    pick = None
    if inc and inc.get("short_expiry"):
        m = [r for r in sh if r["expiry"] == inc["short_expiry"] and abs(r["strike"] - float(inc.get("short_strike") or 0)) < 1e-6]
        pick = m[0] if m else None
    if pick is None:
        # the long must sit in the SAME account as the short (an MGN short is never paired with an SMSF long)
        pairs = sorted(((r["expiry"], r) for r in sh if any(
            l.get("account") == r.get("account") and l["expiry"] > r["expiry"] and l["strike"] < r["strike"] for l in lg)),
            key=lambda x: x[0])
        pick = pairs[0][1] if pairs else None
    if pick is None:
        return None
    longs = [l for l in lg if l.get("account") == pick.get("account")
             and l["expiry"] > pick["expiry"] and l["strike"] < pick["strike"]]
    lp = max(longs, key=lambda l: l["expiry"]) if longs else None
    return {"short_strike": pick["strike"], "short_expiry": pick["expiry"], "fill": pick.get("fill"),
            "leaps_strike": lp["strike"] if lp else None, "leaps_expiry": lp["expiry"] if lp else None,
            "leaps_fill": lp.get("fill") if lp else None}


# from: pv scanner/options_pipeline.py:174
def price_one(cs, settings: dict, account: str, tws=None, demo: bool = False, loaders: dict | None = None,
              state_override: str | None = None, positions: dict | None = None):
    """Chain -> IV regime -> structure cards for one chart state (shared by the full run and the v2.4.5 quick check).
    Returns (cs, chain, iv, prop, income_watch)."""
    loaders = loaders or {}
    gated = state_override is None and OB.itm_chart_gates(cs, settings)[0]
    # v2.4.5 (review bug 1): an open ITM diagonal in the income log pins its short call's expiry for the time-value monitor
    inc = None
    if not demo and state_override is None:
        try:
            inc = (loaders or {}).get("income", lambda *_a, **_k: None)(settings, cs.ticker, today=cs.date)
        except Exception:
            inc = None
    real = None
    if state_override is None and positions:
        try:
            real = real_short(positions.get("rows") or [], cs.ticker, cs.date, inc)
        except Exception:
            real = None
    # v2.4.4: names that pass the ITM diagonal's chart gates also fetch its 14-21 DTE and LEAPS expiries.
    # v2.5.2 (review bug 1): so does any name with a real or logged open position, whatever the chart gates say today,
    # so its card (and the exit pills) never depend on the chain happening to hold those expiries
    held = real is not None or inc is not None
    s_chain = OD.with_itm_buckets(settings) if (gated or held) else settings
    pin = (real or inc or {}).get("short_expiry")
    if pin:
        s_chain = OD.with_pinned(s_chain, {"itm_held": pin})
    chain_loaders = {k: v for k, v in loaders.items() if k not in ("journal", "income")}
    chain = OD.load_chain(cs.ticker, s_chain, spot=cs.close, hv=cs.hv20, tws=tws, demo=demo, loaders=chain_loaders or None)
    # v2.4 (re-review C): rank on the Yahoo sweep history (the one daily series kept for every name)
    if demo:
        rv, hist, note = chain.get("atm_iv"), [], ""
    else:
        rv, hist, note = OD.rank_inputs(settings, cs.ticker, cs.date, chain.get("atm_iv"), chain.get("source"))
    iv = OD.iv_regime(chain.get("atm_iv"), cs.hv20, hist, settings, hv60=cs.hv60,
                      earnings_in_near=OD.near_earnings(chain), rank_iv=rv, rank_note=note)
    # v2.4.5 (review Q2): SPY / QQQ / IWM rank their volatility index for the ITM diagonal's IV gate
    if gated and cs.ticker.upper() in OB.VOL_INDEX:
        fn = loaders.get("vol_index") or (_demo_vol_index if demo else OD.vol_index_rank)
        try:
            iv["vol_index"] = fn(OB.VOL_INDEX[cs.ticker.upper()], settings)
        except Exception:
            iv["vol_index"] = {"sym": OB.VOL_INDEX[cs.ticker.upper()], "pctile": None, "rank": None}
    # ATM IV is saved only from two-sided quotes (atm_iv is None otherwise), tagged with its source
    if not demo and "saved" not in chain.get("source", ""):
        OD.save_iv(settings, cs.date, cs.ticker, chain.get("atm_iv"), cs.hv20, cs.hv60, chain.get("source", ""))
    held_entry = str((inc or {}).get("entry") or "range")      # the logged entry kind; a real position with no log: range
    prop = OB.propose(cs, chain, iv, account, settings, state_override=state_override, held_itm=held, held_entry=held_entry)
    watch = income_watch(cs, chain, real, settings, inc) if real else (income_watch(cs, chain, inc, settings) if inc else None)
    if watch is not None and real is not None:
        # 12 Dec: the held card's new short is the proposed roll; warn when its credit adds < 1% a month (warning only)
        try:
            watch["roll_gate"] = HC.roll_proposal(real, chain, prop, settings)
        except Exception as e:  # noqa: BLE001  shown as not checked, never as a pass
            watch["roll_gate"] = {"status": "missing", "text": f"Roll gate not checked: {type(e).__name__}."}
    return cs, chain, iv, prop, watch


# from: pv scanner/options_pipeline.py:225
def income_watch(cs, chain: dict, src: dict, settings: dict, logged: dict | None = None) -> dict:
    """The ITM diagonal's short call, re-priced on this refresh: time value left vs collected, plus the price-volume exit
    flags. `src` is a real TWS position (v2.4.6, source 'Position') or the logged card (source 'Logged'). For a real
    position collected = its fill price minus the intrinsic value at the logged card's close when that card is the same
    strike / expiry (else minus the intrinsic now, labelled approx)."""
    is_pos = src.get("date") is None
    mid, dte = None, None
    K = float(src["short_strike"])
    for e, v in (chain.get("expiries") or {}).items():
        if e == src.get("short_expiry"):
            dte = v["dte"]
            hit = [r for r in v["calls"] if abs(r["strike"] - K) < 1e-6]
            if hit:
                mid = hit[0]["mid"]
    spot = chain["spot"]
    basis = ""
    if is_pos:
        fill = src.get("fill")
        same = bool(logged and logged.get("short_expiry") == src["short_expiry"] and abs(float(logged.get("short_strike") or 0) - K) < 1e-6
                    and logged.get("spot"))
        if fill and same:
            collected, basis = fill - max(float(logged["spot"]) - K, 0.0), f"fill − intrinsic at the {logged['date']} card close"
        elif fill:
            collected, basis = fill - max(spot - K, 0.0), "approx: fill − intrinsic now (fill-day close not available)"
        else:
            collected, basis = None, "fill price not in the positions data"
        if collected is not None and collected <= 0:
            collected, basis = None, basis + " (not positive: monitor unavailable)"
        source = "Position"
    else:
        collected, source, basis = src.get("collected"), "Logged", "short extrinsic at the logged card"
    mon = OB.tv_monitor(spot, K, mid, collected, dte, settings)
    # v2.5.1: a logged pullback entry is judged by the trend exits; a real position with no logged entry gets the range exits
    entry_kind = "pullback" if str(src.get("entry") or (logged or {}).get("entry") or "") in ("pullback",) else "range"
    return {"source": source, "basis": basis, "logged": src.get("date") or (logged or {}).get("date"),
            "short": f"-1 {src['short_expiry']} {K:g}C",
            "leaps": f"+1 {src['leaps_expiry']} {float(src['leaps_strike']):g}C" if src.get("leaps_expiry") and src.get("leaps_strike") else "",
            "monitor": mon, "exit_flags": OB.itm_exit_flags(cs, settings, entry_kind), "so_far": OB.itm_so_far(cs),
            "so_far_break": OB.so_far_break(cs, settings)}


# from: pv scanner/options_pipeline.py:266
def build_row(cs, chain, iv, prop, pos: dict, manual: list[str], watch: dict | None = None, bars_at: float | None = None) -> dict:
    entry = pos["agg"].get(cs.ticker)
    return {
        "bars_at": bars_at,
        "cs": cs.to_dict(), "iv": iv, "chain": {k2: chain.get(k2) for k2 in ("source", "spot", "atm_iv", "atm_iv_stale", "earnings",
                                                                             "earnings_unknown", "notes", "after_hours",
                                                                             "stale_share", "fetched", "fetched_at", "mdt", "term", "dividend")},
        "expiries": {e: v["dte"] for e, v in chain["expiries"].items()},
        "top": [s.to_dict() for s in prop["top"]], "skipped": prop["skipped"], "plan": prop["plan"],
        "no_trade": prop.get("no_trade"),
        "held": POS.badge(entry), "held_public": POS.badge(entry, public=True),
        "held_detail": entry["legs"] if entry else [], "held_structures": entry["structures"] if entry else [],
        "manual": cs.ticker in manual, "income_watch": watch,
    }


STATUS_RANK = {"PASS": 0, "CHECK": 1, "FAIL": 2}


# from: pv scanner/options_pipeline.py:284
def row_status(row: dict) -> str:
    """The best card's liquidity status, or 'none' when no structure was built."""
    return row["top"][0]["liquidity"] if row.get("top") else "none"


# from: pv scanner/options_pipeline.py:289
def sort_by_status(rows: list[dict]) -> list[dict]:
    """v2.4.4: PASS first, then CHECK, FAIL, and rows without a structure last; the existing order is kept inside each group."""
    return sorted(rows, key=lambda r: STATUS_RANK.get(row_status(r), 3))


# from: pv scanner/options_pipeline.py:294
def default_row(rows: list[dict]) -> int:
    """v2.4.4: the detail pane opens on the first PASS row, else the first CHECK, else the first row."""
    for want in ("PASS", "CHECK"):
        for i, r in enumerate(rows):
            if row_status(r) == want:
                return i
    return 0


# from: pv scanner/options_pipeline.py:303
def public_payload(result: dict | None) -> dict:
    """Privacy-safe subset for the HTML snapshot (no account IDs, no positions, no balances)."""
    if not result:
        return {}
    rows = []
    for r in result["rows"]:
        rows.append({"cs": {k: r["cs"][k] for k in ("ticker", "state", "reasons", "tier", "close", "date", "ret1", "hv20", "hv60",
                                                    "support", "pv_badge", "pv_tone", "also")},
                     "iv": r["iv"], "chain": {k: r["chain"].get(k) for k in ("source", "spot", "atm_iv", "earnings", "earnings_unknown",
                                                                            "notes", "fetched")},
                     "top": r["top"], "skipped": r["skipped"], "plan": r["plan"], "held": r["held_public"],
                     "no_trade": r.get("no_trade")})
    hedges = [{"cs": {k: h["cs"][k] for k in ("ticker", "close", "ret1", "tier")}, "reasons": h.get("hedge_reasons", []),
               "iv": h["iv"], "top": h["top"], "no_trade": h.get("no_trade"),
               "chain": {k: h["chain"].get(k) for k in ("source", "spot", "fetched")}} for h in result.get("hedges", [])]
    pv = POS.public_view(result["positions"]["agg"])
    return {"at": result["at"], "account": result["account"], "rows": rows, "hedges": hedges, "state_counts": result["state_counts"],
            "n_screened": result["n_screened"], "data_source": result["data_source"],
            "held": pv, "positions_note": f"Positions source: {result['positions']['source']}"
            + (f", saved {result['positions']['saved_at']}" if result["positions"].get("saved_at") else "")}


# ---------------------------------------------------------------- v2.4.5: multi-ticker Quick check

import re as _re

_TICK = _re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


# from: pv scanner/options_pipeline.py:332
def parse_tickers(text, max_n: int = 5) -> tuple[list[str], list[str]]:
    """'nvda, msft spy' -> (['NVDA', 'MSFT', 'SPY'], problems). Comma / space / semicolon separated, de-duplicated,
    at most `max_n` names; anything that does not look like a US ticker is reported, not guessed."""
    if isinstance(text, (list, tuple)):
        text = " ".join(text)
    parts = [p.strip().upper().lstrip("$") for p in _re.split(r"[\s,;]+", str(text or "")) if p.strip()]
    out, bad = [], []
    for p in parts:
        if not _TICK.match(p):
            bad.append(f"'{p}' is not a ticker")
        elif p not in out:
            out.append(p)
    if len(out) > max_n:
        bad.append(f"{len(out)} tickers: the quick check takes at most {max_n} ({', '.join(out[max_n:])} left out)")
        out = out[:max_n]
    return out, bad


# from: pv scanner/options_pipeline.py:350
def _quick_bars(tickers: list[str], settings: dict, mode: str, tws=None):
    from .data import load_universe
    load = {INDEX_BARS.get(t, t): t for t in tickers}
    res = load_universe(settings, list(load) + ["SPY"], mode=mode, tws=tws)
    frames = {load.get(k, k): v for k, v in _timed(settings, res).items()}
    return frames, res


# from: pv scanner/options_pipeline.py:358
def quick_check(bundle: dict, settings: dict, tickers, account: str = "MGN", tws=None, demo: bool = False,
                loaders: dict | None = None, positions: dict | None = None, bars_loader=None, on_status=None,
                caps_fetcher=None, max_n: int = 5) -> dict:
    """v2.4.5: the full structurer for 1-5 named tickers only. Fresh daily bars (TWS read-only, else Yahoo; cached),
    chart state + ADX / ATR% / volume, the PV call on those bars, IV / HV and regime, earnings, ex-dividend, the chain,
    then every structure card through the same gates as the full run. No universe-wide work. The shared busy flag
    pauses the background IV sweep meanwhile. on_status(ticker, state, secs, note) is called from this thread only
    (safe for Streamlit). Look-only."""
    from .iv_auto import options_run
    with options_run():
        return _quick(bundle, settings, tickers, account, tws, demo, loaders, positions, bars_loader, on_status, caps_fetcher, max_n)


# from: pv scanner/options_pipeline.py:371
def _quick(bundle, settings, tickers, account, tws, demo, loaders, positions, bars_loader, on_status, caps_fetcher, max_n):
    from .engine import analyse, evaluate, evidence_map
    from .sizing import assign_sizes, refresh_caps
    from .universe import is_index_like
    t0 = time.time()
    say = on_status or (lambda *a: None)
    names, problems = parse_tickers(tickers, max_n)
    errors = list(problems)
    timings = {}
    if tws is None and not demo and bundle.get("res") is not None and getattr(bundle["res"], "tws_port", None):
        tws = bundle["res"].tws_port
    pos = positions if positions is not None else POS.load(settings)
    for t in names:
        say(t, "bars", 0.0, "")
    # 1) fresh bars for just these names (+ SPY for relative strength)
    tb = time.time()
    if demo:
        frames = {t: bundle["analysed"][t][0] for t in names + ["SPY"] if t in (bundle.get("analysed") or {})}
        src = "DEMO"
    else:
        try:
            frames, res = (bars_loader or _quick_bars)(names, settings, bundle.get("mode", "auto"), tws)
            src = getattr(res, "primary", "") if res is not None else ""
        except Exception as e:
            frames, src = {}, ""
            errors.append(f"bars: {type(e).__name__}: {e}")
    timings["bars"] = round(time.time() - tb, 2)
    # 2) sizes (cached market caps) and the PV call on the fresh bars
    stocks = [t for t in names if t in frames and not is_index_like(t, settings)]
    try:
        caps = {} if demo else refresh_caps(settings, stocks, fetcher=caps_fetcher)
    except Exception:
        caps = {}
    sizes = {**(bundle.get("sizes") or {}), **assign_sizes(settings, {t: frames[t] for t in names if t in frames}, caps or {})}
    spy = frames.get("SPY")
    spy_close = spy["Close"] if spy is not None and "Close" in spy else None
    evmap = evidence_map(bundle.get("evidence"))
    vix = ((bundle.get("regime") or {}).get("vix") or {}).get("level")
    states = []
    for t in names:
        f = frames.get(t)
        if f is None or len(f) < 60:
            errors.append(f"{t}: no daily bars" + ("" if f is None else f" (only {len(f)})"))
            say(t, "error", 0.0, "no bars")
            continue
        pick = None
        try:
            fa, pa = analyse(f, spy_close, settings)
            pk = evaluate(t, fa, pa, settings, -1, size=sizes.get(t), evmap=evmap, index_like=is_index_like(t, settings),
                          source=src)
            pick = pk.__dict__.copy()
        except Exception:
            pick = None
        cs = OS.classify(t, f, settings, sizes.get(t), vix, pick, vol_scaled=bool(demo and bundle.get("projected")))
        if cs is None:
            errors.append(f"{t}: could not classify the chart")
            say(t, "error", 0.0, "chart")
            continue
        states.append(cs)
    # 3) chains + cards: TWS serves one chain at a time (one read-only client ID); Yahoo runs the names in parallel
    workers = 1 if (tws and not demo) else min(max_n, max(1, len(states)))
    rows = []

    def timed(cs):
        a = time.time()
        out = price_one(cs, settings, account, tws=tws, demo=demo, loaders=loaders, positions=pos)
        return out, round(time.time() - a, 2)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {}
        for cs in states:
            say(cs.ticker, "running", 0.0, "")
            futs[ex.submit(timed, cs)] = cs
        for fu in concurrent.futures.as_completed(futs):
            cs = futs[fu]
            try:
                (cs, chain, iv, prop, watch), secs = fu.result()
            except Exception as e:
                errors.append(f"{cs.ticker}: {type(e).__name__}: {e}")
                say(cs.ticker, "error", 0.0, type(e).__name__)
                continue
            timings[cs.ticker] = secs
            row = build_row(cs, chain, iv, prop, pos, names, watch, frames[cs.ticker].attrs.get("bars_at"))
            rows.append(row)
            say(cs.ticker, "done", secs, row_status(row))
    order = {t: i for i, t in enumerate(names)}
    rows.sort(key=lambda r: order.get(r["cs"]["ticker"], 99))
    rows = sort_by_status(rows)
    result = {"at": both_zones(), "account": account.upper(), "secs": round(time.time() - t0, 1), "rows": rows, "hedges": [],
              "errors": errors, "timings": timings, "tickers": names, "quick": True, "positions": pos, "demo": demo,
              "data_source": "TWS (OPRA)" if tws and not demo else ("DEMO" if demo else "Yahoo"), "bars_source": src,
              "n_screened": len(states), "state_counts": dict(Counter(s.state for s in states)), "states": [s.to_dict() for s in states]}
    if not demo and (settings.get("options") or {}).get("journal", True):
        try:
            rec = (loaders or {}).get("journal")
            result["journal"] = rec(settings, result, [], {}) if rec else None
        except Exception as e:
            result["journal"] = {"error": f"{type(e).__name__}: {e}"}
    return result
