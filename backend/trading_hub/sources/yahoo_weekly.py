"""Weekly bars and yearly accounts from Yahoo's public chart service, for the Leaders page (G31).

Read-only. Injectable getter like the other sources. `*_or_none` returns None for a name Yahoo does not know or that
failed after a retry: the caller counts them and says how many are missing.
"""
from __future__ import annotations

import json
import time
from urllib.parse import quote

import pandas as pd

from trading_hub.sources import SourceError, fetch_text

CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
ACCOUNTS = "https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{}"
FIELDS = ("annualTotalAssets", "annualGrossProfit", "annualOperatingIncome", "annualOrdinarySharesNumber")


def parse_weekly(text: str) -> pd.DataFrame:
    """close (adjusted for splits and dividends), close_raw (splits only), volume; one row per week, labelled by Monday.
    `attrs["traded"]`: when it last traded (seconds, UTC), or None."""
    try:
        r = json.loads(text)["chart"]["result"][0]
        q = r["indicators"]["quote"][0]
        ix = pd.to_datetime(r["timestamp"], unit="s").normalize()
        df = pd.DataFrame({"close": r["indicators"]["adjclose"][0]["adjclose"], "close_raw": q["close"], "volume": q["volume"]},
                          index=ix - pd.to_timedelta(ix.day_of_week, unit="D"), dtype=float)
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise SourceError(f"Yahoo weekly bars: {type(e).__name__}: {e}") from e
    df = df[~df.index.duplicated(keep="last")]
    df = df[df["close"] > 0]
    df.attrs["traded"] = (r.get("meta") or {}).get("regularMarketTime")
    return df


def weekly(ticker: str, years: int = 11, get=None) -> pd.DataFrame:
    now = int(time.time())
    return parse_weekly(fetch_text(CHART.format(quote(ticker)), get=get, timeout=25, params={
        "period1": now - int(years * 365.25 * 86400), "period2": now, "interval": "1wk"}))


def accounts(ticker: str, get=None) -> dict[str, dict[str, float]]:
    now = int(time.time())
    text = fetch_text(ACCOUNTS.format(quote(ticker)), get=get, timeout=25, params={
        "symbol": ticker, "type": ",".join(FIELDS), "period1": now - 6 * 366 * 86400, "period2": now})
    out: dict[str, dict[str, float]] = {}
    try:
        for x in json.loads(text)["timeseries"]["result"]:
            k = x["meta"]["type"][0]
            out[k] = {p["asOfDate"]: float(p["reportedValue"]["raw"]) for p in x.get(k) or [] if p}
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise SourceError(f"Yahoo accounts: {type(e).__name__}: {e}") from e
    return out


def _tried(fn, ticker, get, tries: int = 3):
    for k in range(tries):
        try:
            return fn(ticker, get=get)
        except SourceError as e:
            if "HTTP 404" in str(e) or "HTTP 400" in str(e):
                return None
            if k + 1 < tries:
                time.sleep((10 if "HTTP 429" in str(e) else 1) * (k + 1))
    return None


def weekly_or_none(ticker: str, get=None) -> pd.DataFrame | None:
    return _tried(weekly, ticker, get)


def accounts_or_none(ticker: str, get=None) -> dict | None:
    return _tried(accounts, ticker, get)
