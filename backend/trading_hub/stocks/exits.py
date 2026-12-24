"""Exit plans for stocks and ETFs (docs/research/EXITS.md, approved 5 Dec 2026). Advice only: nothing here builds an order.

Three parts, each rule tagged `tested` (bars backtest 2017-26, both halves) or `judgement` (reasoned default, untested):

- `entry_plan`: the plan attached to a scanner pass, per setup. BRK26: stop entry − 3 ATR, exit on a daily close below the
  50-day, no target. MA50: stop 50-day − ½ ATR (kept 1-2.5 ATR from entry), same trail. WASH: stop entry − 2 ATR, target 3R,
  review at 60 sessions, half size, never add.
- `held_plan`: a status per held ticker. A held long is judged on the 50-day trail (the tested rule that fits a position not
  opened on today's signal): below the 50- and 200-day = Act, below the 50 only = Review (line: 20-day low, hard line:
  200-day), above the 50 = Hold (line: 50-day − ½ ATR). A short put through its strike is Act whatever the trend.
- `drivers`: 120-session correlation and beta of daily returns to SPY, the best-matching sector ETF, two peers and the macro
  series (10-year yield, dollar, crude, gold), each with its trend. Context and sizing only: macro exits lowered returns in
  the test, so a driver never triggers an exit.

ATR = 20-day average true range. R = entry − initial stop.
"""
from __future__ import annotations

import threading
import weakref
from datetime import date, datetime

import numpy as np
import pandas as pd

from trading_hub.core import clock

