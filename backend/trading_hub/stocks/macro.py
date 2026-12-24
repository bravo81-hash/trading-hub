"""Macro and commodity ETFs, the support-pullback setup, and how concentrated the book is (docs/research/MACRO.md).

Advice only: nothing here builds an order. Every rule carries a tag: `tested` (weekly bars, both halves of the sample)
or `judgement` (a reasoned default that the data did not test or did not support).

What the research found (research/macro_bt, 5 Dec 2026):
- Buying a pullback to long-term support (the 200-week average or a prior major low) while the weekly trend is down has
  NO edge on its own: on 24 macro ETFs since 2006 a 26-week hold made −0.8% a trade against +2.6% for buying any week;
  on 614 stocks and sector ETFs 2017-26 it also lagged buying any week. Stops cut the worst losses, they don't add edge.
- What did work on the same macro ETFs is the plain trend rule: buy a weekly close above a rising 40-week average, sell
  a weekly close below it. +2.3% a trade (2006-15 +2.9, 2016-26 +1.9), small losses (worst 5% −7.6%), 28% winners.
- Macro drivers (dollar, real yields, copper/gold, gold/silver, 10-year yield) did not separate good trades from bad
  ones in both halves. They are context only and never set size or exits, the same finding as the stock exits work.

So a support pullback is a small starter that earns full size only when the trend rule turns on. Size comes from
dollars at the stop and from how much the position adds to what the book already holds.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from trading_hub.core import clock

EVIDENCE = ("Weekly bars from Yahoo (adjusted). Macro: 24 ETFs, 2006-2026, split 2006-15 / 2016-26. Stocks: PV's 614 "
            "tickers incl. 17 sector/index ETFs, 2017-26, survivor-biased (today's lists). 0.10% round-trip cost. "
            "research/macro_bt.")

# ticker -> (name, group). One liquid ETF per exposure, all with options.
UNIVERSE: dict[str, tuple[str, str]] = {
    "GLD": ("Gold", "precious"), "SLV": ("Silver", "precious"), "GDX": ("Gold miners", "precious"), "PPLT": ("Platinum", "precious"),
    "CPER": ("Copper", "industrial"), "DBB": ("Base metals", "industrial"),
    "USO": ("Crude oil", "energy"), "UNG": ("Natural gas", "energy"), "XLE": ("Energy stocks", "energy"), "XOP": ("Oil & gas producers", "energy"),
    "DBA": ("Agriculture", "broad"), "DBC": ("Broad commodities", "broad"),
    "TLT": ("20+ yr Treasuries", "rates"), "IEF": ("7-10 yr Treasuries", "rates"), "TIP": ("TIPS (real yields)", "rates"),
    "UUP": ("US dollar", "usd"), "FXE": ("Euro", "fx"), "FXY": ("Japanese yen", "fx"), "FXA": ("Australian dollar", "fx"),
    "EEM": ("Emerging markets", "em"), "FXI": ("China large caps", "em"), "EWZ": ("Brazil", "em"),
    "XLU": ("Utilities", "rate_eq"), "VNQ": ("US real estate", "rate_eq"),
}
GROUPS: dict[str, dict] = {
    "precious": {"label": "Precious metals", "drivers": [("usd", -1), ("tip", 1), ("au_ag", -1)],
                 "why": "Gold and silver rise when real yields and the dollar fall; central-bank buying and the Fed path move both. "
                        "Silver also needs industrial demand and usually follows gold's lead (gold/silver ratio falling)."},
    "industrial": {"label": "Industrial metals", "drivers": [("usd", -1), ("cu_au", 1), ("spy", 1)],
                   "why": "Copper and base metals follow global growth and China: copper/gold rising and stocks in an uptrend help; a strong dollar hurts."},
    "energy": {"label": "Energy", "drivers": [("usd", -1), ("cu_au", 1)],
               "why": "Oil follows supply (OPEC, inventories) and growth; a weaker dollar helps. Natural gas is mostly weather and storage."},
    "broad": {"label": "Agriculture & broad", "drivers": [("usd", -1), ("cu_au", 1)],
              "why": "Broad baskets follow the dollar and global growth; grains add weather and harvest seasons."},
    "rates": {"label": "Treasuries", "drivers": [("tnx", -1), ("spy", -1)],
              "why": "Bond prices rise when yields fall: slowing growth, falling inflation, Fed cuts, or a flight to safety when stocks fall."},
    "usd": {"label": "US dollar", "drivers": [("tnx", 1), ("spy", -1)],
            "why": "The dollar rises with US yields relative to the rest of the world and in risk-off scares."},
    "fx": {"label": "Currencies", "drivers": [("usd", -1), ("tnx", -1)],
           "why": "Each is the mirror of the dollar. The yen rises when US yields fall and in risk-off; the Aussie dollar follows "
                  "copper, China and stocks."},
    "em": {"label": "Emerging markets", "drivers": [("usd", -1), ("cu_au", 1), ("spy", 1)],
           "why": "EM stocks need a weaker dollar and global growth; they fall with US stocks in a sell-off."},
    "rate_eq": {"label": "Rate-sensitive stocks", "drivers": [("tnx", -1), ("spy", 1)],
                "why": "Utilities and REITs are bond proxies: falling yields help, but they are still stocks."},
}
# driver key -> (label, series spec, what "up" means)
DRIVERS: dict[str, tuple[str, str]] = {
    "usd": ("US dollar (DXY)", "DX-Y.NYB"),
    "tip": ("TIPS price (up = real yields falling)", "TIP"),
    "tnx": ("10-year yield", "^TNX"),
    "cu_au": ("Copper / gold ratio (growth)", "HG=F/GC=F"),
    "au_ag": ("Gold / silver ratio", "GC=F/SI=F"),
    "spy": ("S&P 500 vs its 40-week", "SPY"),
}
DRIVER_SYMBOLS = ("DX-Y.NYB", "TIP", "^TNX", "HG=F", "GC=F", "SI=F", "SPY", "QQQ", "IWM")
SECTORS = {"XLK": "Tech", "SMH": "Semis", "XLC": "Communication", "XLY": "Consumer discr.", "XLP": "Staples", "XLV": "Health care",
           "XLF": "Financials", "XLI": "Industrials", "XLE": "Energy", "XLB": "Materials", "XLU": "Utilities", "XLRE": "Real estate"}
# Sector for common large caps (correlation alone mislabels idiosyncratic names, e.g. AAPL this year). Others: the
# best-matching sector ETF by correlation, marked "~".
KNOWN_SECTOR = {
    **{t: "Tech" for t in ("AAPL", "MSFT", "ORCL", "CRM", "ADBE", "PANW", "CRWD", "NOW", "PLTR", "CSCO", "IBM", "SNOW", "FTNT", "SHOP")},
    **{t: "Semis" for t in ("NVDA", "AMD", "INTC", "AVGO", "MU", "QCOM", "TXN", "TSM", "ASML", "AMAT", "LRCX", "KLAC", "ADI", "ARM", "MRVL", "SMCI")},
    **{t: "Communication" for t in ("GOOGL", "GOOG", "META", "NFLX", "DIS", "CMCSA", "T", "VZ", "TMUS", "SPOT", "RBLX")},
    **{t: "Consumer discr." for t in ("AMZN", "TSLA", "NKE", "TSCO", "HD", "LOW", "MCD", "SBUX", "BKNG", "CMG", "LULU", "TGT")},
    **{t: "Staples" for t in ("WMT", "COST", "PG", "KO", "PEP", "PM", "MO", "CL")},
    **{t: "Health care" for t in ("JNJ", "LLY", "UNH", "MRK", "PFE", "ABBV", "TMO", "ABT", "AMGN", "ISRG", "NVO")},
    **{t: "Financials" for t in ("JPM", "BAC", "WFC", "GS", "MS", "C", "V", "MA", "AXP", "BRK-B", "BRK.B", "SCHW", "PYPL", "COIN", "HOOD")},
    **{t: "Energy" for t in ("CVX", "XOM", "COP", "OXY", "SLB", "EOG", "DVN", "HAL", "MPC", "PSX")},
    **{t: "Industrials" for t in ("CAT", "DE", "GE", "BA", "HON", "UPS", "RTX", "LMT", "UBER")},
    "EVN": "Muni bonds", "MUB": "Muni bonds", "VTEB": "Muni bonds",   # NYSE EVN: Eaton Vance municipal income fund
    # 9 Dec (Gemini audit): Bhavik's EVN is ASX Evolution Mining (gold), a different company from NYSE EVN above. Shares
    # listed outside the US are read under their Yahoo symbol (see yahoo_symbol), so the two never mix.
    "EVN.AX": "Precious metals", "NST.AX": "Precious metals", "NEM.AX": "Precious metals",
}
# Shares listed outside the US: IBKR exchange (or, when the position carries none, its currency) -> Yahoo suffix.
# Only markets whose Yahoo closes are in the listing currency's main unit (London quotes pence, so it is left out).
YAHOO_SUFFIX = {"ASX": ".AX", "TSE": ".TO", "TSX": ".TO"}
CURRENCY_SUFFIX = {"AUD": ".AX", "CAD": ".TO"}
INDEX_PROXY = {"SPX": "SPY", "SPXW": "SPY", "XSP": "SPY", "ES": "SPY", "MES": "SPY", "RUT": "IWM", "RUTW": "IWM", "MRUT": "IWM",
               "NDX": "QQQ", "NDXP": "QQQ", "XND": "QQQ", "NQ": "QQQ", "DJX": "DIA"}
INDEX_SECTOR = {"SPY": "US index (S&P 500)", "IWM": "US index (Russell 2000)", "QQQ": "US index (Nasdaq 100)", "DIA": "US index (Dow)"}


def needed(positions: dict | None = None) -> list[str]:
    """Every ticker the Macro view reads (refresh downloads these), plus held shares listed outside the US."""
    held = {y[0] for leg in (positions or {}).get("legs") or [] if (y := yahoo_symbol(leg)) and y[1] != "USD"}
    from .falling import FUNDS   # it imports this module
    return sorted(set(UNIVERSE) | set(DRIVER_SYMBOLS) | set(SECTORS) | set(FUNDS) | held)


def yahoo_symbol(leg: dict) -> tuple[str, str] | None:
    """(Yahoo symbol, currency) for a share leg; None for a non-US listing we can't map (left out, never guessed).
    A US$ leg keeps its symbol; ASX:EVN in AUD becomes EVN.AX, so it is never read as NYSE EVN."""
    sym = str(leg.get("underlying") or leg.get("symbol") or "").upper()
    if not sym:
        return None
    cur = str(leg.get("currency") or "USD").upper()
    if cur == "USD":
        return sym, "USD"
    suf = YAHOO_SUFFIX.get(str(leg.get("exchange") or "").upper()) or CURRENCY_SUFFIX.get(cur)
    if not suf or (cur in CURRENCY_SUFFIX and CURRENCY_SUFFIX[cur] != suf):
        return None
    return (sym if sym.endswith(suf) else sym + suf), cur


RULES = {
    "trend": {"tag": "tested", "title": "Macro trend (40-week)",
              "rule": "Buy on a weekly close above the 40-week average while the 40-week is rising. Sell on a weekly close below it. "
                      "No target: the few long trends pay for the many small stops.",
              "evidence": "24 macro ETFs 2006-26: +2.3% a trade (2006-15 +2.9%, 2016-26 +1.9%), 28% winners, worst 5% −7.6%, "
                          "13 weeks average. Better than buying any week (+0.10% vs +0.18% a week held) with a third of the tail."},
    "support": {"tag": "judgement", "title": "Long-term support pullback",
                "rule": "Price falls 15%+ from its 52-week high into the 200-week average or a prior major low and closes the week "
                        "strongly. A starter only: one third of full size. Stop under the signal week's low − ¼ ATR. Take half "
                        "at the 50-week; trail the rest on a weekly close below the 20-week. Build to full size only when the "
                        "trend rule turns on. Never add below the 20-week.",
                "evidence": "Tested and found NO edge: macro ETFs −0.8% a 26-week hold (any week +2.6%), win 27%; stocks and sector "
                            "ETFs also lagged buying any week. The stop under the signal low cut the worst 5% from −17% to −13%. "
                            "So it is a small, defined-risk bet on a turn, not a setup with an edge."},
    "drivers": {"tag": "judgement", "title": "Macro drivers",
                "rule": "Context only. They explain the move and tell you what to watch; they never set size, entries or exits.",
                "evidence": "Driver agreement did not separate winning trades from losing ones in both halves (trend trades: "
                            "+5.3% vs +1.3% in 2006-15, +1.0% vs +1.4% in 2016-26). Support trades did better with drivers against."},
    "size": {"tag": "judgement", "title": "Size and diversification",
             "rule": "Risk 0.5-1% of the account at the stop on a full position (starter: a third). Count correlated names as one "
                     "bet: gold + silver + miners share one budget. Prefer what the book lacks: correlation to the book under 0.3.",
             "evidence": "Same dollars-at-stop sizing as the stock and A14 plans."},
}


# ------------------------------------------------------------------ helpers
def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def _r(x, n=2):
    v = _f(x)
    return None if v is None else round(v, n)


def weekly(df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Daily OHLC -> Friday weeks with ATR(14), 20/40/50/200-week averages, 52-week high and the prior major low."""
    if df is None or len(df) < 120 or not {"Open", "High", "Low", "Close"} <= set(df.columns):
        return None
    d = df[["Open", "High", "Low", "Close"]].astype(float).dropna()
    d.index = pd.to_datetime(d.index)
    if getattr(d.index, "tz", None) is not None:
        d.index = d.index.tz_localize(None)
    w = d.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    c = w["Close"]
    tr = pd.concat([w.High - w.Low, (w.High - c.shift()).abs(), (w.Low - c.shift()).abs()], axis=1).max(axis=1)
    w["atr"] = tr.rolling(14).mean()
    for n in (20, 40, 50, 200):
        w[f"ma{n}"] = c.rolling(n).mean()
    w["hi52"] = w.High.rolling(52).max()
    w["low_prior"] = w.Low.shift(26).rolling(130, min_periods=52).min()   # lowest low 26-156 weeks ago
    w.attrs["last_day"] = d.index[-1]
    return w


