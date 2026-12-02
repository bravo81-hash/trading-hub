"""K8: S&P 500 / Nasdaq-100 members (Wikipedia) and SPY weights (State Street SPDR holdings)."""
from __future__ import annotations

import io

import pandas as pd

from trading_hub.core import freshness
from trading_hub.sources import Getter, SourceError, fetch_text

SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
NDX_URL = "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies"
SPY_URL = "https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-spy.xlsx"

freshness.register("members", "Index members", 7 * 24 * 60, market_hours_only=False)


# from: OD desk/market.py:171 (_members)
def parse_sp500(html: str) -> dict[str, str]:
    """{ticker: GICS sector} from the Wikipedia S&P 500 page."""
    try:
        sp = pd.read_html(io.StringIO(html))[0]
        return {str(r["Symbol"]).replace(".", "-"): r["GICS Sector"] for _, r in sp.iterrows()}
    except Exception as e:
        raise SourceError(f"S&P 500 list: {type(e).__name__}: {e}") from e


# from: OD desk/market.py:176
def parse_ndx(html: str) -> list[str]:
    for t in pd.read_html(io.StringIO(html)):
        col = next((c for c in t.columns if str(c).lower() in ("ticker", "symbol")), None)
        if col is not None and 90 <= len(t) <= 110:
            return [str(x).replace(".", "-") for x in t[col]]
    raise SourceError("Nasdaq-100 list: no member table")


def fetch_members(get: Getter | None = None) -> tuple[dict[str, str], list[str]]:
    sp = parse_sp500(fetch_text(SP500_URL, get, timeout=30))
    try:
        ndx = parse_ndx(fetch_text(NDX_URL, get, timeout=30))
    except SourceError:
        ndx = []  # OD carried on with S&P breadth only
    return sp, ndx


def parse_spy_weights(frame: pd.DataFrame) -> dict[str, float]:
    """SSGA holdings sheet (header row found by 'Ticker') -> {ticker: weight %}."""
    hdr = next((i for i, row in frame.iterrows() if "Ticker" in [str(x) for x in row.values]), None)
    if hdr is None:
        raise SourceError("SPY holdings: no Ticker column")
    df = frame.iloc[hdr + 1:]
    df.columns = [str(x) for x in frame.iloc[hdr].values]
    out = {}
    for _, r in df.iterrows():
        try:
            out[str(r["Ticker"]).replace(".", "-")] = float(r["Weight"])
        except (ValueError, TypeError, KeyError):
            continue
    if not out:
        raise SourceError("SPY holdings: no weights")
    return out


def fetch_spy_weights(loader=None) -> dict[str, float]:
    """loader(url) -> DataFrame (injectable); default reads the SSGA xlsx."""
    try:
        frame = (loader or (lambda u: pd.read_excel(u, header=None)))(SPY_URL)
    except Exception as e:
        raise SourceError(f"SPY holdings: {type(e).__name__}: {e}") from e
    return parse_spy_weights(frame)
