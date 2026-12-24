"""Stage 2: option chains for the finalists only, plus a local IV history.

TWS path (read-only, client 78, OPRA): reqSecDefOptParams picks only the target expiries
and ~8 strikes per expiry; quotes come from throttled *snapshot* requests (batches of at
most 25 contracts, so we stay far below IBKR's ~100 simultaneous market-data lines).
Yahoo path (TWS offline): yfinance chains for the same expiries; Greeks and IV are computed
locally with Black-Scholes (stdlib math.erf). Zero-bid / after-hours quotes are flagged.

Research and education only, not personal financial advice. Look-only: this module only
reads quotes. It never creates, sends, changes or cancels anything at the broker.
"""

from __future__ import annotations

import logging

import asyncio
import math
import sqlite3
from datetime import date, datetime

import numpy as np
import pandas as pd

from trading_hub.core.tws import answer

from .options_math import bs_greeks, implied_vol
from .timeutil import ET, MEL, is_session_open, now_et

AFTER_HOURS_NOTE = "After-hours / zero-bid quote — verify live in TWS"
FDA_NOTE = ("Free calendars do not carry FDA / clinical readouts, investor days or conferences: "
            "check the news before selling a short leg across one (critical on biotech).")
YAHOO_INDEX = {"SPX": "^SPX", "RUT": "^RUT", "NDX": "^NDX", "XSP": "^XSP", "VIX": "^VIX"}
TWS_INDEX = {"SPX": "CBOE", "RUT": "RUSSELL", "NDX": "NASDAQ", "XSP": "CBOE"}

log = logging.getLogger(__name__)


# from: pv scanner/options_data.py:34
def cfg(settings: dict) -> dict:
    return settings.get("options", {}) or {}


# from: pv scanner/options_data.py:38
def buckets(settings: dict) -> dict[str, tuple[int, int]]:
    b = cfg(settings).get("expiry_buckets") or {"near": [24, 45], "mid": [55, 95], "far": [110, 150]}
    return {k: (int(v[0]), int(v[1])) for k, v in b.items()}


ITM_BUCKETS = ("itm_short", "itm_leaps", "itm_held")      # v2.4.4: extra expiries for the ITM diagonal (income) only


# from: pv scanner/options_data.py:46
def itm_cfg(settings: dict) -> dict:
    return cfg(settings).get("itm_diag", {}) or {}


# from: pv scanner/options_data.py:50
def with_pinned(settings: dict, pins: dict[str, str]) -> dict:
    """v2.4.5: a settings copy that also fetches these exact expiries ({bucket_name: 'YYYY-MM-DD'})."""
    if not pins:
        return settings
    return {**settings, "options": {**cfg(settings), "pinned_expiries": {**(cfg(settings).get("pinned_expiries") or {}), **pins}}}


# from: pv scanner/options_data.py:57
def with_itm_buckets(settings: dict) -> dict:
    """v2.4.4: a settings copy whose expiry buckets add the ITM diagonal's 14-21 DTE short and 6-12 month LEAPS
    expiries. Used only for names that already pass the chart gates, so other chains cost no extra requests."""
    ic = itm_cfg(settings)
    b = dict(cfg(settings).get("expiry_buckets") or {"near": [24, 45], "mid": [55, 95], "far": [110, 150]})
    b["itm_short"] = list(ic.get("short_dte", [14, 21]))
    b["itm_leaps"] = list(ic.get("leaps_dte", [180, 365]))
    return {**settings, "options": {**cfg(settings), "expiry_buckets": b}}


# from: pv scanner/options_data.py:67
def pick_expiries(expiries: list[str], asof: date, settings: dict) -> dict[str, tuple[str, int]]:
    """{bucket: (YYYY-MM-DD, dte)} choosing the expiry nearest each bucket's centre (inside it,
    or within 10 days of its edge when the bucket is empty)."""
    out = {}
    parsed = []
    for e in expiries:
        try:
            d = pd.Timestamp(str(e)).date()
        except Exception:
            continue
        parsed.append((d.isoformat(), (d - asof).days))
    taken = set()
    # v2.4.5: pinned expiries (the logged short call of an open ITM diagonal) are fetched exactly when listed
    for name, exp in (cfg(settings).get("pinned_expiries") or {}).items():
        hit = [p for p in parsed if p[0] == str(exp)]
        if hit:
            out[name] = hit[0]
            taken.add(hit[0][0])
    for name, (lo, hi) in buckets(settings).items():
        mid = (lo + hi) / 2
        pool = [p for p in parsed if p[0] not in taken]          # v2.3 (review #12): one expiry per bucket
        inside = [p for p in pool if lo <= p[1] <= hi]
        near = inside or [p for p in pool if lo - 10 <= p[1] <= hi + 10]
        if near:
            out[name] = min(near, key=lambda p: (abs(p[1] - mid), p[0]))
            taken.add(out[name][0])
    return out


# from: pv scanner/options_data.py:96
def _num(x):
    try:
        x = float(x)
        return x if np.isfinite(x) else None
    except (TypeError, ValueError):
        return None


