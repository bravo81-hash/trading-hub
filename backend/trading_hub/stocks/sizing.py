"""Size buckets from real market cap.

Order: market cap from Yahoo (cached for `size.refresh_days`, default 7) ->
20-day dollar volume as a fallback. TWS fundamentals need a separate
subscription (reqFundamentalData), so they are not used.

Buckets (v2.1, configurable): small <= $7B, mid $7-30B, large > $30B. Index-like ETFs are "index".
Score multipliers (from the chat: the edge is strongest in small caps and fades
in mega caps): small 1.0, mid 0.8, large 0.6, index 0.0.
"""

from __future__ import annotations

import logging

import concurrent.futures
import json
import time
from pathlib import Path

import pandas as pd

from .paths import cache_dir
from .universe import is_index_like

DEFAULT_MULT = {"small": 1.0, "mid": 1.0, "large": 1.0, "index": 0.0}   # v2.1: size acts through bucket evidence

log = logging.getLogger(__name__)


# from: pv scanner/sizing.py:27
def _cfg(settings: dict) -> dict:
    return settings.get("size", {}) or {}


# from: pv scanner/sizing.py:31
def multipliers(settings: dict) -> dict[str, float]:
    m = dict(DEFAULT_MULT)
    m.update({k: float(v) for k, v in (_cfg(settings).get("multipliers") or {}).items()})
    return m


# from: pv scanner/sizing.py:37
def _cache_file(settings: dict) -> Path:
    d = cache_dir(settings) / "meta"
    d.mkdir(parents=True, exist_ok=True)
    return d / "market_caps.json"


# from: pv scanner/sizing.py:43
def load_caps(settings: dict) -> dict:
    p = _cache_file(settings)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


# from: pv scanner/sizing.py:53
def save_caps(settings: dict, caps: dict) -> None:
    _cache_file(settings).write_text(json.dumps(caps, indent=1, sort_keys=True))


# from: pv scanner/sizing.py:57
def _yahoo_cap(t: str) -> float | None:
    import yfinance as yf

    tk = yf.Ticker(t)
    try:
        fi = tk.fast_info
        for k in ("market_cap", "marketCap"):
            try:
                v = fi[k]                 # yfinance FastInfo is a mapping (no dynamic getattr: order guard)
            except Exception:
                v = None
            if v:
                return float(v)
    except Exception:
        pass
    try:
        v = (tk.info or {}).get("marketCap")
        return float(v) if v else None
    except Exception:
        return None


# from: pv scanner/sizing.py:79
def refresh_caps(settings: dict, tickers: list[str], force: bool = False, fetcher=None,
                 progress=None) -> dict:
    """Fetch market caps that are missing or older than refresh_days. Never raises."""
    caps = load_caps(settings)
    days = float(_cfg(settings).get("refresh_days", 7))
    now = time.time()
    todo = [t for t in tickers if not is_index_like(t, settings) and (
        force or t not in caps or (now - caps[t].get("ts", 0)) > days * 86400)]
    if not todo:
        return caps
    get = fetcher or _yahoo_cap
    done = 0

    def one(t):
        try:
            return t, get(t)
        except Exception:
            return t, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for t, v in ex.map(one, todo):
            done += 1
            if v is not None or t not in caps:
                caps[t] = {"cap": v, "ts": now, "src": "Yahoo" if v else "none"}
            if progress:
                progress(done / len(todo), f"Market caps {done}/{len(todo)}")
    try:
        save_caps(settings, caps)
    except Exception:  # noqa: BLE001 - the cap cache is lost, the caps are still returned (BUG-12)
        log.warning("market-cap cache not written", exc_info=True)
    return caps


# from: pv scanner/sizing.py:112
def bucket_from_cap(cap: float | None, settings: dict) -> str | None:
    if not cap or cap <= 0:
        return None
    c = _cfg(settings)
    small_max = float(c.get("small_max_b", 7)) * 1e9
    large_above = float(c.get("large_above_b", 30)) * 1e9
    return "small" if cap <= small_max else ("large" if cap > large_above else "mid")


# from: pv scanner/sizing.py:121
def bucket_from_dollar_volume(df: pd.DataFrame, settings: dict) -> str | None:
    """Fallback: 20-day average dollar volume (rough; liquid small caps can look mid). None when volume is missing."""
    c = _cfg(settings)
    dv = float((df["Close"] * df["Volume"]).tail(20).mean()) if len(df) else float("nan")
    if dv != dv:
        return None
    if dv >= float(c.get("dv_large_m", 1000)) * 1e6:
        return "large"
    if dv >= float(c.get("dv_mid_m", 150)) * 1e6:
        return "mid"
    return "small"


# from: pv scanner/sizing.py:132
def assign_sizes(settings: dict, frames: dict[str, pd.DataFrame], caps: dict | None = None) -> dict[str, dict]:
    """-> {ticker: {"size": small|mid|large|index, "cap": float|None, "src": "market cap"|"$ volume"|"index"}}"""
    caps = caps if caps is not None else load_caps(settings)
    out = {}
    for t, df in frames.items():
        if is_index_like(t, settings):
            out[t] = {"size": "index", "cap": None, "src": "index-like ETF"}
            continue
        cap = (caps.get(t) or {}).get("cap")
        b = bucket_from_cap(cap, settings)
        if b:
            out[t] = {"size": b, "cap": cap, "src": "market cap"}
        else:
            b = bucket_from_dollar_volume(df, settings)
            if b is None:       # no cap and no volume: the size is unknown, so the neutral 'small' bucket is used and labelled as assumed
                out[t] = {"size": "small", "cap": None, "src": "assumed small (no market cap, no volume)"}
            else:
                out[t] = {"size": b, "cap": None, "src": "$ volume (no market cap)"}
    return out