def _support_at(w: pd.DataFrame, i: int) -> float | None:
    """The long-term support the week tested, or None. Same test as the research."""
    a, lo, cl = w.atr.iloc[i], w.Low.iloc[i], w.Close.iloc[i]
    if not (a > 0) or cl > w.hi52.iloc[i] * 0.85:
        return None
    hits = [s for s in (w.ma200.iloc[i], w.low_prior.iloc[i]) if _f(s) is not None and lo <= s + 0.5 * a and cl >= s - 0.25 * a]
    return max(hits) if hits else None


def ticker_state(ticker: str, df: pd.DataFrame | None) -> dict:
    """Where one macro ETF stands on the weekly rules, with plan levels. Missing bars stay missing."""
    name, group = UNIVERSE.get(ticker, (ticker, None))
    base = {"ticker": ticker, "name": name, "group": group}
    w = weekly(df)
    if w is None or len(w) < 45:
        return {**base, "status": "missing", "why": "Not enough weekly bars (45 needed): refresh the macro data."}
    last_day = pd.Timestamp(w.attrs["last_day"])
    partial = last_day.weekday() < 4          # the current week has not closed yet (holiday Fridays aside)
    done = w.iloc[:-1] if partial else w       # weekly-close rules use completed weeks
    i = len(done) - 1
    r = done.iloc[i]
    m40, m40_4 = _f(r.ma40), _f(done.ma40.iloc[i - 4]) if i >= 4 else None
    m50, m50_10 = _f(r.ma50), _f(done.ma50.iloc[i - 10]) if i >= 10 else None
    close, atr = _f(r.Close), _f(r.atr)
    rising40 = m40 is not None and m40_4 is not None and m40 > m40_4
    down = m50 is not None and m50_10 is not None and close < m50 and m50 < m50_10
    trend_on = m40 is not None and close > m40 and rising40
    weeks_on = 0
    if trend_on:
        k = i
        while k >= 0 and _f(done.Close.iloc[k]) and done.ma40.iloc[k] == done.ma40.iloc[k] and done.Close.iloc[k] > done.ma40.iloc[k]:
            weeks_on += 1
            k -= 1
    # support test in the last two completed weeks, with the strong close the setup needs
    sup = sig = None
    for k in (i, i - 1):
        s = _support_at(done, k) if k > 0 else None
        if s is not None:
            rng = done.High.iloc[k] - done.Low.iloc[k]
            strong = rng > 0 and (done.Close.iloc[k] - done.Low.iloc[k]) / rng >= 0.6 and done.Close.iloc[k] > done.Close.iloc[k - 1]
            sup, sig = s, {"week": str(done.index[k].date()), "low": _r(done.Low.iloc[k]), "strong_close": bool(strong)}
            break
    if trend_on:
        status, label = "trend", f"Trend on · {weeks_on} wk"
    elif sup is not None:
        status, label = "support", "At support" + (" · strong close" if sig["strong_close"] else " · no strong close yet")
    elif down:
        status, label = "down", "Downtrend"
    else:
        status, label = "neutral", "No setup"
    plan = None
    if status == "trend" and m40:
        risk = close - m40
        plan = {"kind": "trend", "tag": "tested", "exit": _r(m40), "exit_basis": "weekly close below the 40-week",
                "risk_pct": _r(100 * risk / close, 1), "per_1k": int(1000 / risk) if risk > 0 else None}
    elif status == "support" and atr:
        stop = min(sig["low"], sup) - 0.25 * atr
        risk = close - stop
        plan = {"kind": "support", "tag": "judgement", "stop": _r(stop), "stop_basis": "signal week's low − ¼ ATR (intraday)",
                "half_at": _r(m50), "half_basis": "the 50-week average", "trail_basis": "then a weekly close below the 20-week",
                "full_size_when": _r(m40), "full_basis": "a weekly close above the 40-week while it rises",
                "risk_pct": _r(100 * risk / close, 1), "per_1k": int(1000 / risk) if risk > 0 else None, "size": "starter: one third"}
    hist = w.iloc[-160:]
    return {**base, "status": status, "label": label, "date": str(done.index[i].date()), "partial_week": partial,
            "close": _r(close), "last": _r(w.Close.iloc[-1]), "atr": _r(atr),
            "ma20": _r(r.ma20), "ma40": _r(m40), "ma50": _r(m50), "ma200": _r(r.ma200), "rising40": rising40, "downtrend": down,
            "support": _r(sup), "signal": sig, "prior_low": _r(r.low_prior), "off_high_pct": _r(100 * (close / r.hi52 - 1), 1),
            "to_ma40_pct": _r(100 * (close / m40 - 1), 1) if m40 else None, "plan": plan,
            "chart": {"t": [str(x.date()) for x in hist.index], "c": [_r(x) for x in hist.Close],
                      "ma20": [_r(x) for x in hist.ma20], "ma40": [_r(x) for x in hist.ma40], "ma200": [_r(x) for x in hist.ma200]}}


