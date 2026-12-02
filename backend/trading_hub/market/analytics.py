"""D4a-f: the Market sub-tabs' backend summaries (OD desk/market.py plus the maths OD ran in the
browser, web/market.html), breadth from member closes, and the OHLCV view.

Positions/accounts (D4f) are a read-only hook until C1 lands: `accounts=None` shows as missing.
"""
from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd

from trading_hub.market import indicators as I
from trading_hub.market.indicators import ok

# from: OD desk/market.py:32
SECTOR_CODES = {"SKFI": "Information Technology", "SFFI": "Financials", "SLFI": "Communication Services",
                "SYFI": "Consumer Discretionary", "SIFI": "Industrials", "SVFI": "Health Care",
                "SPFI": "Consumer Staples", "SEFI": "Energy", "SUFI": "Utilities", "SSFI": "Real Estate", "SBFI": "Materials"}
BREADTH = {"S5TW": "BR.SPX.20", "S5FI": "BR.SPX.50", "S5TH": "BR.SPX.200", "NDFI": "BR.NDX.50", "NDTW": "BR.NDX.20", "NDTH": "BR.NDX.200"}
for _code, _sec in SECTOR_CODES.items():
    BREADTH[_code] = f"BR.SPX.{_sec}.50"
CBOE_SYMS = {"VIX", "VIX9D", "VIX3M", "VIX6M", "VIX1Y", "SKEW", "VVIX", "RVX", "VXN", "SPX", "RUT", "NDX"}
MARKET_SYMBOLS = ["SPY", "RSP", "ES=F", "QQQ", "IWM", "XLK", "XLF", "XLC", "XLY", "XLI", "XLV", "XLP", "XLE", "XLU",
                  "XLRE", "XLB", "SMH", "XHB", "HYG", "TLT", "WOOD", "GLD", "EEM", "AGG", "IEF"]
# from: OD web/market.html:402
SECTORS = [("Technology", "XLK", "SKFI"), ("Financials", "XLF", "SFFI"), ("Communications", "XLC", "SLFI"),
           ("Cons. Disc.", "XLY", "SYFI"), ("Industrials", "XLI", "SIFI"), ("Healthcare", "XLV", "SVFI"),
           ("Staples", "XLP", "SPFI"), ("Energy", "XLE", "SEFI"), ("Utilities", "XLU", "SUFI"),
           ("Real Estate", "XLRE", "SSFI"), ("Materials", "XLB", "SBFI"), ("Semis", "SMH", None), ("Homebuilders", "XHB", None)]


def _bars_dict(df: pd.DataFrame) -> dict | None:
    if df is None or not len(df):
        return None
    return {"d": [d.strftime("%Y-%m-%d") for d in df.index], "o": df["o"].tolist(), "h": df["h"].tolist(),
            "l": df["l"].tolist(), "c": df["c"].tolist(), "v": df["v"].tolist()}


def _close_dict(s: pd.Series) -> dict | None:
    s = s.dropna()
    if not len(s):
        return None
    d = [x.strftime("%Y-%m-%d") if hasattr(x, "strftime") else str(x) for x in s.index]
    c = s.tolist()
    return {"d": d, "o": c, "h": c, "l": c, "c": c, "v": [0.0] * len(c)}


def _at(b, d):
    """Value on date d, or the latest before it (OD web/market.html:319 at/idxAt)."""
    if not b:
        return None
    import bisect
    i = bisect.bisect_right(b["d"], d) - 1
    return None if i < 0 else b["c"][i]


