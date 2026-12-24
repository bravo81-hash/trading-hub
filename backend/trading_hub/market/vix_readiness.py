"""D3: VIX conditions (OD vixcond), market warnings + offense/defense rotation (OD warnings, also D4a)
and the trade-readiness size call (OD readiness).

BUG-5 fixed: the weekday / third-Friday timing notes and the daily cache keys use the US/ET session
date (core.clock.us_date) instead of the laptop's Melbourne date.
Historical figures are measured (1990+ / 2010+); the size call itself is a heuristic built on them.
"""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd

from trading_hub.core import clock


# from: OD desk/a14.py:399
def trend(store, sym, on=None):
    """Underlying vs its 20-session average and its 5-session change, as of `on` (ISO date) or the latest bar."""
    s = store.series(sym).dropna()
    if on:
        s = s[s.index <= on]
    if len(s) < 21:
        return None
    last = float(s.iloc[-1])
    return {"date": s.index[-1], "close": last, "vs_sma20": 100 * (last / float(s.iloc[-20:].mean()) - 1),
            "ret5": 100 * (last / float(s.iloc[-6]) - 1)}


# ================================================================== VIX conditions
# id, kind, label, what to do
CONDITIONS = [
    ("hyg_crash", "sitout", "HYG down 1.5% or more today (credit crash override)",
     "No new short-put risk. Hedge or hold cash until credit stabilises."),
    ("vix40", "sitout", "VIX 40 or higher",
     "Only very small size, or wait for the term structure to come out of backwardation."),
    ("backward", "caution", "VIX/VIX3M at or above 1 (backwardation)",
     "Premium is fat but the next leg down is common. Wait for it to end before adding A14s; calendars invert, stand down."),
    ("neg_vrp", "caution", "VIX below 20-day realised vol (negative premium)",
     "Options are cheap for how much the market is moving. Reduce short-vega size."),
    ("below200", "caution", "SPX below its 200-day average",
     "Drawdown risk doubles. Half size on A14s or move the shorts further out."),
    ("hi_vix_up", "caution", "SPX within 1% of a 52-week high while VIX jumps 5%+",
     "Protection being bought into highs. Don't add bullish exposure; neutral or long-vega structures fit better."),
    ("vvix_calm", "caution", "VVIX 110+ while VIX is under 18",
     "A spike is being priced in VIX options. Don't sell cheap vega; calendars (long vega) fit better."),
    ("complacent", "caution", "SPX down 1%+ but VIX flat or lower",
     "A complacent sell-off. Not a dip to sell puts into."),
    ("front_inv", "caution", "VIX9D at or above VIX (near-term fear)",
     "Wait for VIX9D to drop back below VIX before opening A14s."),
    ("rvx_narrow", "caution", "RVX 3 pts or less above VIX (thin RUT premium)",
     "RUT premium barely pays: prefer SPX over RUT for new trades."),
    ("back_end", "take", "Backwardation just ended (VIX/VIX3M back below 0.97)",
     "Historically the best re-entry after a scare: sell put premium (A14) as the curve normalises."),
    ("rich_vrp", "take", "VIX 8+ pts above 20-day realised vol (rich premium)",
     "Best backdrop for premium selling: A14 / short premium at normal size."),
    ("rvx_wide", "take", "RVX 8+ pts above VIX (rich RUT premium)",
     "Favours RUT A14s over SPX."),
    # "note": counts in the readiness odds like the others, but is neither a caution nor an opportunity (BUG-110)
    ("hv7", "note", "SPX down 2%+ with VIX at 27+ today",
     "No signal to enter. HV7 buys a put BWB on such a day and showed no edge in the hub's test; the next 5% leg down still followed often."),
    ("vix_up5", "take", "VIX up 5 days in a row",
     "Usually a buying opportunity rather than a warning."),
]
BUCKETS = [(0, 12), (12, 15), (15, 20), (20, 25), (25, 30), (30, 40), (40, 200)]
EVENTS = {"back_end", "hi_vix_up", "vvix_calm", "complacent", "hv7", "vix_up5", "hyg_crash"}


# from: OD desk/vixcond.py:62
def _yf(store, sym, adjusted):
    return store.closes(sym, adjusted)  # the service refreshes bars_daily; reads never hit the network