# ------------------------------------------------------------------ drivers
def _series(spec: str, get) -> pd.Series | None:
    if "/" in spec:
        a, b = (get(x) for x in spec.split("/"))
        if a is None or b is None:
            return None
        j = pd.concat([a, b], axis=1, join="inner").dropna()
        return (j.iloc[:, 0] / j.iloc[:, 1]) if len(j) else None
    return get(spec)


def driver_rows(group: str | None, get) -> list[dict]:
    """The group's drivers: 13-week change and whether it is a tailwind or headwind for a long. Context only."""
    out = []
    for key, sign in (GROUPS.get(group or "", {}).get("drivers") or []):
        label, spec = DRIVERS[key]
        s = _series(spec, get)
        if s is None or len(s) < 300:
            out.append({"key": key, "label": label, "status": "missing", "why": "no bars for " + spec})
            continue
        wk = s.resample("W-FRI").last().dropna()
        if key == "spy":
            up = bool(wk.iloc[-1] > wk.iloc[-40:].mean())
            chg = 100 * (wk.iloc[-1] / wk.iloc[-40:].mean() - 1)
        else:
            chg = (wk.iloc[-1] - wk.iloc[-14]) if key == "tnx" else 100 * (wk.iloc[-1] / wk.iloc[-14] - 1)
            up = bool(chg > 0)
        good = up == (sign > 0)
        out.append({"key": key, "label": label, "status": "ok", "last": _r(wk.iloc[-1], 3), "chg": _r(chg, 2),
                    "unit": "pts" if key == "tnx" else "%", "window": "vs 40-week" if key == "spy" else "13 weeks",
                    "direction": "up" if up else "down", "effect": "tailwind" if good else "headwind",
                    "helps_when": f"{'rising' if sign > 0 else 'falling'}"})
    return out