SECTORS = ("XLK", "XLF", "XLV", "XLE", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SMH")
MACRO = {"^TNX": "10-year yield", "DX-Y.NYB": "US dollar", "CL=F": "Crude oil", "GLD": "Gold"}
INDEX_OPT = {"SPX", "SPXW", "RUT", "RUTW", "XSP", "NDX", "NDXP", "VIX", "MRUT", "DJX"}
WINDOW, MIN_N, NEUTRAL = 120, 60, 0.2
RISK_PCT = (0.5, 1.0)
EVIDENCE = ("16,788 scanner passes on 624 tickers, Oct 2017 to Nov 2026, survivor-biased bars; a rule won only if it beat "
            "the others in both 2017-21 and 2022-26 (research/exits_bt).")

SETUPS = {
    "BRK26": {"kind": "trend", "stop_atr": 3.0, "trail": 50, "target_r": None, "review": None, "size": 1.0,
              "tested": "3 ATR stop + close below the 50-day: +4.2% a trade (2017-21 +3.7, 2022-26 +4.5), worst 5% −17%. "
                        "A 3R target cut it to +1.6%; 2 ATR stops were shaken out by retests of the breakout.",
              "entry": "Next session, or a 1-3 day pullback toward the breakout level (extended: half size, add on the pullback)."},
    "MA50": {"kind": "trend", "stop_ma": 50, "trail": 50, "target_r": None, "review": None, "size": 1.0,
             "tested": "Stop at the 50-day − ½ ATR + close below the 50-day: +3.0% a trade (+3.3, +2.7), worst 5% −13%.",
             "entry": "Next session."},
    "WASH": {"kind": "reversion", "stop_atr": 2.0, "trail": None, "target_r": 3.0, "review": 60, "size": 0.5,
             "tested": "2 ATR stop + 3R target: +4.5% a trade (+6.4, +3.2), worst 5% −23%. A trend trail makes no sense here: "
                       "the 50-day is above the price at entry.",
             "entry": "After an up close in the top 40% of the day's range."},
    # Structurer chart states with no PV long setup: the rule that won across all setups, applied by judgement.
    "TREND": {"kind": "trend", "stop_atr": 3.0, "trail": 50, "target_r": None, "review": None, "size": 1.0, "tag": "judgement",
              "tested": "Not tested on chart states. Across all PV setups the best rule in both halves was a 3 ATR stop + close below "
                        "the 50-day (+3.0% a trade, 2017-21 +3.0, 2022-26 +3.0); applied here as the default for a long chart.",
              "entry": "Next session. Jumped / extended today: half size, or wait for a 1-3 day pullback."},
    "RANGE": {"kind": "reversion", "stop_atr": 2.0, "trail": None, "target_r": 2.0, "review": 40, "size": 0.5, "tag": "judgement",
              "tested": "Not tested. A range is a mean-reversion trade, so it borrows the WASH shape (2 ATR stop) with a nearer 2R "
                        "target: a range top is closer than a washout bounce.",
              "entry": "Near the bottom of the range, after an up close."},
}
STATE_SETUP = {"Fresh Breakout": "TREND", "Jumped / Extended Today": "TREND", "Pullback to Support": "TREND", "Range / Chop": "RANGE"}
NEVER = "Never widen a stop, never average down, never hold a short option leg through earnings unless the structure is built for it."

# How each structure gets out once the stock rule says the thesis is over (EXITS.md 1.4).
STRUCTURE_RULES = [
    (("ZEBRA",), "ZEBRA: exit or roll down on a close below support, or at about 21 DTE. If it falls to the long strike with "
                 "more than 21 DTE left and the thesis holds, close and re-open at ~70/50 delta. Above the short strike with "
                 "no time value left it behaves like 100 shares: manage it as stock (judgement)."),
    (("bull call spread",), "Call spread: take 50-75% of the maximum; don't hold the last 21 days for the full width."),
    (("cash-secured put", "short put"), "Short put: take 50% of the credit; on a daily close through the strike close or roll "
                                        "out for a credit, never down for a debit. Never take assignment where the trend rule says exit (judgement)."),
    (("call diagonal",), "Call diagonal: roll the short at 80-90% decay or 5-7 DTE; profit at +50-100% of the LEAPS cost; "
                         "campaign stop −30%; exit on a close below the 20-day low or any close below the 200-day."),
]


# 23 Dec 2026: ONE exit definition per card. The signal log's paper trades (review/signals.py) and the card replay
# (research/structures_bt/card_exact.py) both close by it, so their numbers can be compared. Where a card gives a range
# ("50-75% of the maximum") this is the one value both use. `below`: a daily close under the chart's support, or under the
# short put's own strike. Diagonals are one short-call cycle, never rolled. Change a line and both numbers are out of date.
CARD_EXITS = {
    "bull_put": {"tp_of_max_profit": 50, "time_dte": 7, "below": "the short strike"},
    "csp": {"tp_of_max_profit": 50, "time_dte": 7, "below": "the short strike"},
    "bull_call": {"tp_of_max_profit": 60, "time_dte": 21, "below": "support"},
    "zebra": {"time_dte": 21, "below": "support"},
    "diagonal": {"stop": -37, "time_dte": 7, "below": "support"},
    "itm_diag": {"time_dte": 7, "below": "support"},
    "bear_ir": {"tp_of_max_profit": 50, "time_dte": 7},
}


def card_exit_text(key: str) -> str:
    x = CARD_EXITS[key]
    cycle = " (one short-call cycle, no rolls)" if key in ("diagonal", "itm_diag") else ""
    return ", ".join(p for p in (
        f"{x['tp_of_max_profit']}% of the maximum profit" if "tp_of_max_profit" in x else None,
        f"a loss of {-x['stop']}% of the debit" if "stop" in x else None,
        f"a close under {x['below']}" if "below" in x else None) if p) + f" or {x['time_dte']} days left{cycle}"


def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def _r2(x):
    v = _f(x)
    return None if v is None else round(v, 2)


def levels(df: pd.DataFrame | None) -> dict | None:
    """Last bar's close, ATR20, 20/50/200-day averages, prior 20-day low/high. None when the bars are too short."""
    if df is None or len(df) < 60 or not {"High", "Low", "Close"} <= set(df.columns):
        return None
    d = df[["High", "Low", "Close"]].astype(float).dropna()
    if len(d) < 60:
        return None
    h, lo, c = d["High"], d["Low"], d["Close"]
    tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(axis=1)
    ma = lambda n: _f(c.rolling(n).mean().iloc[-1]) if len(c) >= n else None  # noqa: E731
    return {"date": str(d.index[-1])[:10], "close": _f(c.iloc[-1]), "atr": _f(tr.rolling(20, min_periods=10).mean().iloc[-1]),
            "ma20": ma(20), "ma50": ma(50), "ma200": ma(200),
            "low20": _f(lo.iloc[-21:-1].min()), "high20": _f(h.iloc[-21:-1].max()), "high_today": _f(h.iloc[-1])}


# ------------------------------------------------------------------ plan for a scanner pass
def entry_plan(setup: str | None, lv: dict | None, half: bool = False) -> dict:
    """The exit plan for a long scanner pass, from that day's levels. `half`: the drivers say halve the size."""
    s = SETUPS.get(setup or "")
    if not s:
        return {"status": "missing", "why": "No exit plan: only long scanner passes (BRK26, MA50, WASH) and long chart states get one."}
    if not lv or lv.get("close") is None or lv.get("atr") is None:
        return {"status": "missing", "why": "No bars for this ticker in the last scan, so no levels."}
    px, atr = lv["close"], lv["atr"]
    if s.get("stop_ma"):
        ma = lv.get("ma50")
        if ma is None:
            return {"status": "missing", "why": "The 50-day average needs 50 bars."}
        stop, basis = ma - 0.5 * atr, "50-day − ½ ATR"
        if px - stop > 2.5 * atr:
            stop, basis = px - 2.5 * atr, "entry − 2.5 ATR (the 50-day is too far)"
        elif px - stop < atr:
            stop, basis = px - atr, "entry − 1 ATR (the 50-day is too close)"
    else:
        stop, basis = px - s["stop_atr"] * atr, f"entry − {s['stop_atr']:g} ATR"
    r = px - stop
    tag = s.get("tag", "tested")
    target = {"level": _r2(px + s["target_r"] * r), "basis": f"entry + {s['target_r']:g}R", "tag": tag} if s["target_r"] else None
    trail = None
    if s["trail"]:
        m50 = lv.get("ma50")
        trail = {"level": _r2(m50), "basis": "exit on a daily close below the 50-day", "tag": tag}
        if m50 is not None and px < m50:
            trail["basis"] = "under the 50-day now: the trail starts after a close above it; until then the stop is the exit"
    size_mult = s["size"] * (0.5 if half else 1.0)
    lo_pct, hi_pct = (p * size_mult for p in RISK_PCT)
    return {
        "status": "ok", "setup": setup, "kind": s["kind"], "date": lv.get("date"), "entry": _r2(px), "atr": _r2(atr),
        "stop": {"level": _r2(stop), "basis": basis, "tag": tag}, "from_state": setup in ("TREND", "RANGE"),
        "r": _r2(r), "r_pct": _r2(100 * r / px), "r_atr": _r2(r / atr),
        "target": target, "trail": trail,
        "time": {"sessions": s["review"], "basis": f"review at {s['review']} sessions if neither the stop nor the target hit", "tag": "judgement"} if s["review"] else None,
        "size": {"risk_pct": [round(lo_pct, 2), round(hi_pct, 2)], "shares_per_1k": int(1000 // r) if r > 0 else None,
                 "half": bool(half), "tag": "judgement",
                 "basis": f"risk {lo_pct:g}-{hi_pct:g}% of the account at the stop" + (" (WASH: half)" if s["size"] < 1 else "")
                          + (" (halved: sector and main macro driver both against)" if half else "")},
        "adds": ("Never add to a washout." if s["kind"] == "reversion" else
                 "Add only after a new close above the entry high and with the stop moved to entry."),
        "entry_rule": s["entry"], "never": NEVER, "tested": s["tested"], "evidence": EVIDENCE,
    }


# ------------------------------------------------------------------ held positions
def _dte(expiry: str | None, today: date) -> int | None:
    try:
        return (date.fromisoformat(str(expiry)[:10]) - today).days
    except (TypeError, ValueError):
        return None


def held_plan(ticker: str, entry: dict, legs: list[dict], lv: dict | None, today: date) -> dict:
    """Status for one held ticker. entry: the positions aggregate row (aliases only); legs: its option/stock rows."""
    structs = entry.get("public_structures") or entry.get("structures") or []
    out = {"ticker": ticker, "accounts": entry.get("public_accounts") or entry.get("accounts") or [], "structures": structs,
           "bias": entry.get("bias"), "flags": [], "rules": [t for keys, t in STRUCTURE_RULES if any(k in s for s in structs for k in keys)]}
    if lv is None or lv.get("close") is None:
        return {**out, "status": "missing", "label": "No bars", "why": "No daily bars for this ticker yet: run a scan that includes My positions."}
    px, atr, m50, m200 = lv["close"], lv.get("atr"), lv.get("ma50"), lv.get("ma200")
    out.update(close=_r2(px), date=lv.get("date"), atr=_r2(atr), ma20=_r2(lv.get("ma20")), ma50=_r2(m50), ma200=_r2(m200), low20=_r2(lv.get("low20")))
    # short puts through the strike: the open-ended risk, whatever the trend
    for r in legs:
        if r.get("secType") in ("OPT", "FOP") and r.get("right") == "P" and (_f(r.get("qty")) or 0) < 0:
            k, dte = _f(r.get("strike")), _dte(r.get("expiry"), today)
            if k is not None and px < k:
                out["flags"].append({"kind": "short_put_itm", "strike": k, "expiry": r.get("expiry"), "dte": dte,
                                     "text": f"Short {k:g} put is {k - px:.2f} in the money"
                                             + (f", {dte} days left" if dte is not None else "")
                                             + ": close or roll out for a credit; don't take assignment in a broken trend."})
    bias = entry.get("bias") or ""
    bear = ("bear ", "long put", "short call", "short stock")
    short = bias.startswith("Short") or (bool(structs) and all(any(b in x for b in bear) for x in structs))
    if m50 is None or atr is None:
        return {**out, "status": "missing", "label": "Short history", "why": "The 50-day average needs 50 bars."}
    out["dist_atr"] = _r2((px - m50) / atr)
    if short:
        st, label, why, line, line_b, hard = ("review", "Review", "Short exposure: the long trend rules don't apply. Exit on a "
                                              "daily close back above the 50-day (judgement).", m50, "close above the 50-day", None)
    elif m200 is not None and px < m50 and px < m200:
        st, label = "act", "Exit: below 50 & 200"
        why = "Thesis exit: the close is below both the 50- and 200-day. Exit on a bounce toward the 20-day, or now."
        line, line_b, hard = lv.get("ma20"), "bounce target: the 20-day", None
    elif px < m50:
        st, label = "review", "Review: below the 50-day"
        why = "Below the 50-day trail but above the 200-day: hold only with a line. Out on a close below the 20-day low; the 200-day is the hard line."
        line, line_b, hard = lv.get("low20"), "close below the 20-day low", m200
    else:
        st, label = "hold", "Hold"
        why = "Above the 50-day: the trend rule holds. Exit on a daily close below the line."
        line, line_b, hard = m50 - 0.5 * atr, "close below the 50-day − ½ ATR", m200
    if out["flags"]:
        st, label = "act", "Act: short put in the money"
    out.update(short=short, status=st, label=label, why=why, line=_r2(line), line_basis=line_b, hard=_r2(hard),
               line_dist_atr=_r2((px - line) / atr) if line is not None and atr else None,
               tag="tested trail (50-day) + judgement lines (20-day low, 200-day)")
    return out


# ------------------------------------------------------------------ drivers
def _rets(s: pd.Series | None, diff: bool = False) -> pd.Series | None:
    if s is None or len(s) < MIN_N + 1:
        return None
    s = s.astype(float).dropna()
    s.index = pd.to_datetime(s.index).normalize()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return (s.diff() if diff else np.log(s.where(s > 0)).diff()).dropna()


def _trend(s: pd.Series | None) -> str | None:
    if s is None or len(s) < 50:
        return None
    s = s.astype(float).dropna()
    return "up" if s.iloc[-1] >= s.iloc[-50:].mean() else "down"


def _pair(r: pd.Series, x: pd.Series) -> tuple[float, float, int] | None:
    j = pd.concat([r, x], axis=1, join="inner").dropna().iloc[-WINDOW:]
    if len(j) < MIN_N or j.iloc[:, 1].var() == 0:
        return None
    c = float(j.corr().iloc[0, 1])
    b = float(np.cov(j.iloc[:, 0], j.iloc[:, 1])[0, 1] / j.iloc[:, 1].var())
    return c, b, len(j)


class Peers:
    """The scanned stocks' closes with their daily returns side by side, so "most correlated" is one array sum per held
    ticker. 22 Dec: ticker by ticker over ~2,000 scanned stocks it made Held & rolls take 11 s."""

    def __init__(self, closes: dict[str, pd.Series]):
        self.closes = closes
        rets = {t: x for t, x in ((t, _rets(s)) for t, s in closes.items()) if x is not None}
        self.names = list(rets)
        self.rets = pd.concat(rets, axis=1).sort_index() if rets else pd.DataFrame()

    def top(self, r: pd.Series, skip: str, n: int = 2) -> list[str]:
        if not self.names or r is None:
            return []
        M = self.rets.reindex(r.index).to_numpy(float)
        last, y = M[-WINDOW:], r.to_numpy(float)[-WINDOW:]
        full = ~np.isnan(last).any(axis=0) & (len(y) >= MIN_N)
        scored = []
        if full.any():
            X = last[:, full] - last[:, full].mean(axis=0)
            y0 = y - y.mean()
            sd = np.sqrt((X ** 2).sum(axis=0) * (y0 ** 2).sum())
            with np.errstate(divide="ignore", invalid="ignore"):
                c = (X * y0[:, None]).sum(axis=0) / sd
            scored = [(float(v), t) for v, t in zip(c, np.array(self.names)[full]) if np.isfinite(v)]
        # Gaps in the last WINDOW days: each stock's last WINDOW days it shares with this one, what `_pair` does, as one sum. One by one it
        # cost 3.6 s on Bhavik's PC once a minute (24 Dec 2026, BUG-85).
        if (~full).any():
            G = M[:, ~full]
            use = ~np.isnan(G)
            use &= np.cumsum(use[::-1], axis=0)[::-1] <= WINDOW
            n_ = use.sum(axis=0)
            keep = n_ >= MIN_N
            G, use, n_ = np.where(use, G, 0.0)[:, keep], use[:, keep], n_[keep]
            if n_.size:
                a = np.where(use, r.to_numpy(float)[:, None], 0.0)
                G, a = np.where(use, G - G.sum(axis=0) / n_, 0.0), np.where(use, a - a.sum(axis=0) / n_, 0.0)
                with np.errstate(divide="ignore", invalid="ignore"):
                    c = (G * a).sum(axis=0) / np.sqrt((G ** 2).sum(axis=0) * (a ** 2).sum(axis=0))
                scored += [(float(v), t) for v, t in zip(c, np.array(self.names)[~full][keep]) if np.isfinite(v)]
        return [str(t) for _, t in sorted(((c, t) for c, t in scored if t != skip), reverse=True)[:n]]


def _effect(corr: float, trend: str | None, long: bool = True) -> str:
    if trend is None or abs(corr) < NEUTRAL:
        return "neutral"
    good = (corr > 0) == (trend == "up")
    return "tailwind" if good == long else "headwind"


def drivers(ticker: str, closes: pd.Series | None, get, peers: dict[str, pd.Series] | None = None, long: bool = True) -> dict:
    """get(sym) -> close Series or None (market store). peers: {ticker: closes} of other scanned stocks."""
    r = _rets(closes)
    if r is None:
        return {"status": "missing", "why": "Not enough daily bars for this ticker (60 needed)."}
    rows = []

    def add(role, sym, label, s, diff=False):
        x = _rets(s, diff)
        p = None if x is None else _pair(r, x)
        if p is None:
            rows.append({"role": role, "sym": sym, "label": label, "corr": None, "beta": None, "trend": _trend(s),
                         "effect": None, "why": "no bars" if s is None else "not enough overlapping days"})
            return None
        rows.append({"role": role, "sym": sym, "label": label, "corr": round(p[0], 2), "beta": round(p[1], 2), "n": p[2],
                     "trend": _trend(s), "effect": _effect(p[0], _trend(s), long)})
        return rows[-1]

    add("market", "SPY", "S&P 500", get("SPY"))
    best = None
    for sym in SECTORS:
        if sym == ticker:
            continue
        x = _rets(get(sym))
        p = None if x is None else _pair(r, x)
        if p and (best is None or p[0] > best[1]):
            best = (sym, p[0])
    sector = add("sector", best[0], "best-matching sector ETF", get(best[0])) if best else None
    if best is None:
        rows.append({"role": "sector", "sym": None, "label": "sector ETF", "corr": None, "beta": None, "trend": None,
                     "effect": None, "why": "no sector ETF bars in the market store"})
    if peers:
        peers = peers if isinstance(peers, Peers) else Peers(peers)
        for t in peers.top(r, ticker):
            add("peer", t, "most correlated scanned stock", peers.closes[t])
    macro = [add("macro", sym, label, get(sym), diff=(sym == "^TNX")) for sym, label in MACRO.items() if sym != ticker]
    live = [m for m in macro if m and m.get("corr") is not None and abs(m["corr"]) >= NEUTRAL]
    main = max(live, key=lambda m: abs(m["corr"])) if live else None
    half = bool(sector and sector.get("effect") == "headwind" and main and main.get("effect") == "headwind")
    return {"status": "ok", "rows": rows, "main_macro": main["sym"] if main else None, "half_size": half,
            "rule": "Context and sizing only (tested: macro exits lowered returns). When the sector ETF and the main macro driver "
                    "both point against the position: half size for new entries, no adds (judgement).",
            "basis": f"{WINDOW}-session correlation and beta of daily returns (10-year yield: change in points); trend = above or below "
                     "its 50-day; |corr| under 0.2 is neutral."}


# ------------------------------------------------------------------ assembling from the hub's stores
def _bars_from_store(store, sym: str) -> pd.DataFrame | None:
    try:
        b = store.bars(sym)
    except Exception:  # noqa: BLE001
        return None
    if b is None or not len(b):
        return None
    return b.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})