# from: pv scanner/options_data.py:104
def norm_row(strike, bid, ask, last, right, spot, dte, settings, iv_hint=None, greeks=None, oi=None, volume=None) -> dict:
    """One option quote with mid, stale flag, IV and Greeks (broker Greeks if given, else Black-Scholes)."""
    r = float(cfg(settings).get("rate", 0.04))
    bid, ask, last = _num(bid) or 0.0, _num(ask) or 0.0, _num(last)
    bid, ask = max(bid, 0.0), max(ask, 0.0)
    two = bid > 0 and ask > 0 and ask >= bid
    mid = (bid + ask) / 2 if two else (last if last and last > 0 else None)   # half the ask is a guess, not a price
    T = max(dte, 0.5) / 365.0
    iv = None
    if greeks and _num(greeks.get("iv")):
        iv = float(greeks["iv"])
    if iv is None and mid:
        iv = implied_vol(mid, spot, strike, T, r, right)
    if iv is None and iv_hint and 0.01 < float(iv_hint) < 5:
        iv = float(iv_hint)
    g = None
    if greeks and _num(greeks.get("delta")) is not None:
        th, vg = _num(greeks.get("theta")), _num(greeks.get("vega"))
        src = "TWS model"
        if (th is None or vg is None) and iv:
            # a missing broker theta/vega is never 0: fill it from Black-Scholes at the known IV (delta stays the broker's)
            bs = bs_greeks(spot, strike, T, r, iv, right)
            th = bs["theta"] if th is None else th
            vg = bs["vega"] if vg is None else vg
            src = "TWS model (theta/vega Black-Scholes)"
        g = {"delta": float(greeks["delta"]), "theta": th, "vega": vg, "src": src}      # theta/vega stay None when unknown
    elif iv:
        g = dict(bs_greeks(spot, strike, T, r, iv, right), src="Black-Scholes")
    return {"strike": float(strike), "bid": round(bid, 4), "ask": round(ask, 4), "mid": None if mid is None else round(mid, 4),
            "mid_src": "bid/ask" if two else ("last" if mid else "none"), "two_sided": two, "stale": not two,
            "iv": None if iv is None else round(iv, 4), "delta": None if not g else round(g["delta"], 4),
            "theta": None if not g or g["theta"] is None else round(g["theta"], 4),
            "vega": None if not g or g["vega"] is None else round(g["vega"], 4),
            "greeks_src": None if not g else g["src"], "oi": _num(oi), "volume": _num(volume)}


# from: pv scanner/options_data.py:132
def atm_iv(chain: dict, target_dte: int = 30, allow_stale: bool = False) -> float | None:
    exps = {e: v for e, v in (chain.get("expiries") or {}).items() if v.get("bucket") not in ITM_BUCKETS}   # v2.4.4
    if not exps:
        return None
    exp = min(exps, key=lambda e: abs(exps[e]["dte"] - target_dte))
    S = chain["spot"]
    vals = []
    for side in ("calls", "puts"):
        # v2.3 (review #9): stale rows (no two-sided quote: mid from `last`) never set the ATM IV
        rows = [r for r in exps[exp][side] if r.get("iv") and (r.get("two_sided") or allow_stale)]
        if rows:
            best = min(rows, key=lambda r: abs(r["strike"] - S))
            if abs(best["strike"] - S) <= 0.05 * S:
                vals.append(best["iv"])
    return round(float(np.mean(vals)) * 100, 2) if vals else None


# from: pv scanner/options_data.py:149
def _finish(chain: dict, settings: dict, now: datetime | None = None) -> dict:
    now = now or now_et()
    chain["atm_iv"] = atm_iv(chain)
    chain["atm_iv_stale"] = None if chain["atm_iv"] is not None else atm_iv(chain, allow_stale=True)   # display only
    chain["term"] = term_ivs(chain)
    zero = sum(1 for e in chain["expiries"].values() for side in ("calls", "puts") for r in e[side] if r["stale"])
    total = sum(len(e[side]) for e in chain["expiries"].values() for side in ("calls", "puts"))
    chain["after_hours"] = not is_session_open(now)
    chain["stale_share"] = round(zero / total, 3) if total else 1.0
    if chain["after_hours"] or zero:
        chain["notes"].append(f"{AFTER_HOURS_NOTE} ({zero} of {total} quotes one-sided or zero-bid"
                              f"{'; US market closed' if chain['after_hours'] else ''}).")
    chain.setdefault("fetched_at", now.astimezone(ET).isoformat(timespec="seconds"))
    chain.setdefault("fetched", f"{now.astimezone(ET):%a %d %b %H:%M} ET · {now.astimezone(MEL):%a %d %b %H:%M} Melbourne")
    return chain


# from: pv scanner/options_data.py:165
def term_ivs(chain: dict) -> dict:
    """{bucket: ATM IV %} from two-sided quotes, for the front-vs-back test (review #6)."""
    out = {}
    S = chain.get("spot") or 0
    for e, v in (chain.get("expiries") or {}).items():
        vals = []
        for side in ("calls", "puts"):
            rows = [r for r in v[side] if r.get("iv") and r.get("two_sided")]
            if rows:
                best = min(rows, key=lambda r: abs(r["strike"] - S))
                if abs(best["strike"] - S) <= 0.05 * S:
                    vals.append(best["iv"])
        if vals and v.get("bucket"):
            out[v["bucket"]] = round(float(np.mean(vals)) * 100, 2)
    return out


# from: pv scanner/options_data.py:182
def earnings_cross(chain: dict, expiry: str) -> str | None:
    e = chain.get("earnings")
    if e and e <= expiry:
        return f"Expiry {expiry} crosses earnings on {e}"
    return None


# ---------------------------------------------------------------- Yahoo

# from: pv scanner/options_data.py:191
def _is_fund(ticker: str, settings: dict) -> bool:
    from .universe import is_index_like
    return is_index_like(ticker, settings) or ticker.upper() in YAHOO_INDEX

# from: pv scanner/options_data.py:195
def _yahoo_earnings(tk) -> str | None:
    try:
        cal = tk.calendar
        ds = cal.get("Earnings Date") if isinstance(cal, dict) else None
        today = now_et().date()      # v2.5.2 (review bug 3): the US market date, not the PC's (Melbourne) date
        ds = [pd.Timestamp(d).date() for d in (ds or [])]
        ds = [d for d in ds if d >= today]
        return min(ds).isoformat() if ds else None
    except Exception:
        return None


# from: pv scanner/options_data.py:207
def yahoo_chain(ticker: str, settings: dict, spot: float | None = None, asof: date | None = None,
                yf_module=None, now: datetime | None = None) -> dict:
    if yf_module is None:
        import yfinance as yf_module  # noqa: WPS433
    sym = YAHOO_INDEX.get(ticker.upper(), ticker.upper())
    tk = yf_module.Ticker(sym)
    asof = asof or now_et().date()
    try:
        live = _num(tk.fast_info["last_price"])
    except Exception:
        live = None
    S = live or spot
    if not S:
        raise ValueError(f"{ticker}: no spot price")
    win = float(cfg(settings).get("strike_window", 0.35))
    chain = {"ticker": ticker.upper(), "spot": round(float(S), 4), "source": "Yahoo (delayed / last published)",
             "expiries": {}, "notes": [], "earnings": None if _is_fund(ticker, settings) else _yahoo_earnings(tk)}
    for bucket, (exp, dte) in pick_expiries(list(tk.options or []), asof, settings).items():
        oc = tk.option_chain(exp)
        e = {"dte": dte, "bucket": bucket, "calls": [], "puts": []}
        for side, df, right in (("calls", oc.calls, "C"), ("puts", oc.puts, "P")):
            df = df[(df["strike"] >= S * (1 - win)) & (df["strike"] <= S * (1 + win))]
            for r in df.to_dict("records"):
                e[side].append(norm_row(r["strike"], r.get("bid"), r.get("ask"), r.get("lastPrice"), right, S, dte, settings,
                                        iv_hint=r.get("impliedVolatility"), oi=r.get("openInterest"), volume=r.get("volume")))
        chain["expiries"][exp] = e
    return _finish(chain, settings, now)


