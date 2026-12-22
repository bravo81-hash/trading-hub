"""A fast look at a whole watchlist from the daily bars already saved: no scan, no option chain (22 Dec 2026).

Stocks -> Ideas -> Quick screen, folded in from the old separate Stocks page. Find ideas takes many minutes because it
downloads bars and reads option chains; this answers in about a second from what is on disk, so it shows which charts are
worth a Find ideas run or a look in the drawer. It has no opinion of its own: the chart state is options_screen.classify,
the structures are the hub's router (options_structures.plan), the jade gate is the decision snapshot's, and a name that
Find ideas already judged carries that verdict. Heuristic: a first look, never a trade by itself.
"""
from __future__ import annotations

import logging

from trading_hub.core import clock
from trading_hub.stocks import options_data as OD
from trading_hub.stocks import options_screen as OS
from trading_hub.stocks import options_structures as OB

log = logging.getLogger(__name__)
DEFAULT_LISTS = ("Liquid 100", "Sector ETFs")
IV_DAYS = 253     # one year of saved IV, newest last
IV_OLD = 5        # sessions: a saved IV older than this is marked old


def watchlists() -> dict[str, list[str]]:
    from trading_hub.stocks import universe
    return {name: [y for y, _tv, _s in universe.parse_watchlist(text) if not y.startswith("^")]
            for name, text in universe.builtin_watchlists().items()}


def bars_bulk(store, symbols: list[str], tail: int = 320) -> dict:
    """Load daily bars for many symbols in a single SQLite query (avoids 100-400 per-ticker round-trips)."""
    import pandas as pd
    if not symbols:
        return {}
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


def saved_bars(store, S: dict | None, symbols: list[str], scan: dict | None = None, tail: int = 320) -> dict:
    """{symbol: daily bars} from what the hub already has, never a download: the newest of the last Find ideas scan, the
    Stocks bar cache it writes, and the market store (that order when equally new, as exits.bars_for). The market store
    alone holds only the index, sector and held names, so most of a watchlist would be missing. `attrs["before_close"]`:
    the last bar was saved while its session was still trading, so it is not that day's close (BUG-30)."""
    from trading_hub.stocks import data as D
    frames = getattr((scan or {}).get("res"), "frames", None) or {}
    marks = {src: D.fetch_marks(S, src) for src in ("tws", "yfinance")} if S is not None else {}

    def saved(sym):
        keys = list(dict.fromkeys((sym, sym.replace(".", "-"))))
        yield from ((frames.get(k), D.scan_fetched_at(scan, k)) for k in keys)
        for src in marks:
            yield from ((D.read_cache(S, src, k), D.fetched_at(S, src, k, marks[src])) for k in keys)

    def best(options):
        return D.newest_bars((df, at) for df, at in options if df is not None and len(df) >= 60)
    out = {s: df for s in symbols if (df := best(saved(s))) is not None}
    late = [s for s in symbols if s not in out or not D.is_current(out[s])]
    for s, df in bars_bulk(store, late, tail).items():
        out[s] = best([(out.get(s), 0.0 if s in out and out[s].attrs["before_close"] else None), (df, None)])
    if tail:
        for s, df in out.items():
            out[s] = df.iloc[-tail:]
            out[s].attrs["before_close"] = df.attrs["before_close"]
    return out


def update(store, S: dict, lists: list[str] | None = None, scan: dict | None = None, load=None, now=None) -> dict:
    """Free daily bars (Yahoo) for the names on these lists whose saved bars are behind: no TWS, no option chain. In market
    hours that means every name without today's forming bar; after the close also every name whose last bar was saved
    before it. `late`: names still behind afterwards."""
    from trading_hub.stocks import data as D
    every = watchlists()
    names = [n for n in (lists or DEFAULT_LISTS) if n in every]
    tickers = list(dict.fromkeys(["SPY", *(t for n in names for t in every[n])]))

    def behind(ts: list[str]) -> list[str]:
        have = saved_bars(store, S, ts, scan)
        return [t for t in ts if t not in have or not D.is_current(have[t], now)]
    late = behind(tickers)
    if not late:
        return {"status": "ok", "asked": 0, "updated": 0, "late": []}
    (load or D.load_universe)(S, [t.replace(".", "-") for t in late], mode="free")
    left = behind(late)
    return {"status": "ok", "asked": len(late), "updated": len(late) - len(left), "late": left}


def _iv_history(store) -> dict[str, list[tuple[str, float]]]:
    """ticker -> [(date, ATM IV %)], oldest first: the daily Yahoo sweep, the one series kept for every name."""
    out: dict[str, list] = {}
    for r in store.query("SELECT ticker, date, atm_iv FROM iv_hist WHERE family='Yahoo' AND atm_iv IS NOT NULL ORDER BY ticker, date"):
        out.setdefault(r["ticker"], []).append((r["date"], float(r["atm_iv"])))
    return {t: v[-IV_DAYS:] for t, v in out.items()}


