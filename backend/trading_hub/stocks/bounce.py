"""Triple oversold bounce on SPY, QQQ and IWM (docs/research/BOUNCE.md, 19 Dec 2026). Advice only: nothing here
builds an order.

The setup (daily bars, decided in the last hour on the forming bar):
- trend: close above its 200-day average, and the 50-day average higher than 10 sessions ago (added 19 Dec after the
  research session's follow-up test: it drops dips taken while the trend is rolling over; switch: rules use_slope);
- Bollinger %B (20 days, 2 standard deviations) below 0.10;
- RSI(2) below 10 and Stochastic %K(14, 3) below 20 ("strict", the rule to trade);
  "loose" (Gemini's variant) is %B below 0.10 and (RSI(2) below 15 or %K(5, 3) below 20): about twice the trades,
  lower quality, shown for reference only.
Trade: buy a ~30 DTE call debit spread (long the at-the-money call, short the 0.25-delta call). Exit on the first close
with RSI(2) above 70, or after 10 trading days. No stop: the debit is the most you can lose. One trade per ETF; when
two or three fire together they are one market bet, so they share one trade's risk.

Every function here is pure (bars in, numbers out) so the research script (research/bounce_bt) and the hub use the
same signal. Indicator maths match the TradingView indicator "Triple Oversold Bounce (BB + RSI2 + Stoch)" v4
(population standard deviation, Wilder RSI, %K = 3-day average of the raw stochastic).
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

from trading_hub.core import clock
from trading_hub.core.pricing import bs_greeks, bs_price

TICKERS = ("SPY", "QQQ", "IWM")
# Each ETF's own implied-vol index, used only when the hub has no real IV for the ETF (model price, labelled).
VOL_INDEX = {"SPY": "VIX", "QQQ": "VXN", "IWM": "RVX"}
IV_OK = (0.03, 1.5)   # annual IV an index ETF can plausibly have (the 2020 peak was near 0.85)
RULES = {
    "bb_len": 20, "bb_mult": 2.0, "pctb_max": 0.10, "rsi_len": 2, "rsi_in": 10.0, "rsi_in_loose": 15.0, "rsi_out": 70.0,
    "stoch_len": 14, "stoch_len_loose": 5, "stoch_smooth": 3, "stoch_max": 20.0, "trend_len": 200, "max_hold": 10,
    "use_slope": True, "slope_len": 50, "slope_bars": 10,
    "dte": 30, "short_delta": 0.25, "rate": 0.04, "div": 0.013, "iv_from_index": 0.9,
}
EVIDENCE = (
    "Daily bars 2000-2026 (TradingView, SPY/QQQ/IWM), entry and exit at the close, rising 50-day filter on. The ETF move "
    "alone: 143 trades, 83% winners, +1.1% a trade in about 4 days (any uptrend day held 4 days: +0.15%, 57%). The 30 DTE "
    "call debit spread, priced with Black-Scholes from each ETF's vol index (VIX/VXN/RVX x 0.9 plus a skew) with "
    "half-spread and commission costs: 140 trades, 76% winners, +14% a trade on the debit, profit factor 2.85 (2003-13 "
    "3.19, 2014-26 2.59, 2022-26 2.02). Those bars are not adjusted for dividends; adjusted, 2022-26 falls to about 1.4. "
    "Without the 50-day filter: 169 trades, PF 2.21. About 6 trades a year, so it adds "
    "little to NAV: 3% risk a trade with clusters sharing one budget made +1.6% a year with a -7% worst drawdown. Model "
    "prices, not recorded quotes: paper-trade first. research/bounce_bt, docs/research/BOUNCE.md."
)
TAG = "tested (model-priced)"


# ------------------------------------------------------------------ indicators
def _rsi(close: pd.Series, n: int) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.mask((dn == 0) & (up > 0), 100.0)


def _stoch_k(df: pd.DataFrame, n: int, smooth: int) -> pd.Series:
    lo = df["Low"].rolling(n).min()
    hi = df["High"].rolling(n).max()
    raw = 100 * (df["Close"] - lo) / (hi - lo).replace(0, np.nan)
    return raw.rolling(smooth).mean()


def indicators(df: pd.DataFrame, rules: dict | None = None) -> pd.DataFrame:
    """df: daily OHLC (columns Open High Low Close) -> the four tests' inputs per day."""
    R = {**RULES, **(rules or {})}
    c = df["Close"].astype(float)
    mid = c.rolling(R["bb_len"]).mean()
    dev = R["bb_mult"] * c.rolling(R["bb_len"]).std(ddof=0)
    out = pd.DataFrame(index=df.index)
    out["close"] = c
    out["bb_mid"], out["bb_lo"], out["bb_hi"] = mid, mid - dev, mid + dev
    out["pctb"] = ((c - (mid - dev)) / (2 * dev)).where(dev > 0)
    out["rsi2"] = _rsi(c, R["rsi_len"])
    out["k14"] = _stoch_k(df, R["stoch_len"], R["stoch_smooth"])
    out["k5"] = _stoch_k(df, R["stoch_len_loose"], R["stoch_smooth"])
    out["sma200"] = c.rolling(R["trend_len"]).mean()
    out["uptrend"] = c > out["sma200"]
    out["sma50"] = c.rolling(R["slope_len"]).mean()
    out["rising50"] = out["sma50"] > out["sma50"].shift(R["slope_bars"])
    return out