def closes_getter(store, scan: dict | None = None):
    """Closes from the market store (sector ETFs, macro), else from the last scan's frames."""
    cache: dict[str, pd.Series | None] = {}
    frames = getattr((scan or {}).get("res"), "frames", None) or {}

    def get(sym: str) -> pd.Series | None:
        if sym not in cache:
            try:
                c = store.closes(sym) if store is not None else None
            except Exception:  # noqa: BLE001
                c = None
            if (c is None or not len(c)) and frames.get(sym) is not None and len(frames[sym]):
                c = frames[sym]["Close"]
            cache[sym] = c if c is not None and len(c) else None
        return cache[sym]
    return get


def bars_for(ticker: str, scan: dict | None, S: dict | None, store, now: datetime | None = None) -> pd.DataFrame | None:
    """Daily bars, the newest of: the last scan's frames, the Stocks bar cache, the market store (that order when equally
    new). BUG-30: the scan's always won, so a held stock's exit was judged on the last Find ideas run, however old."""
    from . import data as D
    frames = getattr((scan or {}).get("res"), "frames", None) or {}

    def options():
        yield frames.get(ticker), D.scan_fetched_at(scan, ticker)
        if S is not None:
            for src in D.SOURCES:
                yield D.read_cache(S, src, ticker), D.fetched_at(S, src, ticker)
        if store is not None:
            yield _bars_from_store(store, ticker), D.stored_at(store, ticker)
    return D.newest_bars(options(), now)


