"""Glue between the ported PV engines and the Stocks API (no HTTP here).

Holds the last scan bundle / structurer result in memory (`state.extras["stocks"]`), turns them into
JSON-safe dicts, and reports freshness. Everything heavy runs on a worker thread (see api/stocks.py).
"""
from __future__ import annotations

import dataclasses
import json
import math
import weakref
from datetime import date, datetime

import numpy as np
import pandas as pd

from trading_hub.core import clock, freshness

from . import evidence as EV
from . import held as HELD
from . import iv_auto as IVA
from . import options_data as OD
from . import options_pipeline as OP
from . import options_screen as OS
from . import options_structures as OB
from . import pipeline, russell, universe
from . import settings as SET
from .paths import parse_pasted

freshness.register("stocks_bars", "Stock bars (TWS / Yahoo)", 24 * 60)
freshness.register("yahoo_chains", "Option chains (TWS / Yahoo)", 60)
freshness.register("iv_sweep", "Stock IV sweep (Yahoo)", 24 * 60, market_hours_only=False)

SCAN_LISTS = ("long", "bear", "dc", "wash", "wk", "all")  # G16 list selector


def jsonable(x):
    """DataFrames, numpy, dataclasses, Timestamps -> plain JSON. NaN/inf -> None (missing stays missing)."""
    if x is None or isinstance(x, (str, bool)):
        return x
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return None if not math.isfinite(float(x)) else float(x)
    if isinstance(x, pd.DataFrame):
        return [jsonable(r) for r in x.to_dict("records")]
    if isinstance(x, pd.Series):
        return jsonable(x.to_dict())
    if isinstance(x, (pd.Timestamp, datetime, date)):
        return x.isoformat()
    if isinstance(x, np.ndarray):
        return [jsonable(v) for v in x.tolist()]
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return jsonable(dataclasses.asdict(x))
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [jsonable(v) for v in x]
    if x is pd.NaT:
        return None
    return str(x)


def settings_for(app_settings: dict) -> dict:
    return SET.load(app_settings)


def held_positions(S: dict, positions_result: dict | None) -> dict:
    return HELD.load(S, positions_result)


# ---------------------------------------------------------------- G2 universes, G13 inputs

def universes(S: dict, pos: dict) -> dict:
    wl = universe.builtin_watchlists()
    held = sorted(pos.get("agg") or {})
    sl = russell.cached_slice(S) or russell.load_seed_slice()
    opt = universe.options_universe(S, held=held)
    return {
        "watchlists": {name: len(universe.parse_watchlist(text)) for name, text in wl.items()},
        "my_positions": {"tickers": held, "status": pos.get("status"), "note": pos.get("note")},
        "default_lists": S.get("default_lists") or [],
        "yaml_default": {g: len(v) for g, v in (S.get("universe") or {}).items()},
        "r2000": {"n": len(sl.get("tickers") or []), "built": sl.get("built"), "as_of": sl.get("as_of")},
        "options_universe": {"n": len(opt), "lists": S.get("options", {}).get("universe_lists"),
                             "etfs": S.get("options", {}).get("universe_etfs")},
        "data_modes": ["auto", "tws", "free"],
        "scan_lists": list(SCAN_LISTS),
    }


def run_scan(S: dict, pos: dict, params: dict, tws=None, fresh=None, frames_override=None, journal=None,
             progress=None) -> dict:
    """G1/G13: one PV scan. params: mode, lists, use_defaults, pasted (text), extra_text ({name: TradingView export}),
    force, r2000, asof, refresh_evidence, demo. `journal` is C7's PV paper log (G10a); the pipeline skips it for demo,
    as-of replays and overridden frames."""
    lists = list(params.get("lists") or [])
    extra = dict(params.get("extra_text") or {})
    held = sorted(pos.get("agg") or {})
    if universe.MY_POSITIONS in lists:
        extra.setdefault(universe.MY_POSITIONS, ",".join(held))
    demo = bool(params.get("demo"))
    pasted = parse_pasted(params.get("pasted") or "")
    use_defaults = bool(params.get("use_defaults", True))
    if demo and frames_override is None:
        from .demo import DEMO_NAMES, demo_showcase
        frames_override = demo_showcase(pasted + held)
        pasted, use_defaults = list(dict.fromkeys(pasted + DEMO_NAMES)), False   # a fixed synthetic universe, never the live lists
    try:
        b = pipeline.run(S, params.get("mode") or "auto", lists, use_defaults,
                         pasted, extra, bool(params.get("force")),
                         frames_override=frames_override, demo=demo, asof=params.get("asof") or None,
                         refresh_evidence=bool(params.get("refresh_evidence")), r2000=bool(params.get("r2000")),
                         tws=tws, journal=journal, progress=progress)
    except Exception as e:
        if fresh is not None:
            fresh.failed("stocks_bars", f"{type(e).__name__}: {e}")
        raise
    if fresh is not None and not demo:
        if b["res"].frames:
            fresh.ok("stocks_bars", b["res"].primary)
        else:
            fresh.failed("stocks_bars", "; ".join(b["res"].notes) or "no bars")
    return b


