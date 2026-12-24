"""Index dips in shares (G30, 25 Dec 2026, docs/research/DIPS.md): the plain short dip on SPY, QQQ and IWM, for one look
a day while the US market is shut. Advice only: nothing here builds an order.

The rule (finished daily bars, never the forming one):
- uptrend: close above the 200-day average, and the 50-day average higher than 10 sessions ago;
- dip: RSI(2) closes below 10. Buy shares at the next US open;
- sell at the open after RSI(2) closes above 70, or after 10 trading days. No stop. One trade per ETF.
- 20% of the account per ETF. When the strict bounce (stocks/bounce.py) fires too, 40%, and the ten days start again.
The strict bounce is a subset of these dips, so its call spread and the doubled shares would be two bets on one signal.

The indicators are bounce.py's, and research/dip_bt runs this file: research and hub can't drift apart.
"""
from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.core.bars import SETTLE

from . import bounce as B
from .bounce import _date, _f

SIZE = {"size_pct": 20.0, "strict_pct": 40.0, "half": True}     # settings: stocks.bounce.dip_size_pct / dip_strict_pct / dip_half
COST = 0.0005          # each way, taken off every past trade shown
CASH_ACCOUNTS = ("SMSF",)
EVIDENCE = (
    "Daily bars to 3 Dec 2026, bought and sold at the next open, 0.05% each way. All 585 trades: 75% won, +0.69% on the first "
    "buy, profit factor 2.52. Since 2018: 188 trades (21 a year), 73% won, +0.45%, profit factor 1.69, so the edge has shrunk "
    "(+0.88% before 2009). The half added on the strict signal: 56 trades since 2018, +1.12%, profit factor 3.15. At 20% and 40% "
    "of the account it added about 3.3% a year to cash since 2018, with a worst fall of 7.3%. Worst trade: IWM, February 2020, "
    "-17%. Stops made it worse. research/dip_bt, docs/research/DIPS.md."
)
TAG = "tested on daily bars"
CHECK_BARS = B.RULES["trend_len"] + B.RULES["slope_bars"]      # this many of the newest sessions must all be there, or the averages and RSI(2) are wrong
EARLY = datetime.min.replace(tzinfo=UTC)                       # a bar nobody can date: it may be the forming one


# ------------------------------------------------------------------ the rule
def entries(ind: pd.DataFrame, rules: dict | None = None) -> pd.Series:
    R = {**B.RULES, **(rules or {})}
    e = ind["uptrend"] & (ind["rsi2"] < R["rsi_in"])
    return (e & ind["rising50"] if R["use_slope"] else e).fillna(False)


def finished(df: pd.DataFrame, now: datetime | None = None, read_at: datetime | None = None) -> pd.DataFrame:
    """The bars of sessions that have closed. A bar without a close is no bar, and one that was read before its day had
    settled (`read_at`, 15 minutes after the close as in core/bars.py) is still the forming one, however late it is now."""
    now = clock.now_et(now)
    last = nyse.last_completed_session(now)
    df = df[df["Close"] > 0]
    if len(df) and pd.Timestamp(df.index[-1]).date() > last:
        df = df[[pd.Timestamp(t).date() <= last for t in df.index]]
    if len(df):
        close = nyse.session_close(pd.Timestamp(df.index[-1]).date())
        if close is not None and (read_at or now) < close + timedelta(seconds=SETTLE):
            df = df.iloc[:-1]
    return df


def walk(ind: pd.DataFrame, rules: dict | None = None) -> tuple[list[dict], dict]:
    """One trade at a time. The strict bounce firing for the first time in a trade doubles it and starts its ten days again."""
    R = {**B.RULES, **(rules or {})}
    rsi, dip, strict, n = ind["rsi2"].to_numpy(), entries(ind, rules).to_numpy(), B.entries(ind, "strict", rules).to_numpy(), len(ind)
    trades, cur, clock_from = [], None, 0
    for i in range(n):
        if cur is None:
            if dip[i]:
                cur, clock_from = {"entry_i": i, "entry": ind.index[i], "strict_i": i if strict[i] else None, "exit_i": None}, i
            continue
        why = "rsi" if rsi[i] > R["rsi_out"] else None
        if not why and strict[i] and cur["strict_i"] is None:
            cur["strict_i"], clock_from = i, i
        elif not why and i - clock_from >= R["max_hold"]:
            why = "time"
        if why:
            trades.append({**cur, "exit_i": i, "days": i - cur["entry_i"], "why": why})
            cur = None                       # nothing new is bought on the bar that sells
    if cur is not None:
        trades.append({**cur, "days": n - 1 - cur["entry_i"], "why": "open"})
        act = "buy" if cur["entry_i"] == n - 1 else "add" if cur["strict_i"] == n - 1 else "hold"
        return trades, {"action": act, "day": n - 1 - clock_from, "days_left": R["max_hold"] - (n - 1 - clock_from)}
    return trades, {"action": "sell" if trades and trades[-1]["exit_i"] == n - 1 else "none"}