# from: OD desk/vixcond.py:72
def frame(store):
    spx_y = _yf(store, "^GSPC", False)
    spx_ib = store.dseries("SPX")  # IBKR daily incl. today's live bar
    spx = pd.concat([spx_y[spx_y.index < spx_ib.index.min()] if len(spx_ib) else spx_y, spx_ib]) if len(spx_ib) else spx_y
    spx = spx[~spx.index.duplicated(keep="last")].sort_index()
    rut_ib, rut_y = store.dseries("RUT"), _yf(store, "^RUT", False)
    rut = pd.concat([rut_y[rut_y.index < rut_ib.index.min()], rut_ib]) if len(rut_ib) else rut_y
    rut = rut[~rut.index.duplicated(keep="last")].sort_index()
    df = pd.DataFrame({"spx": spx, "vix": store.dseries("VIX")}).dropna()
    df = df[df.index >= "1990-01-02"]
    for k, s in (("rut", rut), ("v3m", store.dseries("VIX3M")), ("v9d", store.dseries("VIX9D")), ("vvix", store.dseries("VVIX")), ("rvx", store.dseries("RVX")),
                 ("hyg", _yf(store, "HYG", True))):
        df[k] = s.reindex(df.index)
    # read every series on the same date: stop at the latest date VIX3M has (a partial day can carry VIX only)
    lv = df["v3m"].last_valid_index()
    if lv is not None:
        df = df[df.index <= lv].copy()
    df["r"] = df.spx.pct_change() * 100
    df["dv"] = df.vix.diff()
    df["dvp"] = df.vix.pct_change() * 100
    lr = np.log(df.spx).diff()
    df["rv20"] = lr.rolling(20).std() * np.sqrt(252) * 100
    df["sma200"] = df.spx.rolling(200).mean()
    df["hi252"] = df.spx.rolling(252).max()
    df["ivts"] = df.vix / df.v3m
    df["hyg_r"] = df.hyg.pct_change() * 100
    df["rvx_spread"] = df.rvx - df.vix
    fut = df.spx.shift(-21)
    df["f21"] = (fut / df.spx - 1) * 100
    mins = pd.concat([df.spx.shift(-k) for k in range(1, 22)], axis=1).min(axis=1)
    df["dd21"] = (mins / df.spx - 1) * 100
    df["vf10"] = df.vix.shift(-10) - df.vix
    df["rf21"] = (df.rut.shift(-21) / df.rut - 1) * 100
    return df


# from: OD desk/vixcond.py:108
def masks(df):
    return {
        "hyg_crash": df.hyg_r <= -1.5,
        "vix40": df.vix >= 40,
        "backward": df.ivts >= 1.0,
        "neg_vrp": df.vix < df.rv20,
        "below200": df.spx < df.sma200,
        "hi_vix_up": (df.spx >= df.hi252 * 0.99) & (df.dvp >= 5),
        "vvix_calm": (df.vvix >= 110) & (df.vix < 18),
        "complacent": (df.r <= -1) & (df.dvp <= 0),
        "front_inv": df.v9d >= df.vix,
        "rvx_narrow": df.rvx_spread <= 3,
        "back_end": (df.ivts.shift(1) >= 1.0) & (df.ivts < 0.97),
        "rich_vrp": (df.vix - df.rv20) >= 8,
        "rvx_wide": df.rvx_spread >= 8,
        "hv7": (df.r <= -2) & (df.vix >= 27),
        "vix_up5": (df.dv > 0).rolling(5).sum() == 5,
    }


def present(df):
    """Per condition: True where every input it reads exists on that row. A pandas comparison with NaN is False,
    so without this a condition whose input hasn't loaded would read "not active" (BUG-8: missing shown as PASS)."""
    ok = df.notna()
    both = lambda *cols: ok[list(cols)].all(axis=1)  # noqa: E731
    return {
        "hyg_crash": ok.hyg_r,
        "vix40": ok.vix,
        "backward": ok.ivts,
        "neg_vrp": both("vix", "rv20"),
        "below200": both("spx", "sma200"),
        "hi_vix_up": both("spx", "hi252", "dvp"),
        "vvix_calm": both("vvix", "vix"),
        "complacent": both("r", "dvp"),
        "front_inv": both("v9d", "vix"),
        "rvx_narrow": ok.rvx_spread,
        "back_end": ok.ivts & ok.ivts.shift(1, fill_value=False),
        "rich_vrp": both("vix", "rv20"),
        "rvx_wide": ok.rvx_spread,
        "hv7": both("r", "vix"),
        "vix_up5": ok.dv.rolling(5).sum() == 5,
    }


# what a missing condition is waiting for, for the tooltip
NEEDS = {"hyg_crash": "HYG", "vix40": "VIX", "backward": "VIX3M", "neg_vrp": "VIX / SPX history", "below200": "200 days of SPX",
         "hi_vix_up": "252 days of SPX", "vvix_calm": "VVIX", "complacent": "SPX / VIX", "front_inv": "VIX9D",
         "rvx_narrow": "RVX", "back_end": "VIX3M (two days)", "rich_vrp": "VIX / SPX history", "rvx_wide": "RVX",
         "hv7": "SPX / VIX", "vix_up5": "five days of VIX"}


# from: OD desk/vixcond.py:128
def _declump(m, gap=5):
    idx = np.where(m.fillna(False).values)[0]
    keep, last = [], -10 ** 9
    for i in idx:
        if i - last > gap:
            keep.append(i)
            last = i
    out = pd.Series(False, index=m.index)
    out.iloc[keep] = True
    return out


# from: OD desk/vixcond.py:140
def _stats(df, m):
    x = df[m.fillna(False)].dropna(subset=["f21"])
    if len(x) < 5:
        return None
    return {"n": len(x), "ret21": float(x.f21.mean()), "up21": float((x.f21 > 0).mean() * 100),
            "dd5": float((x.dd21 <= -5).mean() * 100), "dd3": float((x.dd21 <= -3).mean() * 100),
            "vix10": float(x.vf10.mean()), "rut21": float(x.rf21.mean()) if x.rf21.notna().any() else None,
            "since": x.index[0].date().isoformat()}