# ---------------------------------------------------------------- TWS (read-only snapshots)

DELTA_TARGETS = [0.90, 0.84, 0.77, 0.70, 0.62, 0.55, 0.48, 0.40, 0.32, 0.25, 0.18, 0.12]


# from: pv scanner/options_data.py:241
def _strike_for_delta(spot: float, d: float, sigma: float, T: float, r: float) -> float:
    """Strike whose Black-Scholes call delta is d (puts: call delta - 1, so one list covers both sides)."""
    from statistics import NormalDist
    d1 = NormalDist().inv_cdf(d)
    return spot * math.exp(-d1 * sigma * math.sqrt(T) + (r + sigma * sigma / 2) * T)


# from: pv scanner/options_data.py:248
def _target_strikes(strikes: list[float], spot: float, settings: dict, dte: int | None = None,
                    sigma: float | None = None) -> list[float]:
    """v2.3 (review #13): with a volatility estimate, ~12 strikes per expiry by target delta (10-90 delta both sides),
    the same span the Yahoo path sees; without one, the fixed spot multiples of v2.2."""
    c = cfg(settings)
    mults = c.get("tws_strike_mults") or [0.85, 0.9, 0.94, 0.97, 1.0, 1.03, 1.06, 1.1]
    s = sorted({float(x) for x in strikes})
    if not s:
        return []
    if dte and sigma and sigma > 0:
        T = max(dte, 1) / 365.0
        r = float(c.get("rate", 0.04))
        mults = [_strike_for_delta(spot, d, sigma, T, r) / spot for d in (c.get("tws_delta_targets") or DELTA_TARGETS)]
    pick = []
    for m in mults:
        tgt = spot * m
        near = [x for x in s if abs(x - tgt) <= (0.01 if abs(m - 1) <= 0.03 else 0.02) * spot]
        if near and spot >= 25:
            # reqSecDefOptParams returns the union of strikes over all expiries; round strikes ($5/$10) are listed
            # on (almost) every expiry, odd ones often only on the weeklies
            k = min(near, key=lambda x: (_roundness(x), abs(x - tgt)))
        else:
            k = min(s, key=lambda x: abs(x - tgt))
        if k not in pick:
            pick.append(k)
    return sorted(pick)


# from: pv scanner/options_data.py:276
def _roundness(k: float) -> int:
    return 0 if k % 10 == 0 else 1 if k % 5 == 0 else 2 if k % 1 == 0 else 3


# from: pv scanner/options_data.py:280
def _alt_strike(strikes: list[float], k: float, taken: set) -> float | None:
    """Nearest round strike to an unlisted one, for a second qualification pass."""
    cands = [x for x in strikes if x != k and x not in taken and _roundness(x) <= 1] or \
            [x for x in strikes if x != k and x not in taken]
    return min(cands, key=lambda x: (abs(x - k), _roundness(x))) if cands else None


# from: pv scanner/options_data.py:287
def _two_sided(t) -> bool:
    return (_num(getattr(t, "bid", None)) or 0) > 0 and (_num(getattr(t, "ask", None)) or 0) > 0


SPOT_MAX_SPREAD = 0.01   # BUG-29: a stock quote wider than 1% (after hours) says little about the price


def underlying_price(t) -> tuple[float, str] | None:
    """(price, where it came from) for a stock or index: the middle of a tight quote, else the last trade, else the
    previous close. The middle of a wide after-hours quote can sit 2% away from any trade (LMT, 22 Dec 2026)."""
    if _two_sided(t) and 0 <= t.ask - t.bid <= SPOT_MAX_SPREAD * (t.ask + t.bid) / 2:
        return (t.bid + t.ask) / 2, "TWS now"
    for raw, src in ((getattr(t, "last", None), "TWS last trade"), (getattr(t, "close", None), "TWS previous close")):
        v = _num(raw)
        if v and v > 0:
            return v, src
    return None


def _spot_ready(t) -> bool:   # the previous close alone is worth waiting past: the last trade often arrives after it
    got = underlying_price(t)
    return got is not None and got[1] != "TWS previous close"


async def _wait_filled(tickers, timeout: float, ready=_two_sided, poll: float = 0.25):
    """Until every ticker is ready or the time is up. The last sleep ends on the deadline, so a slow machine still gets as
    many looks as a fast one."""
    clock = asyncio.get_running_loop().time
    end = clock() + timeout
    # v2.3 (review #4): only a two-sided quote counts; model Greeks often arrive before the quotes
    while not all(ready(t) for t in tickers) and (left := end - clock()) > 0:
        await asyncio.sleep(min(poll, left))