# ------------------------------------------------------------------ the book
def _rets(s: pd.Series | None) -> pd.Series | None:
    if s is None or len(s) < 130:
        return None
    s = s.astype(float).dropna()
    s.index = pd.to_datetime(s.index).normalize()
    if getattr(s.index, "tz", None) is not None:
        s.index = s.index.tz_localize(None)
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s.pct_change().dropna().iloc[-252:]


def _beta_corr(r: pd.Series, m: pd.Series) -> tuple[float, float] | None:
    j = pd.concat([r, m], axis=1, join="inner").dropna()
    if len(j) < 120 or j.iloc[:, 1].var() == 0:
        return None
    return float(np.cov(j.iloc[:, 0], j.iloc[:, 1])[0, 1] / j.iloc[:, 1].var()), float(j.corr().iloc[0, 1])


def fx_rates(risk: dict | None) -> dict[str, float]:
    """Units of each NAV currency per US$, from IBKR's own rates (the same ones nav_usd uses)."""
    rates = (((risk or {}).get("_feed") or {}).get("usd_rates")) or {}
    out = {"USD": 1.0}
    for a, v in ((risk or {}).get("per_account") or {}).items():
        if _f(rates.get(a)):
            out.setdefault((v.get("nav_currency") or "").upper(), float(rates[a]))
    return out