def _spark(entry, n: int = 60) -> list[float]:
    try:
        closes = entry[0]["Close"].dropna().tail(n)
        return [round(float(x), 4) for x in closes]
    except Exception:  # noqa: BLE001  a missing sparkline is shown as missing, never as flat
        return []


def old_charts(b: dict | None) -> dict | None:
    """How many names of a scan stand on a chart older than its newest one, and what went wrong with the download (BUG-214). The scan's own age says nothing of them."""
    last, frames = (b or {}).get("last_bar"), getattr((b or {}).get("res"), "frames", None) or {}
    if last is None or b.get("demo") or str(last) == "NaT":
        return None
    days = [df.index[-1] for t, df in frames.items() if len(df) and not t.startswith("^")]
    n = sum(1 for d in days if d < last)
    return {"n": n, "of": len(days), "why": " ".join(b["res"].notes or [])} if n else None


def scan_summary(b: dict | None, pos: dict | None = None) -> dict:
    if not b:
        return {"status": "missing", "note": "No scan yet: press Find ideas on Ideas → Stocks."}
    res = b["res"]
    picks = b["picks"]
    agg = (pos or {}).get("agg") or {}
    rows = jsonable(picks) if picks is not None else []
    analysed = b.get("analysed") or {}
    for r in rows:
        e = agg.get(r.get("ticker"))
        r["held"] = HELD.badge(e) if e else ("" if (pos or {}).get("status") == "ok" else None)
        r["spark"] = _spark(analysed.get(r.get("ticker")))   # last 60 daily closes for the table sparkline
    return {"status": "ok", "at": b["at"], "asof": b.get("asof"), "mode": b.get("mode"), "lists": b.get("lists"),
            "primary": res.primary, "sources_used": res.sources_used, "notes": res.notes, "missing": res.missing,
            "projected": b.get("projected"), "last_bar": jsonable(b.get("last_bar")), "secs": round(b["secs"], 1),
            "regime": jsonable(b.get("regime")), "r2000": jsonable(b.get("r2000")), "caps_known": b.get("caps_known"),
            "n_tickers": len(b.get("meta") or {}), "picks": rows,
            "evidence": {"label": (b.get("evidence") or {}).get("label"),
                         "generated": (b.get("evidence") or {}).get("generated")}}


def replay(b: dict, S: dict, ticker: str, back: int) -> dict:
    """G4: the call for `ticker` as of `back` bars ago (causal), plus the bars for the chart."""
    t = ticker.upper()
    if t not in (b.get("analysed") or {}):
        return {"status": "missing", "ticker": t, "note": f"{t} is not in the last scan."}
    pick = pipeline.replay_pick(b, S, t, int(back))
    f, _p = b["analysed"][t]
    i = len(f) - 1 - int(back)
    bars = f.iloc[max(0, i - 130):i + 1][["Open", "High", "Low", "Close", "Volume"]].reset_index()
    bars.columns = ["date", "open", "high", "low", "close", "volume"]
    out_bars = jsonable(bars)
    live = (b.get("live_bars") or {}).get(t) if int(back) == 0 else None
    last_day = str(out_bars[-1]["date"])[:10] if out_bars else None
    if live and last_day and str(live["date"])[:10] > last_day:   # 11 Dec: TWS's newer bar, drawn after the scan's
        out_bars.append({**live, "live": True})
    return {"status": "ok" if pick is not None else "missing", "ticker": t, "back": int(back),
            "pick": jsonable(pick), "bars": out_bars, "scan_last_bar": last_day}