def _plan(cs, regime: str, gate: dict) -> tuple[list[dict], list[str]]:
    """The hub's structures for this chart, best first, and the ones a VIX gate takes out today."""
    from trading_hub.stocks import regime_gate
    keep, out = [], []
    for k in OB.plan(cs.state, regime, cs.tier):
        if k == "big_lizard":      # an extra card with a "not recommended" verdict: never suggested
            continue
        name = OB.NAMES.get(k, k)
        if k in regime_gate.GATED and gate["status"] == "block":
            out.append(f"{name}: {gate['text']}")
        else:
            keep.append({"key": k, "name": name, **({"gate": gate["status"]} if k in regime_gate.GATED else {})})
    return keep, out


def screen(store, S: dict, lists: list[str] | None = None, gates: dict | None = None, vix: float | None = None,
           held: dict | None = None, ideas: dict[str, dict] | None = None, scan: dict | None = None) -> dict:
    """Every name on `lists` with enough saved bars. `held`: {ticker: ...}, or None when positions aren't loaded (shown as
    missing, not "none held"). `ideas`: the last Find ideas verdict per ticker; `scan`: that run's bars."""
    from trading_hub.stocks import regime_gate
    every = watchlists()
    names = [n for n in (lists or DEFAULT_LISTS) if n in every]
    tickers = list(dict.fromkeys(t for n in names for t in every[n]))
    bars = saved_bars(store, S, list(dict.fromkeys(["SPY", *tickers])), scan)
    spy = bars.get("SPY")
    ivs, gate = _iv_history(store), regime_gate.verdict(gates)
    rows, missing = [], []
    for t in tickers:
        df = bars.get(t)
        cs = None
        if df is not None:
            try:
                cs = OS.classify(t, df, S, None, vix)
            except Exception:  # noqa: BLE001 - one bad series is listed as missing, the rest still show
                log.exception("quick screen: %s not classified", t)
        if cs is None:
            missing.append(t)
            continue
        rows.append(_row(t, df, cs, spy, ivs.get(t) or [], gate, S, held, (ideas or {}).get(t)))
    rows.sort(key=lambda r: (not r["plan"], -r["score"]))
    dates = [r["date"] for r in rows]
    return {"status": "ok" if rows else "missing",
            "why": None if rows else "No saved daily bars for these lists yet: press Update bars.",
            "rows": rows, "lists": names, "available": {k: len(v) for k, v in every.items()}, "screened": len(rows),
            "with_plan": sum(1 for r in rows if r["plan"]), "no_bars": missing, "bars_as_of": max(dates, default=None),
            "sessions_behind": clock.sessions_behind(max(dates)) if dates else None,
            "older_bars": sorted(r["ticker"] for r in rows if r["date"] != max(dates)),
            "before_close": sorted(r["ticker"] for r in rows if r["before_close"]), "gate": gate,
            "basis": "Saved daily bars and the saved IV sweep only, no option chain. The structures are the hub's own order of "
                     "preference for the chart state and IV (heuristic)."}


def _row(t: str, df, cs, spy, iv: list[tuple[str, float]], gate: dict, S: dict, held: dict | None, idea: dict | None) -> dict:
    c, v = df["Close"].astype(float), df["Volume"].astype(float)
    reg = OD.iv_regime(iv[-1][1] if iv else None, cs.hv20, [x for _d, x in iv[:-1]], S, hv60=cs.hv60)
    plan, blocked = _plan(cs, reg["regime"], gate)
    rs = None
    if spy is not None and len(c) > 21:   # both to the same date: an older series is measured against SPY on ITS last bar
        s = spy["Close"].astype(float)
        s = s[s.index <= c.index[-1]]
        if len(s) > 21:
            rs = ((c.iloc[-1] / c.iloc[-21] - 1) - (s.iloc[-1] / s.iloc[-21] - 1)) * 100
    base = v.iloc[-51:-1].mean() if len(v) > 51 else None
    lo, hi = float(df["Low"].iloc[-20:].min()), float(df["High"].iloc[-20:].max())
    return {"ticker": t, "state": cs.state, "reasons": (cs.reasons or [])[:3], "close": round(cs.close, 2), "date": cs.date,
            "before_close": df.attrs["before_close"],
            "ret1": round(cs.ret1, 2) if cs.ret1 is not None else None, "score": round(float(cs.score or 0), 2),
            "iv": iv[-1][1] if iv else None, "iv_date": iv[-1][0] if iv else None,
            "iv_old": bool(iv and (clock.sessions_behind(iv[-1][0]) or 0) > IV_OLD), "iv_regime": reg["regime"], "iv_basis": reg["basis"],
            "hv20": round(cs.hv20, 1) if cs.hv20 else None, "rs20": round(float(rs), 1) if rs is not None else None,
            "rvol": round(float(v.iloc[-1] / base), 2) if base else None,
            "pos20": round((cs.close - lo) / (hi - lo) * 100) if hi > lo else None, "lo20": round(lo, 2), "hi20": round(hi, 2),
            "spark": [round(float(x), 2) for x in c.iloc[-60:]], "plan": plan, "blocked": blocked,
            "held": None if held is None else t in held, "idea": idea}