# from: OD desk/market.py:137
def ohlcv(store, tv_symbol: str, interval: str = "1D", count: int = 300, adj: bool = False) -> dict:
    ex, _, tk = tv_symbol.partition(":")
    tk = tk or ex
    if ex == "INDEX" and tk in BREADTH:
        s = store.series(BREADTH[tk]).dropna()
        if not len(s):
            raise LookupError(f"{tv_symbol}: breadth not computed yet (it builds in the background after start-up).")
        df = pd.DataFrame({"o": s, "h": s, "l": s, "c": s, "v": 0.0})
    elif tk in CBOE_SYMS:
        s = store.series(tk).dropna()
        if not len(s):
            raise LookupError(f"{tv_symbol}: no CBOE history yet.")
        df = pd.DataFrame({"o": s, "h": s, "l": s, "c": s, "v": 0.0})
    elif ex == "INDEX":
        raise LookupError(f"{tv_symbol} is not available from free sources.")
    else:
        from trading_hub.sources.yfinance_src import yf_symbol
        y = yf_symbol(tv_symbol)
        b = store.bars(y, adj=adj) if adj else pd.DataFrame()
        if not len(b):
            b = store.bars(y)
        if not len(b):
            raise LookupError(f"{tv_symbol}: no data from yfinance yet.")
        df = b.copy()
        df.index = [d.strftime("%Y-%m-%d") for d in df.index]
    if interval == "1W":
        idx = pd.to_datetime(df.index)
        w = df.set_axis(idx).resample("W-FRI").agg({"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"}).dropna(subset=["c"])
        w.index = [(d - pd.Timedelta(days=4)).strftime("%Y-%m-%d") for d in w.index]
        df = w
    df = df.iloc[-int(count):]
    t = [int(datetime.strptime(d, "%Y-%m-%d").replace(hour=13, minute=30, tzinfo=timezone.utc).timestamp()) for d in df.index]
    return {"success": True, "symbol": tv_symbol, "bars": {"t": t, "d": list(df.index), "o": df["o"].round(4).tolist(),
            "h": df["h"].round(4).tolist(), "l": df["l"].round(4).tolist(), "c": df["c"].round(4).tolist(), "v": df["v"].tolist()}}


# ------------------------------------------------------------------ D4b breadth
# from: OD desk/market.py:187 (refresh_breadth, computation part)
def compute_breadth(px: pd.DataFrame, sp: dict[str, str], ndx: list[str]) -> list[tuple[str, str, float]]:
    """Member closes (date x ticker) -> index_daily rows: % above 20/50/200-day SMA (S&P, NDX, per sector),
    S&P net advancers (BR.SPX.AD) and new 52-week lows (BR.SPX.NL), in % of members."""
    rows = []

    def pct_above(cols, n):
        sub = px[[c for c in cols if c in px.columns]]
        ma = sub.rolling(n).mean()
        valid = sub.notna() & ma.notna()
        above = (sub > ma) & valid
        share = 100.0 * above.sum(axis=1) / valid.sum(axis=1).replace(0, np.nan)
        return share.dropna()

    for n in (20, 50, 200):
        rows += [(f"BR.SPX.{n}", d.strftime("%Y-%m-%d"), float(v)) for d, v in pct_above(list(sp), n).items()]
        if ndx:
            rows += [(f"BR.NDX.{n}", d.strftime("%Y-%m-%d"), float(v)) for d, v in pct_above(ndx, n).items()]
    for sec in sorted(set(sp.values())):
        cols = [t for t, s in sp.items() if s == sec]
        rows += [(f"BR.SPX.{sec}.50", d.strftime("%Y-%m-%d"), float(v)) for d, v in pct_above(cols, 50).items()]
    sub = px[[c for c in sp if c in px.columns]]
    chg = sub.diff()
    moved = chg.notna().sum(axis=1).replace(0, np.nan)  # names with a valid daily change (a new listing has none)
    net = (100.0 * ((chg > 0).sum(axis=1) - (chg < 0).sum(axis=1)) / moved).iloc[1:]
    lo = sub.rolling(252, min_periods=252).min()  # a full 52-week window only
    has = (sub.notna() & lo.notna()).sum(axis=1).replace(0, np.nan)  # names with a full 52-week history
    lows = (100.0 * (sub <= lo).sum(axis=1) / has).iloc[251:]
    rows += [("BR.SPX.AD", d.strftime("%Y-%m-%d"), float(v)) for d, v in net.dropna().items()]
    rows += [("BR.SPX.NL", d.strftime("%Y-%m-%d"), float(v)) for d, v in lows.dropna().items()]
    return rows