def latest_bar_view(scan_last: str | None, bar: dict | None, pick: dict | None, now=None) -> dict:
    """11 Dec 2026 (ASO drawer): the scan's newest candle against the last finished session, and TWS's latest bar
    against the call's invalidation. On 10 Dec ASO's drawer said "today" on the 9 Dec close while ASO had already
    closed at 59.40, below its 59.89 invalidation."""
    from trading_hub.core import calendar as nyse
    from trading_hub.core import clock
    last_session = nyse.last_completed_session(clock.now_et(now)).isoformat()
    behind = clock.sessions_behind(scan_last, now) if scan_last else None
    latest, forming = clock.latest_bar_date(now)
    newer = bool(bar and scan_last and str(bar["date"])[:10] > str(scan_last)[:10])
    inv = (pick or {}).get("invalidation_level")
    side = str((pick or {}).get("side") or "").upper()
    close = (bar or {}).get("close")
    beyond = None
    if bar and inv is not None and close is not None:
        beyond = bool(close < inv) if side == "LONG" else bool(close > inv) if side in ("BEAR", "SHORT") else None
    bar_day = str(bar["date"])[:10] if bar else None
    return {"scan_last_bar": scan_last, "last_session": last_session, "sessions_behind": behind,
            "stale": bool(behind and behind > 0), "bar": bar, "newer": newer,
            "forming": bool(bar_day and bar_day == latest.isoformat() and forming),
            "invalidation": inv, "side": side or None, "beyond": beyond}


def evidence_table(b: dict | None) -> dict:
    """G3: walk-forward evidence per setup x size (the scan's list, else the saved / shipped evidence)."""
    ev = (b or {}).get("evidence") or EV.load()
    if not ev:
        return {"status": "missing", "rows": []}
    return {"status": "ok", "label": ev.get("label"), "generated": ev.get("generated"), "caveat": ev.get("caveat"),
            "n_tickers": ev.get("n_tickers"), "rows": jsonable(EV.table(ev)),
            "evidence_list": jsonable(EV.table((b or {}).get("evidence_list"))) if b else []}


# ---------------------------------------------------------------- G5-G9 Options Structurer

def run_structurer(b: dict, S: dict, pos: dict, params: dict, tws=None, fresh=None, progress=None) -> dict:
    tickers = list(params.get("tickers") or [])
    if not tickers:      # G9: always price held names so the roll monitor is populated, even when they are not finalists
        tickers = sorted((pos or {}).get("agg") or {})
    out = OP.run(b, S, (params.get("account") or "MGN").upper(), tickers=tickers or None,
                 allowed_states=params.get("allowed_states") or None, hide_held=bool(params.get("hide_held")),
                 demo=bool(params.get("demo")), tws=tws, positions=pos, progress=progress)
    out["shapes"] = OB.SHAPES
    if fresh is not None and not out.get("demo"):
        if out["rows"] or not out["errors"]:
            fresh.ok("yahoo_chains", out.get("data_source"))
        else:
            fresh.failed("yahoo_chains", "; ".join(out["errors"])[:300])
    return out


def refresh_held(box: dict, S: dict, pos: dict, account: str, tws=None, fresh=None) -> dict:
    """8 Dec 2026: re-read the option chains of held names only (a few minutes, not the 18-minute Find ideas) and
    put the fresh rows into the last structurer run, so Held & rolls and the Chains chip are current in the session.
    Rows of names not held are kept as they were. Returns {n, errors}, or {skipped} when nothing is held."""
    held = sorted((pos or {}).get("agg") or {})
    if not held:
        return {"skipped": "no held stock positions"}
    out = OP.quick_check(box.get("scan") or {}, S, held, account.upper(), tws=tws, positions=pos, max_n=len(held))
    got = {r["cs"]["ticker"] for r in out["rows"]}
    at = clock.now_et().isoformat(timespec="seconds")
    prev = box.get("structurer")
    if prev and not prev.get("demo"):
        rows = [r for r in prev.get("rows") or [] if r["cs"]["ticker"] not in got] + out["rows"]
        prev.update(rows=OP.sort_by_status(rows), positions=pos, held_at=at, at=out["at"])
    else:
        out.update(at_iso=None, held_at=at, shapes=OB.SHAPES)
        box["structurer"] = out
    if fresh is not None:
        if out["rows"]:
            fresh.ok("yahoo_chains", out.get("data_source"))
        else:
            fresh.failed("yahoo_chains", "; ".join(out["errors"])[:300] or "no held chains read")
    return {"n": len(out["rows"]), "of": len(held), "errors": out["errors"]}