# from: pv scanner/options_data.py:299
async def _tws_chain_async(settings, ib, ticker, spot_hint=None, asof=None, classes=None, stats=None, hv=None):
    """Read-only snapshot chain over the shared, already-connected `ib` (core/tws.py client 50).
    PV connected its own client 78 here; the hub never opens a second connection."""
    if classes is None:
        from ib_async import Index, Option, Stock  # noqa: WPS433 (lazy import)
    else:
        Index, Option, Stock = classes
    c = cfg(settings)
    batch_n = min(25, int(c.get("tws_batch", 25)))
    stats = stats if stats is not None else {}
    stats.update(batches=[], max_open=0, snapshot_flags=[])
    ib.reqMarketDataType(int(c.get("tws_market_data_type", 2)))     # 2 = live, frozen after the close
    sym = ticker.upper()
    und = Index(sym, TWS_INDEX[sym], "USD") if sym in TWS_INDEX else Stock(sym.replace("-", " "), "SMART", "USD")
    q = await answer(ib.qualifyContractsAsync(und), ticker)
    und = q[0] if q else und
    ut = ib.reqMktData(und, "", snapshot=True, regulatorySnapshot=False)
    stats["snapshot_flags"].append(True)
    await _wait_filled([ut], float(c.get("tws_snapshot_wait", 4)), _spot_ready)   # indexes have no bid/ask
    spot, spot_src = underlying_price(ut) or (spot_hint, None)
    if not spot:
        raise ValueError(f"{ticker}: no underlying price from TWS")
    params = await answer(ib.reqSecDefOptParamsAsync(und.symbol, "", und.secType, und.conId), f"{ticker} expiries")
    params = [p for p in params if p.exchange in ("SMART", "CBOE")] or list(params)
    if sym in TWS_INDEX:
        params = [p for p in params if p.tradingClass == sym] or params
    par = max(params, key=lambda p: len(p.expirations))
    asof = asof or now_et().date()
    chosen = pick_expiries(sorted(par.expirations), asof, settings)
    contracts = []
    for bucket, (exp, dte) in chosen.items():
        sigma = (float(hv) / 100 * 1.1) if hv else None
        for k in _target_strikes(par.strikes, spot, settings, dte=dte, sigma=sigma):
            for right in ("C", "P"):
                contracts.append((bucket, exp, dte, k, right,
                                  Option(und.symbol, exp.replace("-", ""), k, right, "SMART", tradingClass=par.tradingClass)))
    async def qualify(items):
        good = []
        for i in range(0, len(items), 50):
            chunk = items[i:i + 50]
            got = await answer(ib.qualifyContractsAsync(*[x[-1] for x in chunk]), f"{ticker} option contracts", 60)
            ok = {id(g) for g in got if getattr(g, "conId", 0)}
            good += [x for x in chunk if id(x[-1]) in ok]
        return good

    qualified = await qualify(contracts)
    failed = [x for x in contracts if x not in qualified]
    stats["unlisted"] = len(failed)
    if failed:                    # strike not listed on that expiry: try the nearest round strike once
        all_k = sorted({float(k) for k in par.strikes})
        taken = {(x[1], x[4]): set() for x in contracts}
        for x in qualified:
            taken[(x[1], x[4])].add(x[3])
        alts = []
        for bucket, exp, dte, k, right, _c in failed:
            k2 = _alt_strike(all_k, k, taken[(exp, right)])
            if k2 is not None:
                taken[(exp, right)].add(k2)
                alts.append((bucket, exp, dte, k2, right,
                             Option(und.symbol, exp.replace("-", ""), k2, right, "SMART", tradingClass=par.tradingClass)))
        got2 = await qualify(alts)
        stats["substituted"] = len(got2)
        qualified += got2
    quotes = []
    for i in range(0, len(qualified), batch_n):
        chunk = qualified[i:i + batch_n]
        stats["batches"].append(len(chunk))
        tks = []
        for x in chunk:
            tks.append(ib.reqMktData(x[-1], "", snapshot=True, regulatorySnapshot=False))
            stats["snapshot_flags"].append(True)
        stats["max_open"] = max(stats["max_open"], len(tks))
        await _wait_filled(tks, float(c.get("tws_snapshot_wait", 4)))
        for x, t in zip(chunk, tks):
            quotes.append((x, t))
            try:
                ib.cancelMktData(x[-1])      # snapshots end on their own; this frees the line either way
            except Exception:
                pass
    chain = {"ticker": sym, "spot": round(float(spot), 4), "spot_src": spot_src, "source": "TWS (OPRA, read-only snapshot)",
             "expiries": {}, "notes": [], "earnings": None,
             # the latest any of its quotes is: 1 live, 2 frozen, 3 and 4 delayed; None when TWS didn't say it of one of them (ticket_prices names it)
             "mdt": None if not (kinds := [getattr(t, "marketDataType", None) for _, t in quotes]) or not all(kinds) else max(int(m) for m in kinds)}
    for (bucket, exp, dte, k, right, _c), t in quotes:
        mg = getattr(t, "modelGreeks", None)
        g = None
        if mg is not None:
            g = {"iv": getattr(mg, "impliedVol", None), "delta": getattr(mg, "delta", None),
                 "theta": getattr(mg, "theta", None), "vega": getattr(mg, "vega", None)}
        e = chain["expiries"].setdefault(exp, {"dte": dte, "bucket": bucket, "calls": [], "puts": []})
        e["calls" if right == "C" else "puts"].append(
            norm_row(k, getattr(t, "bid", None), getattr(t, "ask", None), getattr(t, "last", None) or getattr(t, "close", None),
                     right, spot, dte, settings, greeks=g, volume=getattr(t, "volume", None)))
    for e in chain["expiries"].values():
        e["calls"].sort(key=lambda r: r["strike"])
        e["puts"].sort(key=lambda r: r["strike"])
    return chain


# from: pv scanner/options_data.py:409
def tws_chain(ticker: str, settings: dict, tws, spot_hint=None, classes=None, stats=None, hv=None) -> dict:
    """Run the read-only snapshot loader on the shared connection's event loop (`tws` is a data.TwsReader)."""
    chain = tws.run(_tws_chain_async(settings, tws.ib, ticker, spot_hint, None, classes, stats, hv),
                    float(cfg(settings).get("tws_chain_timeout", 90)))
    return _finish(chain, settings)


# ---------------------------------------------------------------- synthetic (DEMO mode / tests)