def signals(df: pd.DataFrame, rules: dict | None = None, size: dict | None = None) -> tuple[pd.DataFrame, list[dict], dict]:
    """(indicators, trades, state) on the bars given. Each trade carries its fills at the open after each signal, and `ret`:
    the result on all the money in it, after costs."""
    ind, Z = B.indicators(df, rules), {**SIZE, **(size or {})}
    trades, state = walk(ind, rules)
    opens, n = df["Open"].astype(float).to_numpy(), len(ind)

    def fill(i: int | None) -> tuple:
        if i is None or i + 1 >= n:
            return None, None
        return ind.index[i + 1], float(opens[i + 1]) if opens[i + 1] > 0 else None
    for t in trades:
        (t["buy_day"], t["buy"]), (t["sell_day"], t["sell"]) = fill(t["entry_i"]), fill(t["exit_i"])
        late = t["strict_i"] is not None and t["strict_i"] > t["entry_i"]
        t["add_day"], t["add"] = fill(t["strict_i"]) if late else (None, None)
        got = lambda px: t["sell"] * (1 - COST) / (px * (1 + COST)) - 1  # noqa: B023
        t["ret"] = None
        if t["buy"] and t["sell"] and (t["add"] or not late):
            w = Z["size_pct"] / Z["strict_pct"] if late else 1.0
            t["ret"] = w * got(t["buy"]) + ((1 - w) * got(t["add"]) if late else 0.0)
    return ind, trades, state


# ------------------------------------------------------------------ sizes
def accounts(risk: dict | None) -> list[dict]:
    """Each account's value and free cash in US$, None where TWS hasn't said."""
    risk = risk or {}
    feed = risk.get("_feed") or {}
    rates, bal, per = feed.get("usd_rates") or {}, feed.get("balances") or {}, risk.get("per_account") or {}
    cur = {a: (v.get("nav_currency") or "").upper() for a, v in per.items()}
    by_cur = {cur[a]: float(rates[a]) for a in per if rates.get(a)}      # as macro.nav_usd: TWS sends the rate for some accounts only
    out = []
    for a, v in per.items():
        rate = 1.0 if cur[a] == "USD" else rates.get(a) or by_cur.get(cur[a])
        nav, b = v.get("nav"), bal.get(a) or {}
        cash = [b[k] for k in ("TotalCashValue", "AvailableFunds") if b.get(k) is not None]
        out.append({"name": a, "nav_usd": nav / rate if nav is not None and rate else None,
                    "cash_usd": min(cash) / rate if cash and rate else None, "cash_only": a in CASH_ACCOUNTS})
    return out


def shares(acc: dict, pct: float, price: float, orders: int = 1) -> dict:
    """Whole shares for `pct` of the account. In a cash account no more than its free cash buys, split over the `orders` of the day."""
    if not acc["nav_usd"] or not price or price <= 0:
        return {"name": acc["name"], "n": None, "usd": None, "why": "the account's value in US$ isn't known: connect TWS"}
    want = math.floor(acc["nav_usd"] * pct / 100 / price)
    n, why = want, None
    if acc["cash_only"]:
        if acc["cash_usd"] is None:
            why = "free cash not known: check it before you order"
        elif want * price > acc["cash_usd"] / orders:
            n = max(0, math.floor(acc["cash_usd"] / orders / price))
            why = f"free cash of ${max(0, acc['cash_usd']):,.0f} is the limit" + (f", split over {orders}" if orders > 1 else "")
    if not n and not why:
        why = "one share is more than this size"
    return {"name": acc["name"], "n": n, "usd": round(n * price), "why": why}


# ------------------------------------------------------------------ the view
def _missing(ticker: str, why: str, status: str = "missing") -> dict:
    return {"ticker": ticker, "status": status, "why": why, "action": None}


