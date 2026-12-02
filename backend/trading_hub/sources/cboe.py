"""K5: CBOE index history CSVs (VIX family, SKEW, VVIX, RVX, VXN)."""
from __future__ import annotations

import csv
import io
from datetime import datetime

from trading_hub.core import freshness
from trading_hub.sources import Getter, SourceError, fetch_text

CBOE = ["VIX9D", "VIX", "VIX3M", "VIX6M", "VIX1Y", "SKEW", "VVIX", "RVX", "VXN"]
URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/{}_History.csv"
# fixed maturities (calendar days) of the SPX volatility indices
CBOE_TENORS = [("VIX9D", 9), ("VIX", 30), ("VIX3M", 93), ("VIX6M", 183), ("VIX1Y", 365)]

freshness.register("cboe", "CBOE indexes", 24 * 60, market_hours_only=False)


# from: OD desk/history.py:39 (refresh_cboe, parsing part)
def parse_csv(sym: str, text: str) -> list[tuple[str, str, float]]:
    """CBOE history CSV -> [(symbol, ISO date, close)]. Uses CLOSE, else the last column (SKEW, VVIX)."""
    rd = csv.DictReader(io.StringIO(text))
    if not rd.fieldnames or "DATE" not in [f.strip().upper() for f in rd.fieldnames]:
        raise SourceError(f"{sym}: unexpected CBOE file format")
    names = {f.strip().upper(): f for f in rd.fieldnames}
    col = names.get("CLOSE") or rd.fieldnames[-1]
    rows = []
    for r in rd:
        try:
            d = datetime.strptime(r[names["DATE"]].strip(), "%m/%d/%Y").strftime("%Y-%m-%d")
            c = float(r[col])
        except (ValueError, TypeError, KeyError):
            continue
        if c == c:
            rows.append((sym, d, c))
    return rows


def fetch(symbols: list[str] | None = None, get: Getter | None = None) -> dict[str, list[tuple[str, str, float]]]:
    """Download each CBOE file. Raises SourceError when any fails (the caller keeps the cached rows)."""
    return {s: parse_csv(s, fetch_text(URL.format(s), get, timeout=30)) for s in (symbols or CBOE)}