# from: OD web/market.html:478 (loadBreadth)
def breadth(store) -> dict:
    out = {}
    for key, label in (("BR.SPX.20", "S&P 500 above 20DMA"), ("BR.SPX.50", "S&P 500 above 50DMA"),
                       ("BR.SPX.200", "S&P 500 above 200DMA"), ("BR.NDX.50", "Nasdaq 100 above 50DMA"),
                       ("BR.SPX.AD", "S&P 500 net advancers"), ("BR.SPX.NL", "S&P 500 new 52-week lows")):
        s = store.series(key).dropna()
        if not len(s):
            out[key] = {"label": label, "now": None, "why": "breadth not computed yet"}
            continue
        v, p = float(s.iloc[-1]), float(s.iloc[-6]) if len(s) > 5 else None
        out[key] = {"label": label, "now": v, "then5": p, "date": s.index[-1],
                    "hist": [{"d": d, "v": round(float(x), 2)} for d, x in s.iloc[-120:].items()]}
    s5 = out["BR.SPX.50"]
    state = None
    if s5["now"] is not None:
        v = s5["now"]
        state = "stretched" if v >= 80 else "washed out" if v <= 20 else "mid-range"
    return {"series": out, "s5fi_state": state, "members": store.get_meta("breadth_members")}


# ------------------------------------------------------------------ D4c volatility
# from: OD web/market.html:512 (loadVol, KPI part)
def volatility(store) -> dict:
    names = ["VIX9D", "VIX", "VIX3M", "VIX6M", "VIX1Y"]
    r = [_close_dict(store.series(n)) for n in names]
    vix = r[1]
    if not vix:
        raise LookupError("No VIX history yet.")
    maps = [dict(zip(b["d"], b["c"])) if b else {} for b in r]
    common = [d for d in vix["d"] if all((not b) or d in maps[k] for k, b in enumerate(r))]

    def curve_at(lag):
        if len(common) <= lag:
            return [None] * 5
        d = common[-1 - lag]
        return [maps[k].get(d) if b else None for k, b in enumerate(r)]
    curve_date = common[-1] if common else None
    now, wk, mo = curve_at(0), curve_at(5), curve_at(21)
    back = ok(now[1]) and ok(now[2]) and now[1] > now[2]
    contango = all(ok(x) for x in now[:4]) and now[0] < now[1] < now[2] < now[3]
    shape = "Backwardation" if back else "Full contango" if contango else "Mixed"

    def rv(b):
        if not b:
            return {}
        c, out = b["c"], {}
        lr = [None] + [np.log(c[i] / c[i - 1]) for i in range(1, len(c))]
        for i, d in enumerate(b["d"]):
            if i < 20:
                continue
            w = lr[i - 19:i + 1]
            s, q = sum(w), sum(x * x for x in w)
            out[d] = float(np.sqrt(max((q - s * s / 20) / 19, 0) * 252) * 100)
        return out
    spx, rut = _close_dict(store.series("SPX")), _close_dict(store.series("RUT"))
    vvix, skew, rvx = (_close_dict(store.series(n)) for n in ("VVIX", "SKEW", "RVX"))

    def pctile(a, v):
        w = [x for x in a[-252:] if ok(x)]
        return 100 * sum(1 for x in w if x <= v) / len(w) if w and ok(v) else None

    def last_of(b):
        if not b:
            return None
        m = dict(zip(b["d"], b["c"]))
        return m.get(curve_date, b["c"][-1])
    z = I.zs(vix["c"], 20)
    v_now = maps[1].get(curve_date, vix["c"][-1])
    ivts = now[1] / now[2] if ok(now[1]) and ok(now[2]) else None
    r9 = now[0] / now[1] if ok(now[0]) and ok(now[1]) else None
    rvs, rvr = rv(spx), rv(rut)
    rvs_now = rvs.get(curve_date, rvs.get(spx["d"][-1])) if spx and rvs else None
    rvr_now = rvr.get(curve_date, rvr.get(rut["d"][-1])) if rut and rvr else None
    rvx_now = last_of(rvx)
    from trading_hub.market.vix_readiness import ivts_band
    return {"date": curve_date, "shape": shape,
            "curve": {"names": names, "tenors": [9, 30, 93, 183, 365], "now": now, "week": wk, "month": mo},
            "vix": v_now, "vix_z20": z[-1], "vix_pct_1y": pctile(vix["c"], v_now), "r9": r9, "ivts": ivts,
            "ivts_band": ivts_band(ivts), "vvix": last_of(vvix), "vvix_pct_1y": pctile(vvix["c"] if vvix else [], last_of(vvix)),
            "skew": last_of(skew), "skew_pct_1y": pctile(skew["c"] if skew else [], last_of(skew)),
            "spx_rv20": rvs_now, "spx_vrp": v_now - rvs_now if ok(rvs_now) else None,
            "rut_rv20": rvr_now, "rvx": rvx_now, "rut_vrp": rvx_now - rvr_now if ok(rvr_now) and ok(rvx_now) else None}