def hole(df: pd.DataFrame) -> bool:
    """A US session is missing among the newest bars."""
    got = [pd.Timestamp(t).date() for t in df.index[-CHECK_BARS:]]
    return len(got) > 1 and not set(nyse.trading_days(got[0], got[-1])) <= set(got)


def fill(df: pd.DataFrame, rows: pd.DataFrame) -> pd.DataFrame:
    """Saved bars plus what TWS sent: every TWS bar from the newest saved one on (that one may have been saved while it was
    forming), and any older day the saved bars lack. Both are adjusted for dividends, but the saved ones only for those
    known when they were saved. So the saved bars are put on TWS's scale by the last finished day both have: a dividend
    paid since then is no price fall. Unchanged when there is no such day."""
    rows, last = rows[rows["Close"] > 0], df.index[-1]
    both = [t for t in rows.index if t < last and t in df.index and df["Close"].loc[t] > 0]
    if not both or rows.index[-1] < last:
        return df
    k = float(rows["Close"].loc[both[-1]]) / float(df["Close"].loc[both[-1]])
    saved = df[df.index < last].copy()
    if abs(k - 1) > 2e-4:                  # less is rounding to the cent
        saved[["Open", "High", "Low", "Close"]] = saved[["Open", "High", "Low", "Close"]] * k
    return pd.concat([saved, rows[(rows.index >= last) | ~rows.index.isin(df.index)]]).sort_index()


def view(ticker: str, df: pd.DataFrame | None, *, size: dict | None = None, now: datetime | None = None, read_at: datetime | None = None) -> dict:
    R, Z, now = B.RULES, {**SIZE, **(size or {})}, clock.now_et(now)
    done = None if df is None else finished(df, now, read_at)
    if done is None or len(done) < R["trend_len"] + 5:
        return _missing(ticker, f"Need {R['trend_len'] + 5}+ daily bars for {ticker}: press Refresh data.")
    as_of = pd.Timestamp(done.index[-1]).date()
    behind = clock.sessions_behind(as_of, now)
    if behind == 1 and now < nyse.session_close(nyse.last_completed_session(now)) + timedelta(seconds=SETTLE):
        return {**_missing(ticker, "The day has just closed. Its last price settles 15 minutes after the close: the answer comes then.", "old"), "as_of": as_of.isoformat()}
    if behind:
        return {**_missing(ticker, f"The newest finished bar is {behind} session{'s' if behind > 1 else ''} old, so there is no answer for the next open. Press Refresh data.", "old"), "as_of": as_of.isoformat()}
    if hole(done):
        return {**_missing(ticker, "A day is missing in the bars the averages and RSI(2) need, so there is no answer. The hub fills it from TWS when that is connected; else press Refresh data.", "old"), "as_of": as_of.isoformat()}
    ind, trades, state = signals(done, size=Z)
    act, last, n = state["action"], ind.iloc[-1], len(ind)
    due = nyse.session_open(nyse.next_trading_day(as_of))
    cur = trades[-1] if act in ("buy", "add", "hold") else None
    strict = bool(cur and cur["strict_i"] is not None)
    half = 0.5 if Z["half"] else 1.0
    total = (Z["strict_pct"] if strict else Z["size_pct"]) * half
    pct = (Z["strict_pct"] - Z["size_pct"]) * half if act == "add" else total      # an add buys the difference
    price = float(last["close"])
    past = [t for t in trades if t["ret"] is not None]
    moves = [100 * t["ret"] for t in past]
    out = {
        "ticker": ticker, "status": "ok", "as_of": as_of.isoformat(), "action": act, "price": _f(price),
        "due": clock.et_and_melbourne(due), "passed": now >= due, "strict": strict, "size_pct": pct, "total_pct": total, "half": bool(Z["half"]),
        "tests": [
            {"key": "trend", "label": "Close above the 200-day", "value": _f(price), "limit": _f(last["sma200"]), "pass": bool(last["uptrend"])},
            {"key": "rising50", "label": "50-day average rising", "value": _f(last["sma50"]), "limit": _f(ind["sma50"].iat[-1 - R["slope_bars"]]), "pass": bool(last["rising50"])},
            {"key": "rsi2", "label": f"RSI(2) below {R['rsi_in']:g}", "value": _f(last["rsi2"], 1), "limit": R["rsi_in"], "pass": bool(last["rsi2"] < R["rsi_in"])}],
        "accounts": [],
        "history": [{"buy": _date(t["buy_day"]), "sell": _date(t["sell_day"]), "days": t["days"], "why": t["why"], "strict": t["strict_i"] is not None,
                     "pct": _f(100 * t["ret"])} for t in past[-6:]],
        "stats": {"n": len(past), "win_pct": _f(100 * np.mean([m > 0 for m in moves]), 0) if past else None, "avg_pct": _f(np.mean(moves)) if past else None,
                  "from": _date(ind.index[R["trend_len"]])},
        "trade": None}
    if cur:
        out["trade"] = {"signal": _date(cur["entry"]), "buy_day": _date(cur["buy_day"]), "buy": _f(cur["buy"]), "day": state["day"], "days_left": state["days_left"],
                        "move_pct": _f(100 * (price / cur["buy"] - 1)) if cur["buy"] else None}
    elif act == "sell":
        t = trades[-1]
        out["trade"] = {"signal": _date(t["entry"]), "buy_day": _date(t["buy_day"]), "buy": _f(t["buy"]), "day": t["days"], "days_left": 0, "why": t["why"],
                        "move_pct": _f(100 * (price / t["buy"] - 1)) if t["buy"] else None}
    out["if_closed_now"] = None
    if len(df[df["Close"] > 0]) > n:         # the forming bar, as a look ahead only: it decides nothing
        ind2, _, st2 = signals(df[df["Close"] > 0])
        out["if_closed_now"] = {"action": st2["action"], "price": _f(ind2["close"].iat[-1]), "rsi2": _f(ind2["rsi2"].iat[-1], 1)}
    tail = ind.tail(60)
    days = set(tail.index)
    out["chart"] = {"t": [_date(x) for x in tail.index], "c": [_f(x) for x in tail["close"]], "sma200": [_f(x) for x in tail["sma200"]], "sma50": [_f(x) for x in tail["sma50"]],
                    "rsi2": [_f(x, 1) for x in tail["rsi2"]],
                    "buys": [[_date(t["buy_day"]), _f(t["buy"])] for t in trades if t["buy_day"] in days and t["buy"]],
                    "adds": [[_date(t["add_day"]), _f(t["add"])] for t in trades if t["add_day"] in days and t["add"]],
                    "sells": [[_date(t["sell_day"]), _f(t["sell"])] for t in trades if t["sell_day"] in days and t["sell"]]}
    return out