def entries(ind: pd.DataFrame, mode: str = "strict", rules: dict | None = None) -> pd.Series:
    R = {**RULES, **(rules or {})}
    base = ind["uptrend"] & (ind["pctb"] < R["pctb_max"])
    if R["use_slope"]:
        base = base & ind["rising50"]
    if mode == "loose":
        return (base & ((ind["rsi2"] < R["rsi_in_loose"]) | (ind["k5"] < R["stoch_max"]))).fillna(False)
    return (base & (ind["rsi2"] < R["rsi_in"]) & (ind["k14"] < R["stoch_max"])).fillna(False)


def walk(ind: pd.DataFrame, entry: pd.Series, rules: dict | None = None) -> tuple[list[dict], dict]:
    """One trade at a time, the same state machine as the TradingView indicator. Returns (trades, state now).
    A trade: entry/exit row positions, dates, closes, days held and why it ended ('rsi', 'time' or 'open')."""
    R = {**RULES, **(rules or {})}
    rsi, ent, c = ind["rsi2"].to_numpy(), entry.to_numpy(), ind["close"].to_numpy()
    trades, cur, held = [], None, 0
    for i in range(len(ind)):
        exit_now = False
        if cur is not None:
            held += 1
            if rsi[i] > R["rsi_out"] or held >= R["max_hold"]:
                cur.update(exit_i=i, exit=ind.index[i], exit_close=float(c[i]), days=held,
                           why="rsi" if rsi[i] > R["rsi_out"] else "time")
                trades.append(cur)
                cur, exit_now = None, True
        if cur is None and bool(ent[i]) and not exit_now:
            cur, held = {"entry_i": i, "entry": ind.index[i], "entry_close": float(c[i])}, 0
    n = len(ind) - 1
    if cur is not None:
        state = {"status": "holding", "day": held, "entry": cur["entry"], "entry_close": cur["entry_close"],
                 "new_today": cur["entry_i"] == n}
        trades.append({**cur, "exit_i": None, "exit": None, "exit_close": None, "days": held, "why": "open"})
    elif trades and trades[-1]["exit_i"] == n:
        state = {"status": "exit_today", "why": trades[-1]["why"], "day": trades[-1]["days"]}
    else:
        state = {"status": "flat"}
    state["setup_today"] = bool(len(ind) and ent[n])
    state["repeat_setup"] = state["setup_today"] and state["status"] == "holding" and not state.get("new_today")
    return trades, state


# ------------------------------------------------------------------ the spread
def _strike_step(spot: float) -> float:
    return 1.0 if spot >= 25 else 0.5


