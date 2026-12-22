"""K10: Stooq daily bars (optional; skipped unless `stocks.data.stooq_apikey` is set in settings.local.yaml).

Stooq now answers scripts with a browser check, so without a key PV never calls it. The key is a
secret: it lives only in settings.local.yaml (git-ignored) and is never logged or returned by the API.
"""
from __future__ import annotations

import io

import pandas as pd

from trading_hub.core import freshness
from trading_hub.sources import SourceError, fetch_text

freshness.register("stooq", "Stooq", 24 * 60, market_hours_only=False, optional=True)   # backup source: off without a key
URL = "https://stooq.com/q/d/l/"


# from: pv scanner/data.py:350
def stooq_symbol(t: str) -> str:
    if t == "^VIX":
        return "^vix"
    return t.lower().replace("-", ".") + ".us" if "-" in t else t.lower() + ".us"


def daily_csv(ticker: str, apikey: str, get=None) -> pd.DataFrame:
    """One ticker's daily bars as a raw DataFrame (Date index). Raises SourceError when Stooq says no."""
    if not apikey:
        raise SourceError("Stooq skipped: no stooq_apikey in settings.local.yaml")
    params = {"s": stooq_symbol(ticker), "i": "d", "apikey": apikey}
    try:
        text = fetch_text(URL, get=get, params=params, timeout=15)
    except SourceError as e:  # don't echo the key back in the message
        raise SourceError(str(e).split("?")[0]) from None
    if not text.lstrip().lower().startswith("date"):
        raise SourceError("Stooq returned a browser check / no CSV")
    df = pd.read_csv(io.StringIO(text), index_col=0, parse_dates=True)
    if df.empty:
        raise SourceError("Stooq: empty CSV")
    return df
