"""K7: iShares IWM holdings CSV (Russell 2000 membership for the PV liquid small-cap slice, G2).

Public, read-only. `fetch_holdings(url, get=...)` takes an injectable getter so tests stay offline;
a web page instead of a CSV, or a short file, raises SourceError (never an empty list).
"""
from __future__ import annotations

import csv
import io

from trading_hub.core import freshness
from trading_hub.sources import SourceError, fetch_text

freshness.register("ishares", "iShares IWM holdings", 8 * 24 * 60, market_hours_only=False)

US_EX = {"NASDAQ": "NASDAQ", "NYSE": "NYSE", "NYSE MKT LLC": "AMEX", "NYSE ARCA": "AMEX", "CBOE BZX": "BATS"}
DEFAULT_URLS = [
    "https://www.ishares.com/us/products/239710/ishares-russell-2000-etf/latest-holdings.csv",
    "https://www.ishares.com/us/products/239710/ishares-russell-2000-etf/1467271812596.ajax"
    "?fileType=csv&fileName=IWM_holdings&dataType=fund",
]


# from: pv scanner/russell.py:37
def _num(x) -> float | None:
    try:
        return float(str(x).replace(",", "").replace('"', "").strip())
    except (TypeError, ValueError):
        return None


# from: pv scanner/russell.py:44
def yahoo_symbol(t: str) -> str:
    return t.strip().upper().replace(" ", "-").replace(".", "-").replace("/", "-")


# from: pv scanner/russell.py:48
def parse_holdings(text: str) -> tuple[list[dict], str]:
    """iShares holdings CSV -> ([{ticker, tv, name, sector, mv, price}], as_of). Raises ValueError on HTML/garbage."""
    if not text or text.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        raise ValueError("not a CSV (the iShares site returned a web page)")
    lines = text.splitlines()
    as_of = ""
    for line in lines[:12]:
        if line.lower().startswith("fund holdings as of"):
            as_of = line.split(",", 1)[1].strip().strip('"')
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith("Ticker,"))
    except StopIteration:
        raise ValueError("no 'Ticker,' header in the holdings file") from None
    out, seen = [], set()
    for r in csv.DictReader(io.StringIO("\n".join(lines[start:]))):
        if (r.get("Asset Class") or "").strip() != "Equity":
            continue
        ex = US_EX.get((r.get("Exchange") or "").strip().upper())
        t = (r.get("Ticker") or "").strip()
        if not ex or not t or t == "-":
            continue
        y = yahoo_symbol(t)
        if y in seen:
            continue
        seen.add(y)
        out.append({"ticker": y, "tv": f"{ex}:{t.replace(' ', '.')}", "name": (r.get("Name") or "").strip(),
                    "sector": (r.get("Sector") or "").strip(), "mv": _num(r.get("Market Value")),
                    "price": _num(r.get("Price"))})
    if len(out) < 500:
        raise ValueError(f"only {len(out)} equity rows: not a full Russell 2000 file")
    return out, as_of


# from: pv scanner/russell.py:80
def download(url: str, get=None, timeout: float = 30) -> str:
    """Raw CSV text (BOM stripped). Raises SourceError when offline or on an HTTP error."""
    text = fetch_text(url, get=get, timeout=timeout, headers={"Accept": "text/csv,text/plain,*/*"})
    return text.lstrip("\ufeff")


def fetch_holdings(urls: list[str] | None = None, get=None, fresh=None) -> tuple[list[dict], str, str]:
    """(rows, as_of, url) from the first URL that gives a full file. Raises SourceError if none does."""
    errs = []
    for url in urls or DEFAULT_URLS:
        try:
            rows, as_of = parse_holdings(download(url, get=get))
        except (SourceError, ValueError) as e:
            errs.append(f"{type(e).__name__}: {e}"[:120])
            continue
        if fresh is not None:
            fresh.ok("ishares", as_of)
        return rows, as_of, url
    why = "; ".join(errs) or "no URL configured"
    if fresh is not None:
        fresh.failed("ishares", why)
    raise SourceError(f"iShares IWM holdings: {why}")