# from: OD desk/vixcond.py:150
def history_stats(df, store=None, today=None):
    # BUG-5: the cache key is the US/ET date (OD used the laptop's Melbourne date)
    key = f"vixcond:{(today or clock.us_date()).isoformat()}"
    cached = store.get_meta(key) if store else None
    if cached:
        return json.loads(cached)
    ms = masks(df)
    out = {"base": _stats(df, pd.Series(True, index=df.index)), "cond": {}, "bucket": {}}
    for cid, *_ in CONDITIONS:
        m = ms[cid]
        out["cond"][cid] = _stats(df, _declump(m) if cid in EVENTS else m)
    for lo, hi in BUCKETS:
        out["bucket"][f"{lo}-{hi}"] = _stats(df, (df.vix >= lo) & (df.vix < hi))
    if store:
        store.set_meta(key, json.dumps(out))
    return out


def size_call(rows, bucket):
    """The one size line for new premium-selling trades, from the condition rows and the VIX bucket stats.
    A condition (or the bucket's drawdown odds) that can't be checked is *unknown*, never "off" / 0:
    that case answers "Unknown: N condition(s) can't be checked" instead of "Full size"."""
    active = [r for r in rows if r["active"]]
    sit = [r for r in active if r["kind"] == "sitout"]
    cau = [r for r in active if r["kind"] == "caution"]
    unk = [r for r in rows if r["active"] is None and r["kind"] in ("sitout", "caution")]
    bdd = (bucket["stats"] or {}).get("dd5")  # None = no history for this VIX bucket: unknown, not 0
    if bdd is None:
        bucket["why"] = f"no history for VIX {bucket['range']} yet"
    unknown = [r["id"] for r in unk] + (["bucket"] if bdd is None else [])
    if sit:
        return "Stand aside", "a sit-out condition is active", unknown
    if unknown:
        names = [r["label"] for r in unk] + ([f"VIX {bucket['range']} history"] if bdd is None else [])
        return f"Unknown: {len(unknown)} condition(s) can't be checked", "missing: " + "; ".join(names), unknown
    if len(cau) >= 2 or bdd >= 25:
        return "Half size", (f"{len(cau)} caution conditions" if len(cau) >= 2 else
                             f"VIX {bucket['range']}: a 5% drawdown followed {bdd:.0f}% of the time"), unknown
    if cau:
        return "Reduce about a quarter", "one caution condition", unknown
    return "Full size", "no caution conditions", unknown


# from: OD desk/vixcond.py:166
def vixcond_now(store, now=None):
    df = frame(store)
    if df.empty:
        raise LookupError("VIX conditions: no SPX/VIX history yet")
    today = clock.us_date(now)  # BUG-5: US/ET date, not the laptop's (Melbourne) date
    hs = history_stats(df, store, today)
    ms, pr = masks(df), present(df)
    last = df.iloc[-1]
    rows = []
    for cid, kind, label, advice in CONDITIONS:
        known = bool(pr[cid].iloc[-1])
        row = {"id": cid, "kind": kind, "label": label, "advice": advice,
               "active": bool(ms[cid].iloc[-1]) if known else None, "stats": hs["cond"].get(cid)}
        if not known:
            row["why"] = f"can't check yet: needs {NEEDS[cid]}"
        rows.append(row)
    bucket = vix_bucket(last.vix, hs["bucket"])
    size, why, unknown = size_call(rows, bucket)
    # timing patterns (whole history): weekday and monthly-expiry week
    tnotes = timing_notes(today)
    readings = _readings(df, last)
    prefer = None
    if readings["rvx_spread"] is not None:
        prefer = "RUT" if readings["rvx_spread"] >= 8 else "SPX" if readings["rvx_spread"] <= 3 else None
    return {"readings": readings, "conditions": rows, "bucket": bucket, "base": hs["base"], "size": size, "size_why": why,
            "unknown": unknown, "bucket_stats": hs["bucket"],
            "timing": tnotes, "prefer": prefer, "label": "heuristic + historical (1990+)"}


# from: OD desk/vixcond.py:190 (BUG-5: `today` is the US/ET session date)
def vix_bucket(vix: float, stats: dict, live: bool = False) -> dict:
    """The VIX level bucket a reading falls in, with that bucket's drawdown history."""
    lo, hi = next((b for b in BUCKETS if b[0] <= vix < b[1]), BUCKETS[-1])
    return {"range": f"{lo}–{hi if hi < 200 else '+'}", "stats": stats.get(f"{lo}-{hi}"), "live": live}


def timing_notes(today):
    tnotes = []
    if today.weekday() == 0:
        tnotes.append("Monday: VIX has risen on 62% of Mondays (+0.36 pts on average) — a better day to sell vega than Friday's close.")
    if today.weekday() == 4:
        tnotes.append("Friday: VIX has fallen on 63% of Fridays — cheapest point of the week to buy vega (calendars); poorer for selling it.")
    third_fri = next(d for d in (date(today.year, today.month, x) for x in range(15, 22)) if d.weekday() == 4)
    if 0 <= (third_fri - today).days <= 4:
        tnotes.append("Monthly-expiry week: VIX has fallen into expiry on 61% of these weeks (−0.5 pts on average) — helps short vega, hurts fresh calendars.")
    return tnotes