# from: pv scanner/options_data.py:432
def synthetic_chain(ticker: str, spot: float, hv: float | None, settings: dict, asof: date | None = None,
                    spread_pct: float = 0.03) -> dict:
    """Black-Scholes-priced chain for DEMO mode (not market data)."""
    asof = asof or now_et().date()
    base = max(0.12, (hv or 30) / 100 * 1.05)
    step = 1.0 if spot < 50 else (2.5 if spot < 150 else (5.0 if spot < 600 else 10.0))
    strikes = np.arange(math.floor(spot * 0.7 / step) * step, spot * 1.3 + step, step)
    chain = {"ticker": ticker.upper(), "spot": round(float(spot), 4), "source": "DEMO (synthetic, not market data)",
             "expiries": {}, "notes": ["Synthetic option chain for DEMO mode: Black-Scholes prices, not quotes."], "earnings": None}
    r = float(cfg(settings).get("rate", 0.04))
    from .options_math import bs_price
    for bucket, (lo, hi) in buckets(settings).items():
        dte = int((lo + hi) / 2)
        exp = (pd.Timestamp(asof) + pd.Timedelta(days=dte)).date().isoformat()
        e = {"dte": dte, "bucket": bucket, "calls": [], "puts": []}
        # v2.4.5: short-dated expiries list finer strikes (as real weeklies do), so delta bands can be met
        ks = strikes if dte >= 25 else np.arange(math.floor(spot * 0.85 / (step / 5)) * (step / 5), spot * 1.15, step / 5)
        for K in ks:
            iv = base * (1 + 0.6 * max(0.0, 1 - K / spot))
            for side, right in (("calls", "C"), ("puts", "P")):
                px = bs_price(spot, K, dte / 365, r, iv, right)
                half = max(0.02, px * spread_pct / 2)
                e[side].append(norm_row(K, max(0.0, round(px - half, 2)), round(px + half, 2), px, right, spot, dte, settings))
        chain["expiries"][exp] = e
    return _finish(chain, settings)


# from: pv scanner/options_data.py:459
def from_raw_json(raw: dict, ticker: str, settings: dict) -> dict:
    """Chain from the saved playbook file (live_chains_raw_*.json format), for tests and replays."""
    t = raw["tickers"][ticker]
    S = float(t["spot_regular_close"])
    asof = pd.Timestamp(raw["asof_session"]).date()
    exps = raw["chains"][ticker]
    chosen = pick_expiries(list(exps), asof, settings)
    chain = {"ticker": ticker, "spot": S, "source": f"Yahoo saved {raw['asof_session']} close", "expiries": {}, "notes": [],
             "earnings": t.get("earnings")}
    win = float(cfg(settings).get("strike_window", 0.35))
    for bucket, (exp, dte) in chosen.items():
        e = {"dte": dte, "bucket": bucket, "calls": [], "puts": []}
        for side, right in (("calls", "C"), ("puts", "P")):
            for r in exps[exp][side]:
                if S * (1 - win) <= r["strike"] <= S * (1 + win):
                    e[side].append(norm_row(r["strike"], r.get("bid"), r.get("ask"), r.get("lastPrice"), right, S, dte, settings,
                                            iv_hint=r.get("impliedVolatility"), oi=r.get("openInterest"), volume=r.get("volume")))
        chain["expiries"][exp] = e
    close_et = pd.Timestamp(raw["asof_session"] + " 16:05").tz_localize(ET).to_pydatetime()
    return _finish(chain, settings, close_et)


# ---------------------------------------------------------------- loader

# from: pv scanner/options_data.py:483
def load_chain(ticker: str, settings: dict, spot: float | None = None, hv: float | None = None, tws=None,
               demo: bool = False, loaders: dict | None = None) -> dict:
    """TWS when the shared read-only reader is given, else Yahoo; DEMO uses a synthetic chain. Errors fall through to Yahoo."""
    loaders = loaders or {}
    if demo:
        return loaders.get("demo", synthetic_chain)(ticker, spot, hv, settings)
    notes = []
    if tws:
        try:
            fn = loaders.get("tws")
            ch = fn(ticker, settings, tws, spot) if fn else tws_chain(ticker, settings, tws, spot, hv=hv)
            ch = fill_earnings(ch, ticker, settings, loaders.get("earnings"))
            return _div(ch, ticker, settings, loaders)
        except Exception as e:  # never let TWS trouble block the free path
            notes.append(f"TWS option snapshot failed ({type(e).__name__}: {e}); using Yahoo.")
    ch = loaders.get("yahoo", yahoo_chain)(ticker, settings, spot)
    ch["notes"] = notes + ch["notes"]
    ch = fill_earnings(ch, ticker, settings, loaders.get("earnings"))
    return _div(ch, ticker, settings, loaders)


# ---------------------------------------------------------------- v2.4.4: next ex-dividend date (Yahoo, cached daily)

_DIV_LOCK = __import__("threading").Lock()


# from: pv scanner/options_data.py:509
def _yahoo_dividend(tk, today: date, fund: bool = False) -> dict:
    """{'ex_div': 'YYYY-MM-DD' | None, 'amount': last cash dividend per share, 'status': known | estimated | none | unknown,
    'src': ...}. The calendar's ex-date when it is today or later; otherwise the last ex-date plus the usual gap."""
    out = {"ex_div": None, "amount": None, "status": "unknown", "src": "Yahoo dividend data unavailable"}
    try:
        divs = tk.dividends
    except Exception:
        return out
    if divs is None or len(divs) == 0:
        return {**out, "status": "none", "src": "Yahoo: no cash dividends on record"}
    days = [pd.Timestamp(x).date() for x in divs.index]
    amount = round(float(divs.iloc[-1]), 4)
    cal_ex = None
    if not fund:                    # ETFs have no Yahoo calendar (404)
        try:
            cal = tk.calendar
            v = cal.get("Ex-Dividend Date") if isinstance(cal, dict) else None
            cal_ex = pd.Timestamp(v).date() if v else None
        except Exception:
            cal_ex = None
    if cal_ex and cal_ex >= today:
        return {"ex_div": cal_ex.isoformat(), "amount": amount, "status": "known", "src": "Yahoo calendar"}
    last = days[-1]
    if (today - last).days > 400:
        return {**out, "status": "none", "src": f"Yahoo: last dividend {last} (over a year ago)"}
    recent = days[-6:]
    gaps = [(b - a).days for a, b in zip(recent, recent[1:])]
    gap = int(min(370, max(25, float(np.median(gaps))))) if gaps else 91
    nxt = last
    while nxt < today:
        nxt = nxt + pd.Timedelta(days=gap).to_pytimedelta()
    return {"ex_div": nxt.isoformat(), "amount": amount, "status": "estimated",
            "src": f"estimated: last ex-date {last} + the usual {gap}-day gap"}