def spread_plan(spot: float, iv: float, dte: int | None = None, rules: dict | None = None) -> dict:
    """Long the at-the-money call, short the call nearest 0.25 delta (at least 1% of spot above), model-priced at mid.
    Debit = most you can lose; width - debit = most you can make."""
    R = {**RULES, **(rules or {})}
    dte = int(dte or R["dte"])
    T, r, q = dte / 365.0, R["rate"], R["div"]
    step = _strike_step(spot)
    k1 = round(spot / step) * step
    gap = max(step, round(0.01 * spot / step) * step)
    best = None
    k = k1 + gap
    while k <= spot * 1.25:
        d = bs_greeks(spot, k, T, r, q, iv, "C")["delta"]
        if best is None or abs(d - R["short_delta"]) < abs(best[1] - R["short_delta"]):
            best = (k, d)
        if d < R["short_delta"] - 0.05:
            break
        k += step
    k2 = best[0] if best else k1 + gap
    long_px, short_px = bs_price(spot, k1, T, r, q, iv, "C"), bs_price(spot, k2, T, r, q, iv, "C")
    debit = long_px - short_px
    g1, g2 = bs_greeks(spot, k1, T, r, q, iv, "C"), bs_greeks(spot, k2, T, r, q, iv, "C")
    width = k2 - k1
    return {"dte": dte, "long_strike": k1, "short_strike": k2, "width": width, "debit": round(debit, 2),
            "max_gain": round(width - debit, 2), "breakeven": round(k1 + debit, 2),
            "reward_risk": round((width - debit) / debit, 2) if debit > 0 else None,
            "delta": round(g1["delta"] - g2["delta"], 3), "short_delta": round(g2["delta"], 3), "iv": round(iv, 4)}