# from: OD desk/vixcond.py:199
def _readings(df, last):
    return {"date": df.index[-1].date().isoformat(), "vix": float(last.vix), "ivts": float(last.ivts) if pd.notna(last.ivts) else None,
                "vrp": float(last.vix - last.rv20) if pd.notna(last.rv20) else None, "rv20": float(last.rv20) if pd.notna(last.rv20) else None,
                "vvix": float(last.vvix) if pd.notna(last.vvix) else None, "r9": float(last.v9d / last.vix) if pd.notna(last.v9d) else None,
                "rvx_spread": float(last.rvx_spread) if pd.notna(last.rvx_spread) else None, "spx_r": float(last.r),
                "vs200": float(100 * (last.spx / last.sma200 - 1)) if pd.notna(last.sma200) else None,
                "spx": float(last.spx), "sma200": float(last.sma200) if pd.notna(last.sma200) else None,
                "hyg_r": float(last.hyg_r) if pd.notna(last.hyg_r) else None}


# ================================================================== market warnings
# from: OD desk/warnings.py:37
def _asof(s, idx):
    """Like the page: the latest reading on or before each date, at most 3 sessions old (a late series can miss a bar)."""
    return s.reindex(idx.union(s.index)).ffill(limit=3).reindex(idx)


# from: OD desk/warnings.py:42
def _ivts(vix, v3, idx):
    """VIX/VIX3M from one day: CBOE's files land hours apart, and a ratio across two days is a wrong number."""
    return _asof((vix / v3).dropna(), idx)


# from: OD desk/warnings.py:47
def _ema_like(a, n, alpha):
    out = np.full(len(a), np.nan)
    prev, run, s, vals = None, 0, 0.0, a.values
    for i, x in enumerate(vals):
        if prev is None:
            if np.isnan(x):
                run, s = 0, 0.0
                continue
            run += 1
            s += x
            if run > n:
                s -= vals[i - n]
            if run >= n:
                prev = s / n
                out[i] = prev
        elif not np.isnan(x):
            prev = alpha * x + (1 - alpha) * prev
            out[i] = prev
    return pd.Series(out, index=a.index)


# from: OD desk/warnings.py:68
def ema(a, n):
    return _ema_like(a, n, 2 / (n + 1))


# from: OD desk/warnings.py:72
def wma(a, n):
    w = np.arange(1, n + 1)
    return a.rolling(n).apply(lambda x: (x * w).sum() / w.sum(), raw=True)


# from: OD desk/warnings.py:77
def zs(a, n):
    return (a - a.rolling(n).mean()) / a.rolling(n).std(ddof=0)


# from: OD desk/warnings.py:81
def warnings_frame(store):
    spy = store.bars("SPY")
    if spy.empty:  # fresh DB or failed Yahoo refresh: no frame (warnings_now reports "missing")
        return pd.DataFrame()
    es = store.bars("ES=F")
    df = spy[["c", "h", "l", "v"]].copy()
    df["es_c"] = es.c.reindex(df.index) if len(es) else np.nan
    df["es_v"] = es.v.reindex(df.index) if len(es) else np.nan
    df["br50"] = _asof(store.dseries("BR.SPX.50"), df.index)
    df["br200"] = _asof(store.dseries("BR.SPX.200"), df.index)
    c = df.c
    h = wma(2 * wma(c, 7) - wma(c, 15), 3)  # HMA(15)
    s50 = c.rolling(50).mean()
    df["dsum"] = np.where(s50.diff() > 0, 1, -1) + np.where(h.diff() > 0, 1, -1) + np.where(h > s50, 1, -1) + np.where(c > h, 1, -1)
    tr = pd.concat([df.h - df.l, (df.h - c.shift()).abs(), (df.l - c.shift()).abs()], axis=1).max(axis=1)
    df["atrZ"] = zs(ema(tr, 20), 20)
    df["obvZ"] = zs((np.sign(c.diff()).fillna(0) * df.v).cumsum(), 20)
    df["fiEq"] = ema(c.diff() * df.v, 13) / 1e6
    es_fi = ema(es.c.diff() * es.v, 13) / 1e6 if len(es) else pd.Series(dtype=float)
    df["fiEs"] = _asof(es_fi, df.index) if len(es) else np.nan
    df["ivts"] = _ivts(store.dseries("VIX"), store.dseries("VIX3M"), df.index)
    hi20 = c.rolling(20).max()
    df["brN"] = (df.br200 < 50).astype(int) + ((c >= hi20) & (df.br50 < df.br50.shift(20))).astype(int)
    df["w_trend"] = (df.dsum < 0).astype(int)
    df["w_atr"] = (df.atrZ >= 1).astype(int)
    df["w_obv"] = (df.obvZ < -1).astype(int)
    df["w_ivts"] = (df.ivts >= 0.9).astype(int)
    df["w_fi"] = ((df.fiEq <= -141) | (df.fiEs <= -15)).astype(int)
    df["w_br"] = (df.brN > 0).astype(int)
    df["total5"] = df[["w_trend", "w_atr", "w_obv", "w_ivts", "w_fi"]].sum(axis=1)
    df["total6"] = df.total5 + df.w_br
    # Whether each warning could be computed on that row: a comparison with NaN is False, so
    # without these a missing input (VIX3M, breadth, ES) would read "off" (Codex on #16).
    df["k_trend"] = s50.notna() & h.notna()
    df["k_atr"] = df.atrZ.notna()
    df["k_obv"] = df.obvZ.notna()
    df["k_ivts"] = df.ivts.notna()
    df["k_fi"] = (df.fiEq <= -141) | (df.fiEs <= -15) | (df.fiEq.notna() & df.fiEs.notna())
    df["k_br"] = (df.br200 < 50) | (df.br200.notna() & df.br50.notna() & df.br50.shift(20).notna())
    # offense vs defense, 20-session returns (dividend-adjusted sector ETFs)
    r20 = {}
    for t in ("XLK", "XLY", "XLC", "XLP", "XLU", "XLV"):
        b = store.bars(t, adj=True)
        r20[t] = (b.c / b.c.shift(20) - 1) * 100 if len(b) else pd.Series(dtype=float)
    off = pd.concat([r20["XLK"], r20["XLY"], r20["XLC"]], axis=1).mean(axis=1)
    dfn = pd.concat([r20["XLP"], r20["XLU"], r20["XLV"]], axis=1).mean(axis=1)
    df["offdef"] = (off - dfn).reindex(df.index)
    fut = c.shift(-21)
    df["f21"] = (fut / c - 1) * 100
    mins = pd.concat([c.shift(-k) for k in range(1, 22)], axis=1).min(axis=1)
    df["dd21"] = (mins / c - 1) * 100
    return df