# from: pv scanner/options_data.py:544
def yahoo_dividend(ticker: str, settings: dict, today: date | None = None) -> dict:
    """Cached once per ticker per day in cache/meta/dividends.json."""
    import json

    from .paths import cache_dir
    today = today or now_et().date()
    t = ticker.upper()
    if t in YAHOO_INDEX:
        return {"ex_div": None, "amount": None, "status": "none", "src": "cash-settled index: no dividend, no early assignment"}
    f = cache_dir(settings) / "meta" / "dividends.json"
    with _DIV_LOCK:
        try:
            cache = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
        hit = cache.get(t)
        if hit and hit.get("day") == today.isoformat():
            return {k: v for k, v in hit.items() if k != "day"}
    import yfinance as yf  # noqa: WPS433
    info = _yahoo_dividend(yf.Ticker(t), today, fund=_is_fund(t, settings))
    if info["status"] != "unknown":
        with _DIV_LOCK:
            try:
                cache = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                cache = {}
            cache[t] = {**info, "day": today.isoformat()}
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(cache, indent=1))
    return info


# from: pv scanner/options_data.py:575
def fill_dividend(chain: dict, ticker: str, settings: dict, fetcher=None) -> dict:
    """v2.4.4: chain['dividend'] for the ex-dividend CHECK on short in-the-money calls (early-assignment risk)."""
    if chain.get("dividend"):
        return chain
    try:
        chain["dividend"] = (fetcher or (lambda t: yahoo_dividend(t, settings)))(ticker)
    except Exception as e:
        chain["dividend"] = {"ex_div": None, "amount": None, "status": "unknown", "src": f"lookup failed ({type(e).__name__})"}
    d = chain["dividend"]
    if d["status"] in ("known", "estimated"):
        chain.setdefault("notes", []).append(f"Next ex-dividend {d['ex_div']} ({d['src']}), last dividend {d['amount']:g}.")
    elif d["status"] == "unknown":
        chain.setdefault("notes", []).append("Ex-dividend date unknown: check it before holding a short in-the-money call.")
    return chain


# ---------------------------------------------------------------- v2.4.5: VIX / VXN / RVX rank for SPY / QQQ / IWM

_VI_LOCK = __import__("threading").Lock()


# from: pv scanner/options_data.py:596
def vol_index_rank(sym: str, settings: dict, today: date | None = None, closes: list[float] | None = None) -> dict:
    """{'sym', 'level', 'pctile' (v2.4.6: share of the previous 252 closes that were LOWER, 0-100; the old min-max rank
    jumped to ~15 for VIX 17 after one spike to 45), 'rank' (same value, kept for older callers), 'n'}. Yahoo daily
    history, cached per day in cache/meta/vol_index.json. `closes` injects a series (tests / demo)."""
    import json
    out = {"sym": sym, "level": None, "pctile": None, "rank": None, "n": 0}
    today = today or now_et().date()
    fetched = closes is None
    if closes is None:
        from .paths import cache_dir
        f = cache_dir(settings) / "meta" / "vol_index.json"
        with _VI_LOCK:
            try:
                cache = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                cache = {}
            hit = cache.get(sym)
            if hit and hit.get("day") == today.isoformat():
                return {k: v for k, v in hit.items() if k != "day"}
        try:
            import yfinance as yf  # noqa: WPS433
            df = yf.Ticker(sym).history(period="14mo", auto_adjust=False)
            closes = [float(x) for x in df["Close"].dropna().tolist()]
        except Exception:
            return out
    h = [x for x in (closes or []) if x and np.isfinite(x)][-253:]
    if len(h) < 60:
        return {**out, "n": len(h)}
    lvl, prev = h[-1], h[:-1]
    pct = round(sum(1 for x in prev if x < lvl) / len(prev) * 100, 0)
    out.update(level=round(lvl, 2), pctile=pct, rank=pct, n=len(h))
    if not fetched:
        return out
    try:
        from .paths import cache_dir
        f = cache_dir(settings) / "meta" / "vol_index.json"
        with _VI_LOCK:
            try:
                cache = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                cache = {}
            cache[sym] = {**out, "day": today.isoformat()}
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(cache, indent=1))
    except Exception:  # noqa: BLE001 - only the day cache is lost; the result is returned (BUG-12)
        log.warning("options day cache not written", exc_info=True)
    return out


# from: pv scanner/options_data.py:645
def _div(ch, ticker, settings, loaders):
    """Injected loaders (tests / replays) without a 'dividend' fetcher skip the lookup (no network in tests)."""
    if loaders and "dividend" not in loaders:
        return ch
    return fill_dividend(ch, ticker, settings, (loaders or {}).get("dividend"))


# from: pv scanner/options_data.py:652
def yahoo_earnings(ticker: str) -> str | None:
    import yfinance as yf  # noqa: WPS433
    return _yahoo_earnings(yf.Ticker(YAHOO_INDEX.get(ticker.upper(), ticker.upper())))


# from: pv scanner/options_data.py:657
def fill_earnings(chain: dict, ticker: str, settings: dict, fetcher=None) -> dict:
    """v2.3 (review #1): TWS chains carry no earnings date, so look it up (Yahoo calendar). A stock whose date
    stays unknown gets chain['earnings_unknown'] = True, which turns every card into a CHECK."""
    if _is_fund(ticker, settings):
        chain["earnings_unknown"] = False
        return chain
    if not chain.get("earnings"):
        try:
            chain["earnings"] = (fetcher or yahoo_earnings)(ticker)
        except Exception:
            chain["earnings"] = None
        if chain.get("earnings"):
            chain.setdefault("notes", []).append(f"Earnings date {chain['earnings']} from the Yahoo calendar.")
    chain["earnings_unknown"] = not chain.get("earnings")
    if chain["earnings_unknown"]:
        chain.setdefault("notes", []).append("Earnings date unknown: check it before selling premium across a report.")
    return chain


# ---------------------------------------------------------------- IV history (data/journal.sqlite)

