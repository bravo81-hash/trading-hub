"""K4: yfinance daily bars (ETFs, ES/NQ futures, ^GSPC/^RUT/^NDX/^DJI history).

`download` is injectable: tests pass a function returning a pandas DataFrame shaped like
yf.download(..., group_by="ticker"). yfinance itself is imported only when no loader is given.
"""
from __future__ import annotations

import threading

import pandas as pd

from trading_hub.core import freshness
from trading_hub.sources import SourceError

freshness.register("yahoo", "Yahoo Finance", 6 * 60)
# from: OD desk/market.py:41 - yfinance shares module state between downloads: one at a time
YF_LOCK = threading.RLock()


# from: OD desk/market.py:64
def yf_symbol(tv: str) -> str:
    """TradingView form (AMEX:SPY, CME_MINI:ES1!) -> yfinance ticker."""
    _ex, _, tk = tv.partition(":") if ":" in tv else ("", "", tv)
    if tk.upper() == "ES1!":
        return "ES=F"
    if tk.upper() == "NQ1!":
        return "NQ=F"
    return tk.replace(".", "-").upper()


# from: OD desk/market.py:46
def clean(sub: pd.DataFrame) -> pd.DataFrame:
    """Drop rows whose close jumps >40% against both neighbours (a row from another symbol)."""
    c = sub["Close"]
    prev, nxt = c.shift(1), c.shift(-1)
    bad = ((c / prev - 1).abs() > 0.4) & ((c / nxt - 1).abs() > 0.4)
    return sub[~bad.fillna(False)]


def _default_download(symbols, period):
    import yfinance as yf
    with YF_LOCK:
        return yf.download(symbols, period=period, auto_adjust=False, progress=False, threads=True, group_by="ticker")


# from: OD desk/market.py:73 (fetch_yf, row building)
def fetch_bars(symbols: list[str], period: str = "2y", download=None, missing: list | None = None) -> list[tuple]:
    """Rows for bars_daily: raw OHLCV plus a `SYM|adj` copy scaled by Adj Close / Close.
    Tickers that came back absent or empty are appended to `missing` (when given)."""
    if not symbols:
        return []
    try:
        df = (download or _default_download)(symbols, period)
    except Exception as e:
        raise SourceError(f"yfinance: {type(e).__name__}: {e}") from e
    if df is None or len(df) == 0:
        raise SourceError("yfinance returned no rows")
    out = []
    for s in symbols:
        try:
            sub = df[s] if len(symbols) > 1 else df
            if isinstance(sub.columns, pd.MultiIndex):
                sub = sub.droplevel(0, axis=1)
            sub = clean(sub.dropna(subset=["Close"]))
        except KeyError:
            sub = None
        if sub is None or not len(sub):
            if missing is not None:
                missing.append(s)
            continue
        for d, r in sub.iterrows():
            v = float(r["Volume"]) if pd.notna(r.get("Volume")) else 0.0
            ds = d.strftime("%Y-%m-%d")
            out.append((s, ds, float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"]), v))
            if "Adj Close" in sub.columns:
                f = float(r["Adj Close"]) / float(r["Close"]) if pd.notna(r["Adj Close"]) and r["Close"] else 1.0
                ac = float(r["Adj Close"]) if pd.notna(r["Adj Close"]) else float(r["Close"])
                out.append((s + "|adj", ds, float(r["Open"]) * f, float(r["High"]) * f, float(r["Low"]) * f, ac, v))
    if not out:
        raise SourceError(f"yfinance: no rows for {', '.join(symbols)}")
    return out


def member_closes(tickers: list[str], period: str = "2y", download=None) -> pd.DataFrame:
    """Close prices, date x ticker, for the breadth members (K8 lists)."""
    def dl(sy, p):
        import yfinance as yf
        with YF_LOCK:
            return yf.download(sy, period=p, auto_adjust=False, progress=False, threads=True)
    try:
        px = (download or dl)(tickers, period)["Close"]
    except Exception as e:
        raise SourceError(f"yfinance members: {type(e).__name__}: {e}") from e
    return px.dropna(how="all")