def exposures(risk: dict | None, positions: dict | None, get, left_out: list | None = None) -> dict:
    """Delta dollars per underlying: options from the risk book, plus shares from the positions service. USD.
    Shares listed outside the US are priced from their own listing and converted at IBKR's rate; a share that can't be
    priced or converted is added to `left_out` with the reason (missing, never counted at a wrong price)."""
    out: dict[str, float] = {}
    fx = fx_rates(risk)
    book = (risk or {}).get("book") or {}
    for t in book.get("by_ticker") or []:
        d = _f(t.get("delta_dollars"))
        if d is not None and t.get("underlying"):
            out[t["underlying"]] = out.get(t["underlying"], 0.0) + d
    for leg in (positions or {}).get("legs") or []:
        if (leg.get("secType") or "").upper() != "STK" or not leg.get("qty"):
            continue
        raw = str(leg.get("underlying") or leg.get("symbol") or "").upper()
        y = yahoo_symbol(leg)
        why = None
        if y is None:
            why = f"listed in {leg.get('currency')} on {leg.get('exchange') or 'an unknown exchange'}: no price source"
        else:
            sym, cur = y
            c = get(sym)
            if c is None or not len(c):
                why = f"no daily bars for {sym}: refresh the macro data"
            elif not fx.get(cur):
                why = f"no {cur}→US$ rate from TWS"
            else:
                out[sym] = out.get(sym, 0.0) + float(leg["qty"]) * float(c.iloc[-1]) / fx[cur]
        if why and left_out is not None and raw:
            left_out.append({"ticker": raw, "qty": _f(leg.get("qty")), "why": why})
    return out