_PEERS: dict = {"res": None, "peers": None}   # the last scan's, kept until the next Find ideas run
_PEERS_LOCK = threading.Lock()


def _peers(scan: dict | None, S: dict | None) -> Peers | None:
    from .universe import is_index_like
    res = (scan or {}).get("res")
    frames = getattr(res, "frames", None) or {}
    if not frames:
        return None
    with _PEERS_LOCK:
        if _PEERS["res"] is None or _PEERS["res"]() is not res:
            _PEERS["peers"] = Peers({t: df["Close"] for t, df in frames.items()
                                     if df is not None and len(df) >= MIN_N and "Close" in df and not is_index_like(t, S)})
            _PEERS["res"] = weakref.ref(res)
        return _PEERS["peers"]


def idea_plan(ticker: str, scan: dict | None, S: dict | None, store, state: str | None = None) -> dict:
    """Exit plan + drivers for one scanned ticker (the Ideas detail). A PV long setup wins; otherwise the structurer's
    chart state picks the default plan."""
    picks = (scan or {}).get("picks")
    setup = None
    if picks is not None and len(picks):
        hit = picks[picks["ticker"] == ticker] if isinstance(picks, pd.DataFrame) else [p for p in picks if p.get("ticker") == ticker]
        if len(hit):
            row = hit.iloc[0] if isinstance(hit, pd.DataFrame) else hit[0]
            setup = row.get("setup") if row.get("side") == "LONG" else None
    if setup not in SETUPS:
        setup = STATE_SETUP.get(state or "")
    df = bars_for(ticker, scan, S, store)
    dr = drivers(ticker, None if df is None else df["Close"], closes_getter(store, scan), _peers(scan, S))
    plan = entry_plan(setup, levels(df), half=bool(dr.get("half_size")))
    return {"ticker": ticker, "plan": plan, "drivers": dr}