# from: OD desk/warnings.py:125
def _wst(df, m):
    x = df[m.fillna(False)].dropna(subset=["f21"])
    if len(x) < 10:
        return None
    return {"n": len(x), "ret21": float(x.f21.mean()), "up21": float((x.f21 > 0).mean() * 100),
            "dd5": float((x.dd21 <= -5).mean() * 100), "since": x.index[0].date().isoformat()}


# from: OD desk/warnings.py:133
def warn_stats(df, store=None, today=None):
    # BUG-5: the cache key is the US/ET date (OD used the laptop's Melbourne date)
    key = f"warnstats:{(today or clock.us_date()).isoformat()}"
    cached = store.get_meta(key) if store else None
    if cached:
        return json.loads(cached)
    era = pd.Series(df.index >= "2010-01-01", index=df.index)
    out = {"base": _wst(df, era), "total": {}, "component": {}, "rotation": {}}
    for k in range(6):
        out["total"][str(k)] = _wst(df, era & (df.total5 == k))
    for col in ("w_trend", "w_atr", "w_obv", "w_ivts", "w_fi"):
        out["component"][col] = _wst(df, era & (df[col] == 1))
    allr = pd.Series(df.offdef.notna(), index=df.index)
    out["rotation"]["defensive"] = _wst(df, allr & (df.offdef <= -1))
    out["rotation"]["neutral"] = _wst(df, allr & (df.offdef > -1) & (df.offdef < 1))
    out["rotation"]["offensive"] = _wst(df, allr & (df.offdef >= 1))
    out["rotation"]["base"] = _wst(df, allr)
    if store:
        store.set_meta(key, json.dumps(out))
    return out


# from: OD desk/warnings.py:153
def warnings_now(store, now=None):
    df = warnings_frame(store)
    if df.empty:
        raise LookupError("Market warnings: no SPY bars yet")
    st = warn_stats(df, store, clock.us_date(now))
    L = df.iloc[-1]
    names = {"w_trend": "DSSTFS trend stack negative", "w_atr": "ATR z-score ≥ 1", "w_obv": "OBV z-score < −1",
             "w_ivts": "VIX/VIX3M ≥ 0.90", "w_fi": "Force Index (SPY or ES) washout", "w_br": "Breadth (S&P below 200d / divergence)"}
    known = {k: bool(L["k_" + k[2:]]) for k in names}
    comps = [{"id": k, "label": v, "on": bool(L[k]) if known[k] else None, "stats": st["component"].get(k),
              **({} if known[k] else {"why": "an input is missing (VIX3M, breadth or ES not loaded)"})}
             for k, v in names.items()]
    unknown = [k for k in names if not known[k]]
    t5, t6 = int(L.total5), int(L.total6)  # warnings on among the ones that could be checked
    od = float(L.offdef) if pd.notna(L.offdef) else None
    rot = "defensive" if od is not None and od <= -1 else "offensive" if od is not None and od >= 1 else "neutral"
    t5_unknown = [k for k in unknown if k != "w_br"]
    return {"date": df.index[-1].date().isoformat(), "total5": t5, "total6": t6, "components": comps,
            "unknown": unknown, "total5_complete": not t5_unknown,
            # the tally's history only fits a complete count: no stats for a partial one
            "total_stats": st["total"].get(str(min(t5, 5))) if not t5_unknown else None, "base": st["base"],
            "rotation": {"value": od, "state": rot, "stats": st["rotation"].get(rot), "base": st["rotation"]["base"]},
            "all_totals": st["total"]}