def nav_usd(risk: dict | None) -> float | None:
    """Sum of account NAVs in US$, converted with IBKR's own rate. TWS reports the rate for some accounts only, so an
    account without one borrows the rate of another account in the same currency. None when any piece is missing."""
    if not risk:
        return None
    rates = ((risk.get("_feed") or {}).get("usd_rates")) or {}
    accts = risk.get("per_account") or {}
    by_cur = {}
    for a, v in accts.items():
        if _f(rates.get(a)):
            by_cur.setdefault((v.get("nav_currency") or "").upper(), float(rates[a]))
    tot = 0.0
    for a, v in accts.items():
        nav, cur = _f(v.get("nav")), (v.get("nav_currency") or "").upper()
        rate = _f(rates.get(a)) or by_cur.get(cur)
        if nav is None:
            return None
        if cur == "USD":
            tot += nav
        elif rate:
            tot += nav / rate
        else:
            return None
    return tot or None


def concentration(risk: dict | None, positions: dict | None, get) -> dict:
    """How concentrated the book is: exposure by sector, beta-weighted S&P exposure, and how much of the daily P&L swing
    the S&P explains. Delta-based (today's Greeks), so it is a snapshot, not a forecast."""
    if not risk:
        return {"status": "missing", "why": "No risk book yet: it fills on the first risk cycle while TWS is connected."}
    left_out: list[dict] = []
    exp = exposures(risk, positions, get, left_out)
    if not exp:
        return {"status": "missing", "why": "The risk book has no delta dollars."}
    spy, qqq, iwm = (_rets(get(x)) for x in ("SPY", "QQQ", "IWM"))
    if spy is None:
        return {"status": "missing", "why": "No SPY bars: refresh the macro data."}
    secs = {s: _rets(get(s)) for s in SECTORS}
    rows, rets = [], {}
    gross = sum(abs(v) for v in exp.values())
    book = (risk.get("book") or {}).get("by_ticker") or []
    gam = {t.get("underlying"): _f(t.get("gamma_dollars")) or 0.0 for t in book}
    for u, d in sorted(exp.items(), key=lambda x: -abs(x[1])):
        proxy = INDEX_PROXY.get(u, u)
        r = _rets(get(proxy))
        bc = _beta_corr(r, spy) if r is not None else None
        if u in UNIVERSE:
            sector = GROUPS[UNIVERSE[u][1]]["label"]
        elif proxy in INDEX_SECTOR:
            sector = INDEX_SECTOR[proxy]
        elif u in KNOWN_SECTOR:
            sector = KNOWN_SECTOR[u]
        else:
            best = max(((s, _beta_corr(r, x)) for s, x in secs.items() if x is not None and r is not None),
                       key=lambda z: z[1][1] if z[1] else -9, default=(None, None))
            sector = f"~{SECTORS.get(best[0])}" if best[1] and best[1][1] >= 0.3 else "Other"
        if r is not None:
            rets[u] = r
        beta = bc[0] if bc else None
        rows.append({"ticker": u, "proxy": proxy if proxy != u else None, "sector": sector, "delta_usd": round(d),
                     "pct": _r(100 * d / gross, 1), "beta": _r(beta), "corr_spy": _r(bc[1]) if bc else None,
                     "spy_equiv_usd": round(d * beta) if beta is not None else None, "gamma_usd": _r(gam.get(u), 0)})
    nav = nav_usd(risk)
    by_sec: dict[str, float] = {}
    for x in rows:
        by_sec[x["sector"]] = by_sec.get(x["sector"], 0.0) + x["delta_usd"]
    sectors = [{"sector": k, "delta_usd": round(v), "pct": _r(100 * v / gross, 1)} for k, v in sorted(by_sec.items(), key=lambda z: -z[1])]
    spy_eq = sum(x["spy_equiv_usd"] or 0 for x in rows)
    # daily P&L of today's deltas over the last year
    pnl = (pd.DataFrame(rets).dropna() * pd.Series({u: exp[u] for u in rets})).sum(axis=1) if rets else None
    stats = {}
    if pnl is not None and len(pnl) >= 120:
        for k, m in (("spy", spy), ("qqq", qqq), ("iwm", iwm)):
            if m is not None:
                bc = _beta_corr(pnl, m)
                stats[f"corr_{k}"] = _r(bc[1]) if bc else None
        stats["r2_spy"] = _r(stats["corr_spy"] ** 2, 2) if stats.get("corr_spy") is not None else None
        stats["daily_vol_usd"] = round(float(pnl.std()))
    # S&P −10% (each ticker moves by its beta), delta + gamma; index structures are where the gamma sits
    down10 = 0.0
    for x in rows:
        if x["beta"] is None:
            continue
        m = -10 * x["beta"]
        down10 += x["delta_usd"] * m / 100 + (x["gamma_usd"] or 0) * m * m / 200
    eq = sum(x["delta_usd"] for x in rows if not (x["ticker"] in UNIVERSE and UNIVERSE[x["ticker"]][1] in ("precious", "rates", "fx", "usd")))
    top3 = sum(abs(x["delta_usd"]) for x in rows[:3])
    return {"status": "ok", "captured_at": risk.get("captured_at"), "gross_delta_usd": round(gross), "nav_usd": _r(nav, 0),
            "delta_x_nav": _r(gross / nav) if nav else None, "spy_equiv_usd": round(spy_eq), "spy_equiv_x_nav": _r(spy_eq / nav) if nav else None,
            "equity_pct": _r(100 * eq / gross, 1), "top3_pct": _r(100 * top3 / gross, 1), "sectors": sectors, "rows": rows,
            "spx_down10_usd": round(down10), "spx_down10_pct_nav": _r(100 * down10 / nav, 1) if nav else None, **stats,
            "daily_vol_pct_nav": _r(100 * stats["daily_vol_usd"] / nav, 2) if nav and stats.get("daily_vol_usd") else None,
            "pnl_series": pnl, "left_out": left_out,
            "basis": "Delta dollars from the risk book (options) plus shares × last close; SPX/RUT/NDX use SPY/IWM/QQQ. Beta, "
                     "correlation and the daily P&L swing use the last 252 sessions of returns with today's deltas held fixed. "
                     "S&P −10%: each ticker moves by its beta, delta plus gamma, no vol change. Shares listed outside the US use "
                     "their own listing (ASX:EVN is EVN.AX) at IBKR's rate. Not in it: futures and vega."}