EARLY = {"early": "saved before that day's close, not on the close.",
         "undated": "that nobody knows the time of: it may be from before the close."}


def last_close(df: pd.DataFrame | None, now: datetime | None = None) -> dict | None:
    """{close, date, kind} of the last finished session in these bars: today's forming bar is a price, not a close."""
    from . import data as D
    if df is None or not len(df):
        return None
    kind = D.close_kind(df, now)
    if kind == "forming":
        if len(df) < 2:
            return None
        df, kind = df.iloc[:-1], "close"
    return {"close": round(float(df["Close"].iloc[-1]), 4), "date": df.index[-1].date().isoformat(), "kind": kind}


def held_plans(pos: dict | None, scan: dict | None, S: dict | None, store, now: datetime | None = None,
               risk: dict | None = None, structurer: dict | None = None, inputs: dict | None = None) -> dict:
    """One row per held stock/ETF ticker (index options left out), with drivers. Missing positions are missing, not empty.
    12 Dec: each row also carries `warnings` (earnings / ex-dividend on short legs, held_checks.py). Warnings never
    change the row's status. 23 Dec: `trades` = where each ONE trade on the ticker stands (trade_stand.py; `inputs` are the
    risk inputs). A fired exit rule is counted and shown beside the status, never folded into it."""
    from . import data as D
    from . import held_checks as HC
    from . import trade_stand as TS
    if not pos or pos.get("status") not in ("ok", "manual"):
        return {"status": "missing", "why": (pos or {}).get("note") or "Positions not loaded yet."}
    if (scan or {}).get("demo"):       # a demo run's bars are synthetic: they never judge a real holding
        scan = None
    today = clock.us_date(now)
    by_t: dict[str, list[dict]] = {}
    for r in pos.get("rows") or []:
        by_t.setdefault(r.get("symbol"), []).append(r)
    get, peers = closes_getter(store, scan), _peers(scan, S)
    ev, divs, marks = HC.events_from_structurer(structurer), HC.cached_dividends(S), HC.marks_by_leg(risk)
    rows, finished = [], {}
    for t, e in sorted((pos.get("agg") or {}).items()):
        if not t or t.upper() in INDEX_OPT:
            continue
        df = bars_for(t, scan, S, store, now)
        row = held_plan(t, e, by_t.get(t, []), levels(df), today)
        finished[t] = last_close(df, now)
        if df is not None:
            row["close_kind"] = D.close_kind(df, now)
            if row["close_kind"] in EARLY:      # the status was judged on a price that may not be the close
                row["early"] = f"Judged on the {df.index[-1]:%d %b} price {EARLY[row['close_kind']]} Update bars, then look again."
        row["drivers"] = drivers(t, None if df is None else df["Close"], get, peers, long=not row.get("short"))
        row["warnings"] = HC.leg_warnings(t, by_t.get(t, []), ev.get(t.upper()), divs, marks, today)
        rows.append(row)
    stands = TS.by_ticker(inputs, finished, now)
    for x in rows:
        x["trades"] = stands.get(x["ticker"], [])
    order = {"act": 0, "review": 1, "hold": 2, "missing": 3}
    rows.sort(key=lambda x: (order.get(x["status"], 9), x["ticker"]))
    counts = {k: sum(1 for x in rows if x["status"] == k) for k in order}
    counts["warn"] = sum(1 for x in rows if any(w.get("level") == "warn" for w in x.get("warnings") or []))
    counts["rules"] = sum(1 for x in rows for r in x["trades"] if r["state"] == "fired")
    have = inputs is not None and not inputs.get("demo")
    return {"status": "ok" if rows else "missing", "why": None if rows else "No stock or ETF positions held.", "rows": rows,
            "marks_at": inputs.get("as_of") if have else None,
            "trades_why": None if have else "Trade checks need the ONE report and IBKR's option prices: connect TWS and refresh Risk.",
            "counts": counts, "source": pos.get("source"), "saved_at": pos.get("saved_at"), "date": str(today),
            "basis": "A held long is judged on the 50-day trail (tested); the 20-day-low and 200-day lines are judgement. "
                     "Drivers are context only. Advice: the hub never places an exit."}