# ------------------------------------------------------------------ D4d sectors
# from: OD web/market.html:590 (loadSectors) and :619 (drawSectorRead)
def sectors(store) -> dict:
    spy = _bars_dict(store.bars("SPY", adj=True)) or _bars_dict(store.bars("SPY"))
    if not spy:
        raise LookupError("No SPY bars yet.")

    def spy_ret(d_end, d_start):
        a, b = _at(spy, d_end), _at(spy, d_start)
        return (a / b - 1) * 100 if a and b else None
    rows = []
    for name, sym, br_code in SECTORS:
        b = _bars_dict(store.bars(sym, adj=True)) or _bars_dict(store.bars(sym))
        if not b:
            rows.append({"name": name, "sym": sym, "na": True})
            continue
        c, i = b["c"], len(b["c"]) - 1

        def leg(j, ln, b=b, c=c):
            if j < 0:
                return None
            r = I.ret(c, j, ln)
            sr = spy_ret(b["d"][j], b["d"][j - ln]) if j - ln >= 0 else None
            return r - sr if ok(r) and ok(sr) else None
        m20, m50 = I.last(I.sma(c, 20)), I.last(I.sma(c, 50))
        br = store.series(BREADTH[br_code]).dropna() if br_code else pd.Series(dtype=float)
        br_now = float(br.iloc[-1]) if len(br) else None
        br_then = float(br.iloc[-6]) if len(br) > 5 else None
        rows.append({"name": name, "sym": sym, "d1": I.ret(c, i, 1), "d5": I.ret(c, i, 5), "d20": I.ret(c, i, 20),
                     "rs": leg(i, 20), "mom": leg(i, 5), "rsThen": leg(i - 5, 20),
                     "trail": [{"x": leg(i - L, 20), "y": leg(i - L, 5)} for L in range(5, -1, -1)],
                     "ab20": m20 is not None and c[i] > m20, "ab50": m50 is not None and c[i] > m50,
                     "br": br_now, "brThen": br_then, "thin": ok(br_now) and m50 is not None and c[i] > m50 and br_now < 50})
    for key in ("rs", "rsThen"):
        vals = sorted((r[key] for r in rows if ok(r.get(key))), reverse=True)
        for r in rows:
            r[key + "Rank"] = vals.index(r[key]) + 1 if ok(r.get(key)) else None
    g = {r["sym"]: r for r in rows}

    def avg(a):
        return sum(a) / len(a) if all(ok(x) for x in a) else None
    off = avg([g[s].get("d20") for s in ("XLK", "XLY", "XLC")])
    dfn = avg([g[s].get("d20") for s in ("XLP", "XLU", "XLV")])
    od = off - dfn if ok(off) and ok(dfn) else None
    live = [r for r in rows if not r.get("na") and ok(r.get("rs"))]
    beat = [r for r in live if r["rs"] > 0]
    above50 = [r for r in live if r["ab50"]]
    rut = [g[s].get("rs") for s in ("XLF", "XLI", "XLV") if ok(g[s].get("rs"))]
    rut_rs = sum(rut) / len(rut) if rut else None
    # offense / defense ratio series, rebased to 100 (90 sessions)
    ratio, dates = None, None
    offb = [_bars_dict(store.bars(s, adj=True)) for s in ("XLK", "XLY", "XLC")]
    defb = [_bars_dict(store.bars(s, adj=True)) for s in ("XLP", "XLU", "XLV")]
    if all(offb) and all(defb):
        n = min(90, *(len(b["c"]) for b in offb + defb))
        dates = offb[0]["d"][-n:]

        def norm(b):
            c = b["c"][-n:]
            return [x / c[0] for x in c]
        o, d = [norm(b) for b in offb], [norm(b) for b in defb]
        ratio = [100 * (o[0][i] + o[1][i] + o[2][i]) / (d[0][i] + d[1][i] + d[2][i]) for i in range(n)]
    r_sma = I.last(I.sma(ratio, 20)) if ratio else None
    return {"rows": rows, "offdef": od, "spy20": I.ret(spy["c"], len(spy["c"]) - 1, 20),
            "risk_on": None if od is None else od > 0, "beat": len(beat), "live": len(live), "above50": len(above50),
            "leaders": [r["sym"] for r in beat], "rut_sectors_rs": rut_rs,
            "ratio": {"dates": dates, "vals": ratio, "sma20": r_sma, "then5": ratio[-6] if ratio and len(ratio) > 6 else None}}