def build(get, risk: dict | None, *, size: dict | None = None, now: datetime | None = None, read_at: dict | None = None) -> dict:
    """get(sym) -> daily OHLC bars (a forming one may be the last) or None. read_at: when each ETF's newest bar was read; one it
    doesn't date counts as early."""
    accts, Z = accounts(risk), {**SIZE, **(size or {})}
    rows = [view(t, get(t), size=Z, now=now, read_at=None if read_at is None else read_at.get(t) or EARLY) for t in B.TICKERS]
    ok = [r for r in rows if r["status"] == "ok"]
    orders = [r for r in ok if r["action"] in ("buy", "add")]
    for r in orders:
        r["accounts"] = [shares(a, r["size_pct"], r["price"], len(orders)) for a in accts]
    after = sum(r["total_pct"] for r in ok if r["action"] in ("buy", "add", "hold"))      # of each account, when the orders are filled
    return {"status": "ok" if len(ok) == len(rows) else "part" if ok else "missing", "rows": rows, "size": Z, "tag": TAG, "evidence": EVIDENCE,
            "orders_pct": _f(sum(r["size_pct"] for r in orders), 0), "after_pct": _f(after, 0),
            "buy": [r["ticker"] for r in orders], "sell": [r["ticker"] for r in ok if r["action"] == "sell"],
            "due": next((r["due"] for r in ok), None), "passed": next((r["passed"] for r in ok), None),
            "asked_at": datetime.now(UTC).isoformat(timespec="seconds")}


def size_cfg(cfg: dict) -> dict:
    """stocks.bounce.dip_* in the settings -> sizes."""
    return {"size_pct": float(cfg.get("dip_size_pct", SIZE["size_pct"])), "strict_pct": float(cfg.get("dip_strict_pct", SIZE["strict_pct"])), "half": bool(cfg.get("dip_half", SIZE["half"]))}