def contracts(nav_usd: float | None, risk_pct: float, debit: float | None, share: int = 1) -> dict:
    """Spreads to buy so the debit (= max loss) is risk_pct of NAV, split across `share` ETFs firing together."""
    if not nav_usd or not debit or debit <= 0:
        return {"n": None, "risk_usd": None, "why": "needs NAV and a debit"}
    budget = nav_usd * risk_pct / 100.0 / max(1, share)
    n = int(budget // (debit * 100))
    return {"n": n, "risk_usd": round(n * debit * 100), "budget_usd": round(budget),
            "why": None if n else f"one spread (${debit * 100:,.0f}) is more than the ${budget:,.0f} budget"}


# ------------------------------------------------------------------ the view
def _f(x, nd=2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else round(x, nd)


def _date(x) -> str | None:
    return None if x is None else str(pd.Timestamp(x).date())


def ticker_view(ticker: str, df: pd.DataFrame | None, iv: tuple[float, str] | None, *, today: date,
                live: bool = False, rules: dict | None = None) -> dict:
    R = {**RULES, **(rules or {})}
    if df is None or len(df) < R["trend_len"] + 5:
        return {"ticker": ticker, "status": "missing",
                "why": f"Need {R['trend_len'] + 5}+ daily bars for {ticker}: press Refresh data on Stocks > Macro."}
    ind = indicators(df, R)
    ent = entries(ind, "strict", R)
    trades, state = walk(ind, ent, R)
    loose_today = bool(entries(ind, "loose", R).iat[-1])
    last = ind.iloc[-1]
    as_of = pd.Timestamp(ind.index[-1]).date()
    behind = clock.sessions_behind(as_of)
    tests = [
        {"key": "trend", "label": "Close above the 200-day", "value": _f(last["close"]), "limit": _f(last["sma200"]),
         "pass": bool(last["uptrend"]) if not pd.isna(last["sma200"]) else None},
        {"key": "rising50", "label": f"{R['slope_len']}-day rising ({R['slope_bars']} sessions)", "value": _f(last["sma50"]),
         "limit": _f(ind["sma50"].iat[-1 - R["slope_bars"]]) if len(ind) > R["slope_bars"] else None,
         "pass": None if pd.isna(last["sma50"]) else bool(last["rising50"]), "off": not R["use_slope"]},
        {"key": "pctb", "label": f"%B below {R['pctb_max']:g}", "value": _f(last["pctb"], 3), "limit": R["pctb_max"],
         "pass": None if pd.isna(last["pctb"]) else bool(last["pctb"] < R["pctb_max"])},
        {"key": "rsi2", "label": f"RSI(2) below {R['rsi_in']:g}", "value": _f(last["rsi2"], 1), "limit": R["rsi_in"],
         "pass": None if pd.isna(last["rsi2"]) else bool(last["rsi2"] < R["rsi_in"])},
        {"key": "k14", "label": f"Stochastic %K(14) below {R['stoch_max']:g}", "value": _f(last["k14"], 1),
         "limit": R["stoch_max"], "pass": None if pd.isna(last["k14"]) else bool(last["k14"] < R["stoch_max"])},
    ]
    plan, iv_bad = None, None
    if iv and not IV_OK[0] <= iv[0] <= IV_OK[1]:   # a unit or data slip must never become a price and a lot count
        iv_bad = f"The IV read for {ticker} is {iv[0] * 100:,.0f}% ({iv[1]}), outside {IV_OK[0]:.0%}-{IV_OK[1]:.0%}: no prices"
        iv = None
    if iv:
        plan = {**spread_plan(float(last["close"]), iv[0], rules=R), "iv_source": iv[1]}
    done = [t for t in trades if t["why"] != "open"]
    hist = [{"entry": _date(t["entry"]), "exit": _date(t["exit"]), "days": t["days"], "why": t["why"],
             "move_pct": _f(100 * (t["exit_close"] / t["entry_close"] - 1), 2)} for t in done[-5:]]
    moves = [h["move_pct"] for h in (
        {"move_pct": 100 * (t["exit_close"] / t["entry_close"] - 1)} for t in done)]
    stats = {"n": len(moves), "win_pct": _f(100 * np.mean([m > 0 for m in moves]), 0) if moves else None,
             "avg_move_pct": _f(np.mean(moves), 2) if moves else None,
             "from": _date(ind.index[R["trend_len"]]) if len(ind) > R["trend_len"] else None}
    st = {k: (_date(v) if k == "entry" else v) for k, v in state.items()}
    if st["status"] == "holding":
        st["move_pct"] = _f(100 * (float(last["close"]) / st["entry_close"] - 1), 2)
        st["days_left"] = R["max_hold"] - st["day"]
    action = ("enter" if state.get("new_today") else "exit" if state["status"] == "exit_today"
              else "hold" if state["status"] == "holding" else "none")
    tail = ind.tail(60)
    chart = {"t": [_date(x) for x in tail.index], "c": [_f(x) for x in tail["close"]],
             "lo": [_f(x) for x in tail["bb_lo"]], "mid": [_f(x) for x in tail["bb_mid"]], "hi": [_f(x) for x in tail["bb_hi"]],
             "sma200": [_f(x) for x in tail["sma200"]], "rsi2": [_f(x, 1) for x in tail["rsi2"]],
             "k14": [_f(x, 1) for x in tail["k14"]],
             "entries": [_date(t["entry"]) for t in trades if t["entry"] >= tail.index[0]],
             "exits": [_date(t["exit"]) for t in done if t["exit"] >= tail.index[0]]}
    return {"ticker": ticker, "status": "ok", "as_of": as_of.isoformat(), "sessions_behind": behind, "live_bar": live,
            "tests": tests, "setup_today": bool(ent.iat[-1]), "loose_today": loose_today, "state": st, "action": action,
            "plan": plan, "iv_missing": iv_bad or (None if iv else "No IV for this ETF yet (Yahoo IV sweep or vol index): no prices"),
            "history": hist, "stats": stats, "chart": chart}


def build(get, iv_for, *, nav_usd: float | None = None, risk_pct: float = 3.0, today: date | None = None,
          live: set[str] | None = None, rules: dict | None = None) -> dict:
    """get(sym) -> daily OHLC DataFrame or None; iv_for(sym) -> (iv, source) or None."""
    today = today or clock.us_date()
    rows = [ticker_view(t, get(t), iv_for(t), today=today, live=t in (live or set()), rules=rules) for t in TICKERS]
    ok = [r for r in rows if r["status"] == "ok"]
    firing = [r["ticker"] for r in ok if r["action"] == "enter"]
    share = max(1, len(firing))
    for r in ok:
        p = r.get("plan")
        r["size"] = contracts(nav_usd, risk_pct, p["debit"] if p else None, share if r["action"] == "enter" else 1)
    return {"status": "ok" if ok else "missing", "as_of": today.isoformat(), "rows": rows, "firing": firing,
            "cluster": len(firing) >= 2, "risk_pct": risk_pct, "nav_usd": _f(nav_usd, 0), "rules": RULES,
            "tag": TAG, "evidence": EVIDENCE,
            "cluster_note": ("Two or more ETFs firing together are one market bet: they share one trade's risk "
                             "(the budget is split between them)."),
            "how": ["Check after 15:30 ET on the forming daily bar (the 15:30 price matched the close's signal on 28 of "
                    "35 signal days, 2024-26).",
                    "Enter: buy the call debit spread, about 30 days out (long at the money, short near 0.25 delta), "
                    "at mid or a little worse.",
                    "Exit: the first close with RSI(2) above 70, or on the 10th trading day. Close the spread in the "
                    "last hour. No stop: the debit is the stop.",
                    "Skip a new signal while that ETF's trade is open (grey 'already in trade')."]}