# ------------------------------------------------------------------ D4e cross-asset
PAIRS = [("HYG", "TLT", "credit vs Treasuries"), ("WOOD", "GLD", "growth vs fear"), ("SPY", "XLU", "stocks vs utilities"),
         ("SPY", "TLT", "stocks vs bonds"), ("SPY", "GLD", "stocks vs gold")]


# from: OD web/market.html:706 (loadCross)
def cross_asset(store) -> dict:
    got = {}
    for s in ("HYG", "TLT", "WOOD", "GLD", "XLU", "SPY", "EEM", "AGG", "IEF"):
        b = _bars_dict(store.bars(s, adj=True)) or _bars_dict(store.bars(s))
        if b:
            got[s] = b
    if not got:
        raise LookupError("No cross-asset bars yet.")

    def mom(b):  # 13612W momentum
        if not b:
            return None
        c, i = b["c"], len(b["c"]) - 1
        if i < 252:
            return None
        return 12 * (c[i] / c[i - 21] - 1) + 4 * (c[i] / c[i - 63] - 1) + 2 * (c[i] / c[i - 126] - 1) + (c[i] / c[i - 252] - 1)
    e, a, f = mom(got.get("EEM")), mom(got.get("AGG")), mom(got.get("IEF"))
    state = None if not ok(e) or not ok(a) else "Full risk on" if e > 0 and a > 0 else \
        "50% risk on, 50% protection" if e > 0 or a > 0 else "100% crash protection"
    pairs = []
    for x, y, desc in PAIRS:
        A, B = got.get(x), got.get(y)
        if not A or not B:
            pairs.append({"pair": f"{x}/{y}", "desc": desc, "na": True})
            continue
        r = []
        for d in A["d"]:
            bv = _at(B, d)
            r.append(_at(A, d) / bv if bv else None)
        m = I.sma(r, 20)
        n = min(90, len(r))
        pairs.append({"pair": f"{x}/{y}", "desc": desc, "now": r[-1], "sma20": m[-1],
                      "above": ok(r[-1]) and ok(m[-1]) and r[-1] > m[-1], "dates": A["d"][-n:], "vals": r[-n:], "sma": m[-n:]})
    return {"pairs": pairs, "canary": {"EEM": e, "AGG": a, "IEF": f, "state": state,
            "sleeve": None if not ok(f) else "IEF (momentum positive)" if f > 0 else "cash (IEF momentum negative)"}}


# ------------------------------------------------------------------ D4f watchlist signals
KIND = {1: "Long continuation", -1: "Short continuation", 2: "Long early reversal", -2: "Short early reversal", 0: "No weekly setup"}