def run_quick(b: dict, S: dict, pos: dict, tickers_text: str, account: str, tws=None, demo: bool = False) -> dict:
    """G7a: quick check of 1-5 tickers."""
    tickers, bad = OP.parse_tickers(tickers_text, int((S.get("options") or {}).get("quick_max", 5)))
    if not tickers:
        return {"status": "missing", "rows": [], "rejected": bad, "rejected_text": rejected_text(bad), "note": "Enter 1-5 tickers."}
    out = OP.quick_check(b, S, tickers, account.upper(), tws=tws, demo=demo, positions=pos)
    out["rejected"] = bad
    out["rejected_text"] = rejected_text(bad)
    return out


def rejected_text(bad) -> list[str]:
    """13 Dec (sync audit #13): rejected tickers as readable lines ('XYZ: not a ticker'), whatever shape parse_tickers gave."""
    if not bad:
        return []
    if isinstance(bad, dict):
        return [f"{k}: {v}" if v else str(k) for k, v in bad.items()]
    out = []
    for x in bad if isinstance(bad, (list, tuple)) else [bad]:
        if isinstance(x, (list, tuple)) and len(x) == 2:
            out.append(f"{x[0]}: {x[1]}")
        elif isinstance(x, dict):
            out.append(": ".join(str(v) for v in x.values() if v))
        else:
            out.append(str(x))
    return out


def structurer_view(out: dict | None, S: dict | None = None, scan: dict | None = None) -> dict:
    if not out:
        return {"status": "missing", "note": "No structures built yet: press Find ideas on Ideas → Stocks."}
    keep = {k: v for k, v in out.items() if k not in ("positions",)}
    from . import ideas
    if S is not None:       # payoff curve per card, so the UI can draw it (at the first expiry; later legs use Black-Scholes)
        rows = []
        for r in out.get("rows") or []:
            top = []
            for st in r.get("top") or []:
                try:
                    xs, ys = OB.payoff_curve(st, S)
                    st = {**st, "payoff": {"x": xs, "y": ys}}
                except Exception:  # noqa: BLE001
                    st = {**st, "payoff": None}
                top.append(st)
            rows.append({**r, "top": top, "close_kind": ideas.price_kind(scan, out, r), **ideas.spot_of(r)})
        keep["rows"] = rows
    keep["positions_source"] = (out.get("positions") or {}).get("source")
    return {"status": "ok", **jsonable(keep)}


def hedge_view(out: dict | None) -> dict:
    """G7b: index-ETF hedge panel."""
    if not out:
        return {"status": "missing", "rows": []}
    return {"status": "ok", "at": out.get("at"), "rows": jsonable(out.get("hedges") or [])}


def roll_view(out: dict | None) -> dict:
    """G9: time value left on held ITM-diagonal short calls (HOLD / ROLL SOON / ROLL NOW)."""
    if not out:
        return {"status": "missing", "rows": []}
    rows = []
    for r in out.get("rows") or []:
        w = r.get("watch") or r.get("income_watch")
        if w:
            rows.append({"ticker": r["cs"]["ticker"], **jsonable(w)})
    return {"status": "ok", "at": out.get("at"), "rows": rows}


_CHARTS: dict = {"key": None, "rows": None}


def _charts(b: dict, S: dict) -> list:
    """Every chart state of one scan, worked out once (about 6 s for 2,000 names) until the scan or the settings change."""
    res = b.get("res")
    cfg = json.dumps(S, sort_keys=True, default=str)
    k = _CHARTS["key"]
    if res is None or k is None or k[0]() is not res or k[1] != cfg:
        rows = OS.screen(b, S)
        if res is None:
            return rows
        _CHARTS.update(key=(weakref.ref(res), cfg), rows=rows)
    return _CHARTS["rows"]


def diagonal_finder(b: dict | None, S: dict, only6: bool = False) -> dict:
    """G7d: 7-point LEAPS checklist + trade plan per chart (bars only, no chain); 'only 6+ of 7' filter (G16)."""
    if not b:
        return {"status": "missing", "rows": []}
    rows = []
    for cs in _charts(b, S):
        ck = OB.diag_checklist(cs, S)
        if only6 and (ck.get("passed") or 0) < 6:
            continue
        rows.append({"ticker": cs.ticker, "state": cs.state, "checklist": jsonable(ck),
                     "plan": jsonable(OB.diag_plan(cs, S)) if ck.get("ready") else None})
    rows.sort(key=lambda r: (-(r["checklist"].get("passed") or 0), r["ticker"]))
    return {"status": "ok", "rows": rows, "only6": only6}


# ---------------------------------------------------------------- G8 earnings / ex-div, E5 IV