# ================================================================== readiness
STEPS = ["Stand aside", "Quarter size", "Half size", "Three-quarter size", "Full size"]
BIG = ("CPI", "FOMC", "Federal Funds", "Fed Chair", "Non-Farm", "Nonfarm", "PCE", "GDP", "Powell")
BIG_KINDS = ("CPI", "FOMC", "Payrolls", "PCE", "GDP")  # the same set under TradingView's titles ("Non Farm Payrolls", "Inflation Rate YoY")
NOT_BIG = ("GDPNow", "Productivity")  # TradingView titles holding a BIG word that aren't those releases


# from: OD desk/readiness.py:34
QUARTER_MAX = 36  # 10 Dec (Grok's spec, PR 87): 30-36% is Quarter size, not Stand aside. The hard sit-outs (VIX 40+, HYG crash)
#                   still stand aside on their own (readiness_now). Heuristic cut: SPX 3-10% under its 200-day ran 32-33%.


def size_for(p):
    """Size word from the worst 5%-drawdown rate among today's inputs (heuristic)."""
    return ("Full size" if p < 17 else "Three-quarter size" if p < 23 else "Half size" if p < 30
            else "Quarter size" if p < QUARTER_MAX else "Stand aside")


def flips_for(top: dict | None, readings: dict, sit: list[dict]) -> str | None:
    """What would lift the size call: the level that clears the input that set it (None when there is no single one)."""
    if sit:
        return f"when '{sit[0]['label']}' clears"
    if not top:
        return None
    name = top["name"]
    if name.startswith("SPX below its 200-day") and readings.get("sma200"):
        return f"SPX \u2265 ~{readings['sma200']:,.0f} (its 200-day average)"
    if name.startswith("VIX level"):
        import re
        m = re.search(r"VIX level (\d+(?:\.\d+)?)", name)  # "VIX level 20–25" / "40–+": the bucket's lower edge
        return f"VIX under {m.group(1)}" if m else None
    return f"when '{name}' turns off"


# from: OD desk/readiness.py:38
def step_down(size, n=1):
    if size not in STEPS:  # "Unknown: ..." has no step to go down from
        return size
    return STEPS[max(0, STEPS.index(size) - n)]


# from: OD desk/readiness.py:42
def ivts_band(v):
    """One VIX/VIX3M scale for the whole app, with what each band means for each structure."""
    if v is None:
        return {"band": "unknown", "label": "–", "a14": "", "cal": ""}
    if v >= 1.0:
        return {"band": "backwardation", "label": "Backwardation", "a14": "stand aside: A14s entered here lost on average since 2009 (model)", "cal": "blocked: front IV above back"}
    if v >= 0.90:
        return {"band": "flat", "label": "Flat — stress building", "a14": "size down: A14s entered here lost on average since 2009 (model)",
                "cal": "avoid: calendars entered at 0.90+ lost on average since 2009 (model)"}
    if v > 0.834:
        return {"band": "normal", "label": "Normal contango", "a14": "ok", "cal": "ok"}
    return {"band": "steep", "label": "Steep contango — calm", "a14": "ok: calmest backdrop",
            "cal": "ok: the best calendar zone since 2009 (model); your June 2–4 losses were one shock"}


BANDS = ["steep", "normal", "flat", "backwardation"]


FRONT_LINE = 0.90  # VIX9D/VIX at or above this: the front of the curve is under stress


# from: OD desk/readiness.py:63
def a14_steps(band, trend_up, front=None):
    """Steps down for an A14 from the term-structure band, the short-term trend and VIX9D/VIX; None = stand aside."""
    if band == "backwardation":
        return None
    n = 1 if band == "flat" else 0
    if not trend_up and band != "normal":
        n += 1
    if band in ("steep", "normal") and front is not None and front >= FRONT_LINE:
        n += 1
    return n


# from: OD desk/readiness.py:75
def cal_steps(band, trend_up, front=None):
    """Steps down for a calendar (before the release rule); None = stand aside."""
    if band in ("flat", "backwardation"):
        return None
    return 0 if trend_up else 1


RULES = {"A14": a14_steps, "Calendar": cal_steps}


# from: OD desk/readiness.py:85
def apply(size, steps):
    return "Stand aside" if steps is None else step_down(size, steps)


# from: OD desk/readiness.py:89
def matrix(front=None):
    """What the term-structure, trend and front-of-curve rules do in every cell (at today's VIX9D/VIX), before the
    market size and the other flags."""
    return {name: {b: {t: f(b, t == "above", front) for t in ("above", "below")} for b in BANDS} for name, f in RULES.items()}