# from: OD web/market.html:837 (stfs)
def stfs(w: dict, d: dict) -> dict:
    cw = w["c"]
    f, m, s, h = I.ema(cw, 8), I.ema(cw, 21), I.ema(cw, 34), I.hma(cw, 15)
    kind, last_ls, last_ss, prev_l, prev_s = [], None, None, False, False
    for i in range(len(cw)):
        if f[i] is None or m[i] is None or s[i] is None or h[i] is None or i == 0 or h[i - 1] is None:
            kind.append(0)
            prev_l = prev_s = False
            continue
        up, dn = h[i] > h[i - 1], h[i] < h[i - 1]
        lc, sc = f[i] > s[i] and cw[i] > m[i] and up, f[i] < s[i] and cw[i] < m[i] and dn
        lr, sr = f[i] < s[i] and cw[i] > m[i] and up, f[i] > s[i] and cw[i] < m[i] and dn
        if lr and not prev_l:
            last_ls = i
        if sr and not prev_s:
            last_ss = i
        prev_l, prev_s = lr, sr
        kind.append(1 if lc else -1 if sc else 2 if lr and last_ls is not None and i - last_ls < 3 else
                    -2 if sr and last_ss is not None and i - last_ss < 3 else 0)

    def short_month(t):
        return datetime.fromtimestamp(t, timezone.utc).month in (4, 5, 9, 10)
    c = d["c"]
    e_f, e_s, e_m, hu = I.ema(c, 8), I.ema(c, 34), I.ema(c, 21), I.hma(c, 15)
    atr = I.rma(I.true_range(d["h"], d["l"], c), 14)
    armed = armed_bar = None
    armed_kind, out, wi = 0, {"k": 0}, 0
    for i in range(2, len(c)):
        while wi + 1 < len(w["t"]) and w["t"][wi + 1] <= d["t"][i]:
            wi += 1
        k = kind[wi - 1] if wi >= 1 and w["t"][wi] <= d["t"][i] else 0
        dr = 1 if k > 0 else -1 if k < 0 else 0
        typ = abs(k)
        weekly_ok = k != 0 and (dr != -1 or short_month(d["t"][i]))
        if hu[i] is None or hu[i - 1] is None or hu[i - 2] is None or e_m[i] is None or e_s[i] is None:
            continue
        h_up, h_dn = hu[i] > hu[i - 1], hu[i] < hu[i - 1]
        long_ok = c[i] > e_m[i] and h_up and (typ == 2 or e_f[i] > e_s[i])
        short_ok = c[i] < e_m[i] and h_dn and (typ == 2 or e_f[i] < e_s[i])
        daily_ok = weekly_ok and (long_ok if dr == 1 else short_ok)
        if armed is not None and (not daily_ok or k != armed_kind or i - armed_bar > 5):
            armed = armed_bar = None
            armed_kind = 0
        fresh = (h_up and hu[i - 1] <= hu[i - 2]) if dr == 1 else (h_dn and hu[i - 1] >= hu[i - 2])
        if daily_ok and fresh:
            armed, armed_bar, armed_kind = (d["h"][i] + 0.01 if dr == 1 else d["l"][i] - 0.01), i, k
        active = daily_ok and k == armed_kind and armed is not None
        breaking = active and i > armed_bar and (c[i] >= armed if dr == 1 else c[i] <= armed)
        dist = dr * (armed - c[i]) / atr[i] if active and atr[i] and atr[i] > 0 else None
        out = {"k": k, "weeklyOK": weekly_ok, "active": active, "breaking": breaking, "trigger": armed if active else None,
               "dist": dist, "near": bool(active and not breaking and dist is not None and 0 <= dist <= 0.5)}
        if breaking:
            armed = armed_bar = None
            armed_kind = 0
    return {**out, "weekKindLatest": kind[-1] if kind else 0, "kind_label": KIND[out["k"]]}


# from: OD web/market.html:869 (evalSymbol)
def eval_symbol(store, tv_symbol: str, spy: dict | None = None) -> dict:
    d = ohlcv(store, tv_symbol, "1D", 320)["bars"]
    w = ohlcv(store, tv_symbol, "1W", 160)["bars"]
    st, c, i = stfs(w, d), d["c"], len(d["c"]) - 1
    m, sd, r = I.sma(c, 20), I.stdev(c, 20), I.rsi(c, 14)[i]
    bb = None
    if ok(m[i]) and ok(r):
        bb = "put" if c[i] < m[i] - 2 * sd[i] and r < 30 else "call" if c[i] > m[i] + 2 * sd[i] and r > 70 else None
    rs = None
    if spy and i >= 20:
        sp0, sp20 = _at(spy, d["d"][i]), _at(spy, d["d"][i - 20])
        rs = ((c[i] / c[i - 20]) - (sp0 / sp20)) * 100 if sp0 and sp20 and c[i - 20] else None
    return {"sym": tv_symbol, "close": c[i], "stfs": st, "bb": bb, "rsi": r, "rs": rs, "label": "heuristic (Pine port)"}


DEFAULT_WATCH = ["AMEX:SPY", "NASDAQ:QQQ", "AMEX:IWM", "AMEX:XLK"]


def watchlist(store, symbols: list[str] | None = None, accounts=None) -> dict:
    """D4f. accounts: read-only hook (C1 positions/accounts); None until it lands, shown as missing."""
    spy = None
    try:
        spy = ohlcv(store, "AMEX:SPY", "1D", 320)["bars"]
    except LookupError:
        pass
    rows = []
    for s in symbols or DEFAULT_WATCH:
        try:
            rows.append(eval_symbol(store, s, spy))
        except LookupError as e:
            rows.append({"sym": s, "error": str(e)})
    return {"watch": rows, "accounts": accounts, "accounts_note": None if accounts is not None else "Accounts arrive with C1 (Positions)."}