# from: pv scanner/options_data.py:678
def _con(settings: dict) -> sqlite3.Connection:
    """v2.4 (re-review C): iv_hist is keyed by (date, ticker, family) so a Yahoo sweep row and a TWS finalist row for
    the same day live side by side instead of overwriting each other. v2.3's iv_history rows are copied over once."""
    from .store import connect
    con = connect(settings)     # the app DB; iv_hist is created by the stocks:1 migration
    old = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='iv_history'").fetchone()
    if old and not con.execute("SELECT 1 FROM iv_hist LIMIT 1").fetchone():
        rows = con.execute("SELECT date, ticker, atm_iv, hv20, hv60, source FROM iv_history").fetchall()
        with con:
            con.executemany("INSERT OR IGNORE INTO iv_hist VALUES (?,?,?,?,?,?,?)",
                            [(d, t, source_family(src), iv, h20, h60, src) for d, t, iv, h20, h60, src in rows])
    return con


# from: pv scanner/options_data.py:694
def save_iv(settings: dict, day: str, ticker: str, iv: float | None, hv20: float | None, hv60: float | None, source: str) -> None:
    if iv is None or "DEMO" in source:
        return
    con = _con(settings)
    with con:
        con.execute("INSERT OR REPLACE INTO iv_hist VALUES (?,?,?,?,?,?,?)",
                    (day, ticker.upper(), source_family(source), iv, hv20, hv60, source))
    con.close()


# from: pv scanner/options_data.py:704
def iv_on(settings: dict, day: str, ticker: str, family: str = "Yahoo") -> float | None:
    """The saved ATM IV of one family on one day (e.g. today's Yahoo sweep value), else None."""
    con = _con(settings)
    r = con.execute("SELECT atm_iv FROM iv_hist WHERE date=? AND ticker=? AND family=?", (day, ticker.upper(), family)).fetchone()
    con.close()
    return r[0] if r else None


# from: pv scanner/options_data.py:712
def source_family(source: str | None) -> str:
    s = (source or "").upper()
    return "TWS" if "TWS" in s else ("Yahoo" if "YAHOO" in s else "other")


# from: pv scanner/options_data.py:717
def iv_last_date(settings: dict, ticker: str) -> str | None:
    """Date (YYYY-MM-DD, ET) of the newest saved daily IV for a ticker, or None (14 Dec: the desk page shows how old it is)."""
    con = _con(settings)
    row = con.execute("SELECT MAX(date) FROM iv_hist WHERE ticker=? AND atm_iv IS NOT NULL", [ticker.upper()]).fetchone()
    con.close()
    return str(row[0])[:10] if row and row[0] else None


def iv_series(settings: dict, ticker: str, family: str | None = None, before: str | None = None) -> list[float]:
    """Saved daily ATM IVs (oldest first) of one source family (TWS model IV and Yahoo Black-Scholes IV differ).
    v2.4: no silent fall-back to other families; `before` excludes that day and later (today is the value being ranked)."""
    con = _con(settings)
    q, args = "SELECT atm_iv FROM iv_hist WHERE ticker=?", [ticker.upper()]
    if family is not None:
        q += " AND family=?"
        args.append(family)
    if before:
        q += " AND date<?"
        args.append(before)
    rows = con.execute(q + " ORDER BY date", args).fetchall()
    con.close()
    return [r[0] for r in rows if r[0] is not None]


# from: pv scanner/options_data.py:733
def rank_inputs(settings: dict, ticker: str, day: str, chain_iv: float | None, chain_source: str | None) -> tuple:
    """v2.4 (re-review C): rank on the Yahoo sweep history, the only daily series kept for every name.
    Returns (value_to_rank, history, note). On a TWS chain, today's Yahoo sweep value is ranked when it exists;
    otherwise the TWS IV is ranked against Yahoo history and the basis says so."""
    hist = iv_series(settings, ticker, "Yahoo", before=day)
    if source_family(chain_source) == "Yahoo" or chain_iv is None:
        return chain_iv, hist, ""
    y = iv_on(settings, day, ticker, "Yahoo")
    if y is not None:
        return y, hist, f" (ranked on today's Yahoo sweep IV {y:.1f}; TWS IV {chain_iv:.1f} shown)"
    return chain_iv, hist, " (TWS IV ranked against Yahoo sweep history: run the IV sweep for a like-for-like rank)"


# from: pv scanner/options_data.py:746
def iv_regime(iv: float | None, hv20: float | None, history: list[float] | None = None, settings: dict | None = None,
              hv60: float | None = None, earnings_in_near: str | None = None, rank_iv: float | None = None,
              rank_note: str = "") -> dict:
    """Cheap / Normal / Rich. `rank_iv` (v2.4): the value ranked against `history` when it comes from another source.

    v2.3 (review #7 and answer 5):
    - with 20-119 saved days: "20-day IV percentile" (share of saved days below today's IV), labelled as such;
    - with 120+ saved days: IV Rank over the last 252 saved days;
    - before that: IV / max(HV20, HV60) with Cheap < 0.95, Rich > 1.30 (stock IV usually sits 10-20% above realised);
    - no regime label at all when earnings fall inside the near expiry (pre-earnings IV is not "rich", it is event IV).
    """
    c = cfg(settings or {})
    hist = [h for h in (history or []) if h is not None]
    hv_ref = max([h for h in (hv20, hv60) if h] or [0]) or None
    out = {"iv": iv, "hv20": hv20, "hv60": hv60, "hv_ref": hv_ref, "ratio": None, "rank": None, "pctile": None,
           "n_hist": len(hist)}
    if iv is None:
        return {**out, "regime": "Unknown", "basis": "no implied volatility (no two-sided ATM quote)"}
    if hv_ref:
        out["ratio"] = round(iv / hv_ref, 2)
    if earnings_in_near:
        return {**out, "regime": "Earnings", "basis": f"No IV regime: earnings {earnings_in_near} fall inside the near expiry, "
                                                      "so IV is event-inflated. Debit structures only; no premium selling."}
    n_min, n_rank = int(c.get("iv_rank_min_days", 20)), int(c.get("iv_rank_full_days", 120))
    rv = iv if rank_iv is None else rank_iv
    if len(hist) >= n_rank:
        h = hist[-252:]
        lo, hi = min(h + [rv]), max(h + [rv])
        rank = 50.0 if hi == lo else (rv - lo) / (hi - lo) * 100
        out["rank"] = round(rank, 0)
        # v2.4.6 (review): the ITM diagonal's IV gate uses the percentile (share of saved days lower) at every history length
        out["pctile"] = round(sum(1 for x in h if x < rv) / len(h) * 100, 0)
        reg = "Cheap" if rank < 30 else ("Rich" if rank > 70 else "Normal")
        return {**out, "regime": reg, "basis": f"IV Rank {rank:.0f} over {len(h)} saved days{rank_note}"}
    if len(hist) >= n_min:
        pct = sum(1 for x in hist if x < rv) / len(hist) * 100
        out["pctile"] = round(pct, 0)
        reg = "Cheap" if pct < 30 else ("Rich" if pct > 70 else "Normal")
        return {**out, "regime": reg, "basis": f"{len(hist)}-day IV percentile {pct:.0f} (IV Rank after {n_rank} saved days){rank_note}"}
    if out["ratio"] is None:
        return {**out, "regime": "Unknown", "basis": "no realised volatility"}
    cheap, rich = float(c.get("iv_cheap", 0.95)), float(c.get("iv_rich", 1.30))
    reg = "Cheap" if out["ratio"] < cheap else ("Rich" if out["ratio"] > rich else "Normal")
    which = "HV20" if hv_ref == hv20 else "HV60"
    return {**out, "regime": reg, "basis": f"IV/{which} {out['ratio']:.2f} (vs the higher of HV20/HV60; Cheap < {cheap}, "
                                          f"Rich > {rich}); IV percentile starts after {n_min} saved days ({len(hist)} so far)"}