# from: OD desk/readiness.py:95
def apply_live(V: dict, live: dict | None) -> dict:
    """11 Dec 2026 (freshness audit): the Index board's gates used the chain's live VIX/VIX3M/VIX9D while readiness used
    the previous day's CBOE closes, so the same Session Check showed two different term structures. With a live read
    (index.board.live_vol), the term structure, the front of the curve and the VIX level use it; the history-based
    conditions stay on daily closes. `asof` says which reading is from when."""
    r = V["readings"]
    r["asof"] = {"closes": r.get("date"), "vol": r.get("date"), "vol_live": False}
    if live and "term" in live:
        # 11 Dec (one verdict): a full index.board.vol_now reading, live or closes. Readiness shows exactly that
        # reading (the closes pair can be a newer date than this frame's last full row), so no tab can show another.
        if not live.get("vix") or not live.get("vix3m"):
            return V
        is_live = live.get("src") == "live"
        r["vix"], r["ivts"] = float(live["vix"]), float(live["term"])
        if live.get("front") is not None:
            r["r9"] = float(live["front"])
        r["asof"] = {"closes": r.get("date"), "vol": str(live.get("asof") or ""), "vol_live": is_live}
        if "bucket_stats" in V:
            V["bucket"] = vix_bucket(r["vix"], V["bucket_stats"], live=is_live)
            V["size"], V["size_why"], V["unknown"] = size_call(V["conditions"], V["bucket"])
        return V
    if not live or not live.get("vix") or not live.get("vix3m"):
        return V
    r["vix"] = float(live["vix"])
    r["ivts"] = float(live["vix"]) / float(live["vix3m"])
    if live.get("vix9d"):
        r["r9"] = float(live["vix9d"]) / float(live["vix"])
    r["asof"] = {"closes": r.get("date"), "vol": str(live.get("ts") or ""), "vol_live": True}
    # Review of #90: the VIX level bucket (and the size it gives) follows the live VIX too, so the "VIX level" row, its
    # drawdown odds and "what lifts it" never pair a live VIX with the bucket of yesterday's close. The odds themselves
    # are from daily closes in that bucket (a live read stands in for today's close).
    if "bucket_stats" in V:
        V["bucket"] = vix_bucket(r["vix"], V["bucket_stats"], live=True)
        V["size"], V["size_why"], V["unknown"] = size_call(V["conditions"], V["bucket"])
    return V