def build(get, risk: dict | None = None, positions: dict | None = None, today: date | None = None) -> dict:
    """The Macro view. get(sym) -> daily OHLC DataFrame or None."""
    def closes(sym):
        df = get(sym)
        return None if df is None or not len(df) else df["Close"]
    conc = concentration(risk, positions, closes)
    pnl = conc.pop("pnl_series", None)
    rows, missing = [], []
    for t in UNIVERSE:
        s = ticker_state(t, get(t))
        if s["status"] == "missing":
            missing.append(t)
        r = _rets(closes(t))
        bc = _beta_corr(r, pnl) if r is not None and pnl is not None else None
        spy = _beta_corr(r, _rets(closes("SPY"))) if r is not None else None
        s["corr_book"] = _r(bc[1]) if bc else None
        s["corr_spy"] = _r(spy[1]) if spy else None
        s["role"] = (None if s["corr_book"] is None else "diversifier" if abs(s["corr_book"]) < 0.3
                     else "adds to the book" if s["corr_book"] > 0.5 else "partly overlaps")
        rows.append(s)
    groups = {g: {"label": v["label"], "why": v["why"], "drivers": driver_rows(g, closes)} for g, v in GROUPS.items()}
    held = {x["ticker"] for x in conc.get("rows") or []} if conc.get("status") == "ok" else set()
    for s in rows:
        s["held"] = s["ticker"] in held
    return {"status": "ok" if len(missing) < len(UNIVERSE) else "missing",
            "why": None if len(missing) < len(UNIVERSE) else "No macro bars yet: press Refresh data.",
            "as_of": (today or clock.us_date()).isoformat(), "rows": rows, "missing": missing, "groups": groups,
            "concentration": conc, "rules": RULES, "evidence": EVIDENCE}