# from: pv scanner/options_data.py:794
def near_earnings(chain: dict) -> str | None:
    """Earnings date if it falls on or before the near-bucket expiry."""
    e = chain.get("earnings")
    if not e:
        return None
    near = [x for x, v in (chain.get("expiries") or {}).items() if v.get("bucket") == "near"]
    exp = near[0] if near else (min(chain["expiries"]) if chain.get("expiries") else None)
    return e if exp and e <= exp else None


# ---------------------------------------------------------------- v2.3: ATM IV sweep for the whole options universe

# from: pv scanner/options_data.py:806
def yahoo_atm_iv(ticker: str, settings: dict, spot: float | None = None, yf_module=None) -> tuple[float | None, str]:
    """ATM IV (%) from the expiry nearest 30 DTE, two-sided quotes only. Light: one expiry, strikes near spot."""
    if yf_module is None:
        import yfinance as yf_module  # noqa: WPS433
    tk = yf_module.Ticker(YAHOO_INDEX.get(ticker.upper(), ticker.upper()))
    try:
        S = _num(tk.fast_info["last_price"]) or spot
    except Exception:
        S = spot
    if not S:
        return None, "no spot"
    asof = now_et().date()
    exps = []
    for e in tk.options or []:
        try:
            exps.append((e, (pd.Timestamp(e).date() - asof).days))
        except (ValueError, TypeError):  # an expiry Yahoo lists that isn't a date is skipped (BUG-12 sweep)
            pass
    exps = [x for x in exps if x[1] >= 7]
    if not exps:
        return None, "no usable chain: no expiries"
    exp, dte = min(exps, key=lambda x: abs(x[1] - 30))
    oc = tk.option_chain(exp)
    ch = {"spot": S, "expiries": {exp: {"dte": dte, "bucket": "near", "calls": [], "puts": []}}}
    for side, df, right in (("calls", oc.calls, "C"), ("puts", oc.puts, "P")):
        df = df[(df["strike"] >= S * 0.95) & (df["strike"] <= S * 1.05)]
        for r in df.to_dict("records"):
            ch["expiries"][exp][side].append(norm_row(r["strike"], r.get("bid"), r.get("ask"), r.get("lastPrice"), right, S,
                                                      dte, settings))
    iv = atm_iv(ch)
    if iv is not None:
        return iv, "Yahoo BS (sweep)"
    # v2.4.2 (re-review F): tell a chain with nothing near the money (permanent today) from a momentary one-sided
    # ATM quote (retry later)
    if not any(ch["expiries"][exp][s] for s in ("calls", "puts")):
        return None, "no usable chain: no strikes near spot"
    return None, "one-sided ATM quotes"


# from: pv scanner/options_data.py:845
def iv_sweep(tickers: list[str], settings: dict, day: str, hv: dict | None = None, spots: dict | None = None,
             fetch=None, progress=None, pause: float = 0.3) -> dict:
    """Save one ATM IV per ticker per day for the whole options universe (review #7), source-tagged.
    Skips tickers already saved today. Returns {'saved', 'skipped', 'failed', 'secs'}."""
    from .iv_auto import options_run
    with options_run():          # v2.4.2: the background sweep pauses while this manual / CLI sweep runs
        return _iv_sweep(tickers, settings, day, hv, spots, fetch, progress, pause)


# from: pv scanner/options_data.py:854
def _iv_sweep(tickers, settings, day, hv, spots, fetch, progress, pause) -> dict:
    import time as _t
    t0 = _t.time()
    con = _con(settings)
    have = {r[0] for r in con.execute("SELECT ticker FROM iv_hist WHERE date=? AND family='Yahoo'", (day,)).fetchall()}
    con.close()
    saved = skipped = 0
    failed = []
    todo = [t for t in tickers if t.upper() not in have]
    skipped = len(tickers) - len(todo)
    for n, t in enumerate(todo, 1):
        try:
            iv, src = (fetch or yahoo_atm_iv)(t, settings, (spots or {}).get(t))
            if iv is not None:
                h20, h60 = ((hv or {}).get(t) or (None, None))
                save_iv(settings, day, t, iv, h20, h60, src)
                saved += 1
            else:
                failed.append(f"{t}: {src}")
        except Exception as e:
            failed.append(f"{t}: {type(e).__name__}")
        if progress:
            progress(n / max(1, len(todo)), f"IV sweep {t}")
        if pause and fetch is None:
            _t.sleep(pause)
    return {"saved": saved, "skipped": skipped, "failed": failed, "secs": round(_t.time() - t0, 1)}