def readiness_now(store, now=None, events=None, events_feed=None, a14_stats=None, skew_note=None, live=None):
    """events / events_feed come from market.econ; a14_stats (C5/C1 journal) and skew_note (backtest) are
    hooks: None until those chunks land, and the notes fall back to OD's generic wording. `live` (11 Dec): the chain's
    live VIX levels (index.board.live_vol), used for the term structure and front of the curve."""
    V = apply_live(vixcond_now(store, now), live)
    W = warnings_now(store, now)
    base = (V["base"] or {}).get("dd5")  # None: fewer than five finished 21-session outcomes
    inputs = []
    b = V["bucket"]["stats"] or {}
    inputs.append({"name": f"VIX level {V['bucket']['range']}",
                   "reading": f"VIX {V['readings']['vix']:.2f}" + (" live" if V["bucket"].get("live") else " (last close)"), "dd5": b.get("dd5"), "n": b.get("n"), "since": b.get("since"), "kind": "level"})
    ts = W["total_stats"] or {}
    inputs.append({"name": f"Market warnings {W['total6']} of 6", "reading": ", ".join(c["label"] for c in W["components"] if c["on"]) or ("none on" if W["total5_complete"] else "some can't be checked"),
                   "dd5": ts.get("dd5"), "n": ts.get("n"), "since": ts.get("since"), "kind": "warnings"})
    R = W["rotation"]
    rs = R["stats"] or {}
    inputs.append({"name": f"Sector rotation: {R['state']}", "reading": f"offense − defense {R['value']:+.1f} pts (20 days)" if R["value"] is not None else "–",
                   "dd5": rs.get("dd5"), "n": rs.get("n"), "since": rs.get("since"), "kind": "rotation"})
    for c in V["conditions"]:
        if c["active"] and c["stats"]:
            inputs.append({"name": c["label"], "reading": c["kind"], "dd5": c["stats"]["dd5"], "n": c["stats"]["n"], "since": c["stats"]["since"], "kind": c["kind"]})
    sit = [c for c in V["conditions"] if c["active"] and c["kind"] == "sitout"]
    scored = [i for i in inputs if i["dd5"] is not None]
    top = max(scored, key=lambda i: i["dd5"]) if scored else None
    risk = top["dd5"] if top else base
    unknown = V["unknown"] + ([] if W["total5_complete"] else ["warnings"])
    if sit:
        size, why = "Stand aside", f"{sit[0]['label']} (sit-out rule)"
    elif V["unknown"]:  # a sit-out / caution input is missing: never "Full size" on missing data
        size, why = V["size"], V["size_why"]
    elif base is None:
        size, why = "Unknown: too little history", "fewer than five finished 21-session outcomes: no base rate to size from"
    elif unknown:  # the warnings tally is partial: its odds are unknown, so no size from the others alone
        size, why = "Unknown: 1 condition(s) can't be checked", "missing: market warnings (" + ", ".join(W["unknown"]) + ")"
    else:
        size = size_for(risk)
        why = f"{top['name']}: a 5% drop followed {top['dd5']:.0f}% of the time (normally {base:.0f}%)" if top else "no data"
    # trends (named the same everywhere)
    trends = {}
    for s in ("SPX", "RUT"):
        t = trend(store, s) or {}
        v = t.get("vs_sma20")
        trends[s] = {"short": v, "short_up": None if v is None else v > 0}  # None: too few closes to tell
    trends["SPX"]["long"] = V["readings"].get("vs200")
    ivts = V["readings"].get("ivts")
    band = ivts_band(ivts)
    events = list(events or [])
    feed = events_feed or {"state": "unavailable", "note": "Calendar feed not checked."}
    rvx = V["readings"].get("rvx_spread")
    front = V["readings"].get("r9")  # VIX9D / VIX
    strat = []
    try:
        bt = a14_stats()["by_trend"]  # hook: C5/C1 journal stats
        hist = f"your A14s entered like this averaged {bt['below']['ret']:.1f}% vs {bt['above']['ret']:.1f}% above it"
    except Exception:
        hist = "entries below the 20-day average have done worse"
    for sym in ("SPX", "RUT"):
        up = trends[sym]["short_up"]
        sz, notes = apply(size, a14_steps(band["band"], bool(up), front)), []  # unknown trend sized as below it
        if band["band"] in ("backwardation", "flat"):
            notes.append(f"VIX/VIX3M {ivts:.3f}: {band['a14']}")
        if band["band"] in ("steep", "normal") and front is not None and front >= FRONT_LINE:
            notes.append(f"VIX9D/VIX {front:.3f} (0.90+): one step down: front of the curve elevated; A14s entered like this did worse in every split since 2011 (model)")
        if up is None:
            notes.append(f"{sym} 20-day trend can't be checked (too few closes): sized as if below it")
        elif not up:
            notes.append(f"{sym} below its 20-day average: " + (f"one step down with the term structure {band['band']}; {hist}"
                         if band["band"] != "normal" else "no step down with a normal term structure: among the model's best A14 cells since 2009"))
        if sym == "RUT" and rvx is not None and rvx <= 3:
            sz = step_down(sz)
            notes.append(f"RVX only {rvx:+.2f} over VIX (3 or less): thin RUT premium, SPX preferred")
        if sym == "RUT" and rvx is not None and rvx >= 8:
            notes.append(f"RVX {rvx:+.1f} over VIX: rich RUT premium")
        if sym == "RUT" and band["band"] == "normal":
            n = skew_note() if skew_note else None  # hook: backtest SKEW split
            if n:
                notes.append(n)
        strat.append({"name": f"A14 {sym}", "size": sz, "notes": notes or ["no strategy-specific flags"]})
    for sym in ("SPX", "RUT"):
        up = trends[sym]["short_up"]
        own = cal_steps(band["band"], bool(up))  # None = stand aside; counted on so Session Check can re-apply them
        sz, notes = apply(size, own), []  # unknown trend sized as below it
        if band["band"] in ("backwardation", "flat"):
            notes.append(f"VIX/VIX3M {ivts:.3f}: {band['cal']}")
        if up is None:
            notes.append(f"{sym} 20-day trend can't be checked (too few closes): sized as if below it")
        elif not up:
            notes.append(f"{sym} below its 20-day average: SPX calendars entered like this lost on average since 2009 (model)")
        if not events and feed.get("state") != "ok":
            # no feed: only the built-in dates were checked, so a PCE / GDP release could be missed
            sz = step_down(sz)
            own = None if own is None else own + 1
            notes.append("Release calendar incomplete (" + (feed.get("note") or feed.get("state") or "feed unavailable")
                         + "): one step down in case a release is within 3 days")
        if events:
            sz = step_down(sz)
            own = None if own is None else own + 1
            notes.append("High-impact release within 3 days (" + ", ".join(sorted({e['title'] for e in events})) + "): TimeEdge rule says don't enter into it")
        vv = next((c for c in V["conditions"] if c["id"] == "vvix_calm" and c["active"]), None)
        if vv:
            notes.append("VVIX high with VIX calm: calendars (long vega) fit better than short vega")
        strat.append({"name": f"Calendar {sym}", "size": sz, "steps": own, "notes": notes or ["no strategy-specific flags"]})
    opps = [c["label"] for c in V["conditions"] if c["active"] and c["kind"] == "take"]
    return {"size": size, "why": why, "risk": risk, "base": base, "inputs": inputs, "strategies": strat, "opportunities": opps, "unknown": unknown,
            "ivts": ivts, "ivts_band": band, "trends": trends, "matrix": matrix(front), "front": front, "events": events, "events_feed": feed, "date": V["readings"]["date"],
            "asof": V["readings"].get("asof"),
            "warnings": {"total5": W["total5"], "total6": W["total6"], "stats": W["total_stats"], "all": W["all_totals"]},
            "rotation": R, "label": "heuristic + historical", "sitout": bool(sit),
            "flips": None if size == "Full size" else flips_for(top, V["readings"], sit)}
