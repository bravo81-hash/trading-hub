"""One scan, shared by the Streamlit app, the CLI and the HTML snapshot.

Load bars (TWS read-only -> Yahoo -> cache), size by market cap, project
today's partial volume, run the engine, the regime banner and the evidence.
Look-only. Research/education only.
"""

from __future__ import annotations

import time

import pandas as pd

from . import evidence as EV
from .data import FetchResult, load_universe
from .engine import scan
from .regime import regime_summary
from .sizing import assign_sizes, refresh_caps
from .timeutil import both_zones, is_session_open, now_et, session_fraction
from .universe import TickerMeta, build_universe, is_index_like


# from: pv scanner/pipeline.py:23
def run(settings: dict, mode: str = "auto", lists: list[str] | None = None, use_defaults: bool = True,
        pasted: list[str] | None = None, extra_text: dict | None = None, force: bool = False,
        progress=None, frames_override: dict | None = None, caps_fetcher=None,
        refresh_evidence: bool = False, demo: bool = False, asof: str | None = None,
        journal=None, evidence_path=None, r2000: bool = False, tws=None) -> dict:
    """asof='YYYY-MM-DD' replays the scan as of that day's close (bars after it are dropped).
    journal: optional callable(settings, picks, frames, analysed) -> dict that records the scan (PV's paper log, G10a,
    is C7 Review's; nothing is recorded here unless a recorder is passed). `tws` is the shared data.TwsReader."""
    t0 = time.time()
    meta = build_universe(settings, use_defaults, lists or [], extra_text, pasted)
    r2000_info = None
    if r2000:                       # v2.2.1: liquid Russell 2000 slice (weekly cache, never blocks the scan)
        from . import russell
        sl, r2000_info = russell.load_slice(settings, offline=demo or frames_override is not None, progress=progress)
        for t in sl["tickers"]:
            m = meta.setdefault(t, TickerMeta(t, sl["tv"].get(t, t)))
            if russell.LIST_NAME not in m.lists:
                m.lists.append(russell.LIST_NAME)
    regime_names = list(settings.get("regime", {}).get("indexes", ["SPY", "QQQ", "IWM"]))
    regime_names += list(settings.get("universe", {}).get("etf", []))
    names = list(dict.fromkeys(list(meta) + regime_names + [settings.get("regime", {}).get("vix", "^VIX")]))
    if frames_override is not None:
        res = FetchResult(frames={t: df for t, df in frames_override.items() if t in names or t.startswith("^")},
                          primary="DEMO (synthetic)" if demo else "Provided")
        res.source_by_ticker = {t: ("DEMO" if demo else "Provided") for t in res.frames}
        if demo:
            res.notes.append("PVS_DEMO=1: synthetic bars for testing, not market data.")
    else:
        res = load_universe(settings, names, mode=mode, force=force, progress=progress, tws=tws)
    from .data import SOURCES, fetch_marks
    marks = {} if frames_override is not None else {src: fetch_marks(settings, src) for src in SOURCES}
    cache_of = {"TWS": "tws", "Yahoo": "yfinance", "Stooq": "stooq"}
    bar_marks = {t: marks[c][t] for t, label in res.source_by_ticker.items() if (c := cache_of.get(label.split()[0])) in marks and t in marks[c]}
    if asof:
        cut = pd.Timestamp(asof)
        res.frames = {t: df.loc[:cut] for t, df in res.frames.items() if len(df.loc[:cut])}
        res.notes.append(f"As-of replay: bars up to the close of {cut:%a %d %b %Y} only.")
    stocks = [t for t in res.frames if not t.startswith("^") and not is_index_like(t, settings)]
    if demo or frames_override is not None:
        caps = {}
    else:
        caps = refresh_caps(settings, stocks, fetcher=caps_fetcher, progress=progress)
    sizes = assign_sizes(settings, {t: df for t, df in res.frames.items() if not t.startswith("^")}, caps)

    scale, projected = {}, False
    if not asof and is_session_open() and settings.get("rules", {}).get("project_intraday_volume", True):
        today = pd.Timestamp(now_et().date())
        frac = session_fraction()
        scale = {t: 1 / frac for t, df in res.frames.items() if len(df) and df.index[-1] == today}
        projected = bool(scale)

    ev = EV.load(evidence_path)
    picks, analysed = scan(res.frames, settings, meta, sizes, res.source_by_ticker, scale, ev)
    ecfg = settings.get("evidence", {}) or {}
    ev_list = EV.build(analysed, sizes, int(ecfg.get("dedupe_days", 10)), int(ecfg.get("horizon_days", 20)),
                       label="this scan's list")
    if refresh_evidence or ev is None:
        from .backtest import walk_forward
        spy = res.frames.get("SPY")
        oos = walk_forward(analysed, sizes, settings, index_like=lambda t: is_index_like(t, settings),
                           min_years=int(ecfg.get("walk_forward_min_years", 3)),
                           horizon=int(ecfg.get("horizon_days", 20)), dedupe=int(ecfg.get("dedupe_days", 10)),
                           progress=progress, spy=spy["Close"] if spy is not None else None)
        ev_list["oos"] = oos
        if not demo and not asof:
            EV.save(ev_list, evidence_path)
        ev = ev_list
        picks, analysed = scan(res.frames, settings, meta, sizes, res.source_by_ticker, scale, ev)
    reg = regime_summary(res.frames, settings, stocks)
    last_bar = max((df.index[-1] for t, df in res.frames.items() if len(df) and not t.startswith("^")), default=None)
    jinfo = None
    if callable(journal) and not (demo or asof or frames_override is not None):
        try:
            jinfo = journal(settings, picks, res.frames, analysed)
        except Exception as e:          # never let the log break a scan
            jinfo = {"error": str(e)}
    return {
        "journal": jinfo, "asof": asof,
        "res": res, "picks": picks, "analysed": analysed, "regime": reg, "meta": meta, "sizes": sizes,
        "evidence": ev, "evidence_list": ev_list, "secs": time.time() - t0, "at": both_zones(),
        "projected": projected, "fetched_at": t0, "bar_marks": bar_marks, "last_bar": last_bar, "mode": mode, "lists": lists or [],
        "use_defaults": use_defaults, "r2000": r2000_info, "caps_known": sum(1 for s in sizes.values() if s["src"] == "market cap"),
    }


# from: pv scanner/pipeline.py:106
def replay_pick(bundle: dict, settings: dict, ticker: str, back: int):
    """The call for `ticker` as it would have been `back` bars ago. Uses only bars up to
    that day (every feature is causal; tested), with RS percentile ranked on that day."""
    from .engine import evaluate, evidence_map, rs_percentiles

    f, p = bundle["analysed"][ticker]
    i = len(f) - 1 - int(back)
    if i < 0:
        return None
    d = f.index[i]
    names = [t for t in bundle["analysed"] if not is_index_like(t, settings)]
    rp = rs_percentiles(bundle["analysed"], names, d).get(ticker) if back else None
    if not back:
        row = bundle["picks"][bundle["picks"]["ticker"] == ticker]
        rp = row["rs_pct"].iloc[0] if len(row) else None
    m = bundle["meta"].get(ticker)
    return evaluate(ticker, f.iloc[:i + 1], p.iloc[:i + 1], settings, -1, size=bundle["sizes"].get(ticker),
                    evmap=evidence_map(bundle["evidence"]), rs_pct=None if rp is None or pd.isna(rp) else float(rp),
                    index_like=is_index_like(ticker, settings), source=bundle["res"].source_by_ticker.get(ticker, ""),
                    tv_symbol=getattr(m, "tv_symbol", ticker) if m else ticker)