def events(S: dict, tickers: list[str], earnings=None, dividend=None) -> dict:
    """G8: next earnings (Yahoo calendar, ET date) and ex-dividend per ticker. Unknown stays None (shown as —)."""
    out = []
    for t in tickers[:40]:
        ch = OD.fill_earnings({"ticker": t, "notes": []}, t, S, earnings)
        try:
            dv = (dividend or OD.yahoo_dividend)(t, S)
        except Exception as e:  # noqa: BLE001  reported, not hidden
            dv = {"ex_div": None, "status": "failed", "src": f"{type(e).__name__}: {e}"}
        out.append({"ticker": t, "earnings": ch.get("earnings"), "earnings_unknown": ch.get("earnings_unknown"),
                    "ex_div": dv.get("ex_div"), "dividend": jsonable(dv)})
    return {"status": "ok", "rows": out, "note": OD.FDA_NOTE}


def iv_view(S: dict, b: dict | None, ticker: str | None = None) -> dict:
    """E5: sweep status (10:00-16:00 ET daily) and, for one ticker, its IV history and regime."""
    st = IVA.status(S, b)
    out = {"status": "ok", "sweep": jsonable(st), "window": IVA.window_text(S)}
    if ticker:
        t = ticker.upper()
        hist = OD.iv_series(S, t)
        out["ticker"] = {"ticker": t, "n": len(hist), "history": hist[-260:], "asof": OD.iv_last_date(S, t),
                         "regime": jsonable(OD.iv_regime(hist[-1] if hist else None, None, hist[:-1], S))}
    return out


# ------------------------------------------------------------------ 5 Dec: ideas survive a hub restart
def last_path():
    from .paths import data_dir
    return data_dir() / "last_ideas.pkl"


def save_last(box: dict, path=None) -> bool:
    """Keep the last live scan + structures on disk so a hub restart does not empty the Ideas tab.
    The TWS reader is dropped (it belongs to the running hub). Never raises: a failure only means no copy."""
    import copy
    import pickle

    b, out = box.get("scan"), box.get("structurer")
    if not b or not out or b.get("demo") or out.get("demo"):
        return False
    try:
        b = dict(b)
        if b.get("res") is not None:
            b["res"] = copy.copy(b["res"])
            b["res"].tws_port = None
        out = {k: v for k, v in out.items() if k != "tws"}
        p = path or last_path()
        tmp = p.with_suffix(".tmp")
        with open(tmp, "wb") as fh:
            pickle.dump({"scan": b, "structurer": out}, fh, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(p)
        return True
    except Exception:  # noqa: BLE001 - the in-memory copy still works
        import logging
        logging.getLogger(__name__).exception("could not keep the last ideas on disk")
        return False


def _drop_old_shapes(out: dict | None) -> dict | None:
    """A run saved before the structures changed (options_structures.SHAPES) must not offer the removed or reshaped ones."""
    if not out or out.get("shapes") == OB.SHAPES:
        return out
    for r in out.get("rows") or []:
        top = r.get("top") or []
        if not top:
            continue
        r["top"] = [c for c in top if c.get("key") in OB.NAMES and c["key"] != "bull_put"]
        if not r["top"]:
            r["no_trade"] = "Built with the old structure rules: press Find ideas to build it again."
    out["shapes"] = OB.SHAPES
    return out


def load_last(box: dict, path=None, S: dict | None = None) -> bool:
    """Fill an empty box from the copy saved by save_last (our own file in data/stocks), or, with `S`, from the scan that came along from the other
    computer when that is newer (N22). False when there is none."""
    import pickle

    from . import carry

    if box.get("scan") or box.get("structurer"):
        return False
    p, came = path or last_path(), {}
    if S is not None and carry.load(came, S, p):
        if box.get("scan") or box.get("structurer"):        # he started a new scan meanwhile
            return False
        box.update(scan=came["scan"], structurer=_drop_old_shapes(came["structurer"]), restored=True)
        save_last(box, p)       # so the next start is quick
        return True
    if not p.exists():
        return False
    try:
        with open(p, "rb") as fh:
            d = pickle.load(fh)  # noqa: S301 - written by save_last above, never from outside
    except Exception:  # noqa: BLE001 - an unreadable copy is ignored; the next run replaces it
        import logging
        logging.getLogger(__name__).exception("could not read the last ideas")
        return False
    box["scan"], box["structurer"] = d.get("scan"), _drop_old_shapes(d.get("structurer"))
    box["restored"] = True
    return True
