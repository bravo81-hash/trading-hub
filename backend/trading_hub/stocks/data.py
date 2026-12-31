"""Data layer for the PV scan: TWS (read-only) -> yfinance -> (Stooq K10, only with an API key) -> stale cache.

LOOK-ONLY. This module only ever requests historical daily bars. It contains
no order, staging or cancel code, and it never opens a TWS connection: it borrows
the app's one read-only connection (core/tws.py, client 50) through `TwsReader`.

Each source keeps its own cache folder (cache/tws, cache/yfinance, cache/stooq)
so bars from different vendors are never mixed inside one series. Volume units
can differ by vendor; every signal uses volume relative to the same ticker's
own average, so the units cancel out.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from trading_hub.core import bars, clock
from trading_hub.core import calendar as nyse

from .paths import cache_dir
from .timeutil import now_et

COLS = ["Open", "High", "Low", "Close", "Volume"]


# from: pv scanner/data.py:34
@dataclass
class FetchResult:
    frames: dict[str, pd.DataFrame] = field(default_factory=dict)
    source_by_ticker: dict[str, str] = field(default_factory=dict)
    primary: str = "none"
    tws_port: int | None = None
    notes: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def sources_used(self) -> list[str]:
        return sorted(set(self.source_by_ticker.values()))


# ---------------------------------------------------------------- cache

# from: pv scanner/data.py:49
def _safe(t: str) -> str:
    return t.replace("^", "_idx_").replace("/", "_")


# from: pv scanner/data.py:53
def _cache_path(settings: dict, source: str, ticker: str) -> Path:
    d = cache_dir(settings) / source
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{_safe(ticker)}.parquet"


def _cache_files(settings: dict, source: str, ticker: str) -> list[Path]:
    """This ticker's cache files, newest first. Both kinds can be there: parquet from a time pyarrow was installed, CSV since."""
    p = _cache_path(settings, source, ticker)
    return sorted((f for f in (p, p.with_suffix(".csv")) if f.exists()), key=lambda f: -f.stat().st_mtime)


# from: pv scanner/data.py:59
def read_cache(settings: dict, source: str, ticker: str) -> pd.DataFrame | None:
    """The newest cache file that can be read. BUG-28: an old parquet used to win over a newer CSV, and without pyarrow it
    can't be read at all, so those names looked uncached and every scan downloaded their whole history again."""
    for f in _cache_files(settings, source, ticker):
        try:
            return normalise(pd.read_parquet(f) if f.suffix == ".parquet" else pd.read_csv(f, index_col=0, parse_dates=True))
        except Exception:  # noqa: BLE001 - no parquet engine, or a damaged file: try the other one
            continue
    return None


# from: pv scanner/data.py:75
def write_cache(settings: dict, source: str, ticker: str, df: pd.DataFrame) -> Path:
    p = _cache_path(settings, source, ticker)
    try:
        df.to_parquet(p)
    except Exception:  # pyarrow missing -> csv
        p = p.with_suffix(".csv")
        df.to_csv(p)
    return p


# from: pv scanner/data.py:83
def cache_age_days(settings: dict, source: str, ticker: str) -> float | None:
    files = _cache_files(settings, source, ticker)
    return (time.time() - files[0].stat().st_mtime) / 86400 if files else None


# ---------------------------------------------------------------- was the newest bar finished when it was saved? (BUG-30)
# A Find ideas run in the last hour saves today's bar as it stands at, say, 15:50 ET. After the close that bar carries the
# right date and the wrong close, so its date alone can't say it is up to date.
BAR_SETTLE = bars.SETTLE
SOURCES = ("tws", "yfinance", "stooq")   # the bar caches, the trusted one first
SAVED = {"tws": "TWS", "yfinance": "Yahoo", "stooq": "Stooq"}
MIN_BARS = 60            # fewer than this can't be classified or given exit levels, so they never win over a longer series
_MARKS_LOCK = threading.Lock()


def _fetched_file(settings: dict, source: str) -> Path:
    return _cache_path(settings, source, "x").with_name("_fetched.json")


def fetch_marks(settings: dict, source: str) -> dict:
    try:
        got = json.loads(_fetched_file(settings, source).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {t: v for t, v in got.items() if isinstance(v, (int, float))} if isinstance(got, dict) else {}


def mark_fetched(settings: dict, source: str, tickers: Iterable[str], at: float, kept: dict[str, float] | None = None) -> None:
    """Remember when these names were last asked for (the start of the download). The file time can't say it: the Yahoo
    cache keeps the time of its last full download there. `kept`: names whose early bar came back the same, with the time
    that bar is really from."""
    f = _fetched_file(settings, source)
    tmp = f.with_name(f"_fetched.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with _MARKS_LOCK:      # two downloads at once would each write back the marks they had read, and lose the other's
            tmp.write_text(json.dumps({**fetch_marks(settings, source), **{t: round(at) for t in tickers},
                                       **{t: round(x) for t, x in (kept or {}).items()}}), encoding="utf-8")
            os.replace(tmp, f)
    except OSError:      # never lose a scan over this: the bars then read as saved earlier, and are asked for again
        pass


def fetched_at(settings: dict, source: str, ticker: str, marks: dict | None = None) -> float | None:
    got = (fetch_marks(settings, source) if marks is None else marks).get(ticker)
    if got is not None:
        return float(got)
    files = _cache_files(settings, source, ticker)
    return files[0].stat().st_mtime if files else None


def bar_time(old: pd.DataFrame | None, new: pd.DataFrame, was: float | None, at: float) -> float:
    """When the newest bar of `new` is really from: `at`, or `was` when it is the same early bar as before (core/bars.py)."""
    if old is None or old.empty or new.empty or was is None or old.index[-1] != new.index[-1]:
        return at
    same = all(float(old[c].iloc[-1]) == float(new[c].iloc[-1]) for c in ("Open", "High", "Low", "Close"))
    return bars.fetch_time(new.index[-1].date(), same, was, at)


def stored_at(store, ticker: str) -> float | None:
    """When the market store fetched this name's newest bar. None = saved before 23 Dec 2026, or a store that can't say."""
    get = getattr(store, "bars_at", None)
    return get(ticker) if get else None


def scan_frames(scan: dict | None) -> dict:
    """The last Find ideas run's bars, or nothing when it was a demo run: synthetic prices never stand in for real ones."""
    return {} if (scan or {}).get("demo") else getattr((scan or {}).get("res"), "frames", None) or {}


def scan_fetched_at(scan: dict | None, ticker: str) -> float | None:
    """When a Find ideas run asked for this name's bars. 0 (before any close) when the run fell back to old cached bars, or
    when a run saved before 22 Dec 2026 has no time but projected its volume: the session was open. None = nothing says
    when, so a bar with a known time is preferred."""
    b = scan or {}
    if (getattr(b.get("res"), "source_by_ticker", None) or {}).get(ticker, "").endswith("cache"):
        return 0.0
    marks = b.get("bar_marks")
    at = marks.get(ticker) if marks is not None else b.get("fetched_at")        # a run that kept no time for this name: nobody knows
    return at if at is not None else 0.0 if b.get("projected") else None


def bar_times(settings: dict, res) -> dict[str, float]:
    """{name: when its newest bar was asked for} for what `load_universe` returned: 0 for a name served from old saved bars,
    and nothing for one whose source keeps no time."""
    marks = {src: fetch_marks(settings, src) for src in SOURCES}
    out = {}
    for t, label in res.source_by_ticker.items():
        got = marks.get({"TWS": "tws", "Yahoo": "yfinance", "Stooq": "stooq"}.get(label.split()[0]), {})
        if label.endswith("cache"):
            out[t] = 0.0
        elif t in got:
            out[t] = got[t]
    return out


def _since(day, now=None) -> float:
    """Seconds since that day's session closed; negative while it still trades."""
    end = nyse.session_close(day)
    return (clock.now_et(now) - end).total_seconds() if end is not None else -1.0


def _since_close(df: pd.DataFrame, now=None) -> float:
    return _since(df.index[-1].date(), now)


def bar_kind(day, fetched: float | None, now=None) -> str:
    """`close_kind` for a price kept without its bars (an idea's close and date): what it is now, not when it was saved. A
    price saved at 15:50 was "forming" then and is "early" after the bell. No time, or bars from an old file: "undated"."""
    past = _since(date.fromisoformat(str(day)[:10]), now)
    if past < 0:
        return "forming"
    return "undated" if not fetched else "early" if fetched < clock.now_et(now).timestamp() - past + BAR_SETTLE else "close"


def saved_before_close(df: pd.DataFrame, fetched: float | None, now=None) -> bool:
    """The newest bar's session is over, but the bar was saved while it was still trading, or before a free source had the
    close. True from the close on, also in the minutes when nothing better exists yet (`is_current` knows about those)."""
    past = _since_close(df, now)
    return fetched is not None and past >= 0 and fetched < clock.now_et(now).timestamp() - past + BAR_SETTLE


def is_current(df: pd.DataFrame, now=None) -> bool:
    """These bars (from newest_bars) can't be bettered now: today's bar in the session, else the last finished day's close.
    An early bar can't be bettered until the free sources have the close. One nobody can date is worth asking for again."""
    if df.index[-1].date() < clock.latest_bar_date(now)[0] or not df.attrs["dated"]:
        return False
    return not df.attrs["before_close"] or _since_close(df, now) < BAR_SETTLE


def trust(before_close: bool, dated: bool) -> int:
    return 0 if not dated else 1 if before_close else 2


def close_kind(df: pd.DataFrame, now=None) -> str:
    """What the last bar (from newest_bars) is: the day's "close", today's bar still "forming", one saved "early" (before the
    close), or "undated" (nobody knows when it was saved, so it may be either)."""
    if _since_close(df, now) < 0:
        return "forming"
    return "early" if df.attrs.get("before_close") else "close" if df.attrs.get("dated") else "undated"


def newest_bars(options: Iterable, now=None) -> pd.DataFrame | None:
    """The best of (bars, when they were fetched) pairs, read one by one: enough of them to use, then the newest last day,
    then a finished bar before one saved mid-session before one nobody can date (it could be either, and must not take the
    "before the close" label off the day; third review, 23 Dec 2026), then the order given. The callers give the
    scan, TWS, Yahoo, the market store: a tie between TWS (split-adjusted) and Yahoo (dividends too) always falls the same
    way, so averages don't jump. Stops at the first that can't be beaten. On the result `attrs["before_close"]` says its
    last bar is not the day's close, `attrs["dated"]` whether anyone knows when it was fetched."""
    best, rank = None, None
    for df, fetched in options:
        if df is None or not len(df):
            continue
        early = saved_before_close(df, fetched, now)
        dated = fetched is not None or _since_close(df, now) < 0
        r = (len(df) >= MIN_BARS, df.index[-1], trust(early, dated))
        if rank is None or r > rank:
            best, rank = df.iloc[:], r
            best.attrs.update(before_close=early, dated=dated)
        if len(best) >= MIN_BARS and is_current(best, now) and not best.attrs["before_close"]:
            break
    return best


# from: pv scanner/data.py:92
def normalise(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=COLS)
    df = df.copy()
    df.columns = [str(c).title() for c in df.columns]
    if "Adj Close" in df.columns and "Close" not in df.columns:
        df["Close"] = df["Adj Close"]
    for c in COLS:
        if c not in df.columns:
            df[c] = np.nan if c == "Volume" else pd.NA   # a missing Volume column stays missing (never 0)
    df = df[COLS]
    idx = pd.to_datetime(df.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    df.index = idx.normalize()
    df.index.name = "Date"
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.dropna(subset=["Close"])
    return df          # NaN volume stays NaN: volume ratios become NaN and every volume predicate is False (suppressed)


# from: pv scanner/data.py:115
def merge_tail(old: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    """New bars overwrite overlapping dates (yesterday's partial bar gets fixed)."""
    if old is None or old.empty:
        return normalise(new)
    if new is None or new.empty:
        return old
    both = pd.concat([old[old.index < new.index.min()], normalise(new)])
    return both[~both.index.duplicated(keep="last")].sort_index()


def rescaled(old: pd.DataFrame | None, new: pd.DataFrame | None) -> bool:
    """The vendor restated the past (a split): the same finished days now have other prices, so a short tail can't be glued
    onto the saved history. Judged on the days both have, without the newest saved bar (it can be a partial one)."""
    if old is None or new is None or old.empty or new.empty:
        return False
    a, b = old["Close"].iloc[:-1].align(new["Close"], join="inner")
    return len(a) >= 3 and abs(float((b / a).median()) - 1) > 0.05


# ---------------------------------------------------------------- TWS (read-only)

@dataclass
class TwsReader:
    """A borrowed handle to the app's ONE read-only TWS connection (core/tws.py: client 50, readonly=True).

    PV opened its own `IB().connect(..., clientId=78)` here; the hub never does. Scans run on a worker
    thread, so requests are scheduled on the event loop that owns the connection.
    """
    ib: Any
    loop: asyncio.AbstractEventLoop
    client_id: int | None = None

    def run(self, coro, timeout: float):
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            coro.close()
            raise RuntimeError("TwsReader.run must be called from a worker thread, not the event loop")
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)


def reader_from_state(st, loop: asyncio.AbstractEventLoop) -> TwsReader | None:
    """The shared read-only connection when it is up, else None (callers fall back to free data).
    `loop` is the app's event loop (the one the TwsService runs on)."""
    tws = getattr(st, "tws", None)
    if not tws or not getattr(tws.status, "connected", False) or getattr(tws, "ib", None) is None:
        return None
    return TwsReader(tws.ib, loop, getattr(tws.status, "client_id", None))


# from: pv scanner/data.py:140
def _tws_symbol(t: str) -> str:
    return t.replace("-", " ")  # BRK-B -> 'BRK B'


# from: pv scanner/data.py:144
def _tws_contract(t: str, Stock, Index):
    if t in ("^VIX", "VIX"):
        return Index("VIX", "CBOE", "USD")
    if t.startswith("^"):
        return Index(t[1:], "CBOE", "USD")
    return Stock(_tws_symbol(t), "SMART", "USD")


# from: pv scanner/data.py:163
def _tws_duration(old: pd.DataFrame | None, initial: str, force: bool = False) -> str:
    """History window to request. `force` ("Re-download all") always asks for the full initial window."""
    if force or old is None or old.empty:
        return initial
    gap = (pd.Timestamp(now_et().date()) - old.index.max()).days
    if gap <= 25:
        return "1 M"
    if gap <= 330:
        return f"{min(365, gap + 10)} D"
    return initial


# from: pv scanner/data.py:174
def _float(x) -> float:
    """ib_async 3.1 gives a bar's prices as Decimal, or None for one that wasn't sent (BUG-217)."""
    return np.nan if x is None else float(x)


async def _tws_fetch_async(settings, ib, tickers, olds, progress, classes=None, force=False):
    """Daily bars over the shared, already-connected read-only `ib` (never connects or disconnects it)."""
    if classes is None:
        from ib_async import Index, Stock  # noqa: WPS433 (lazy import)
    else:
        Index, Stock = classes
    tws = settings.get("tws", {})
    out: dict[str, pd.DataFrame] = {}
    errs: dict[str, str] = {}
    sem = asyncio.Semaphore(int(tws.get("concurrency", 6)))
    gap = float(tws.get("request_gap_s", 0.25))     # pacing: spread request starts out
    gate = asyncio.Lock()
    last = [0.0]
    done = 0

    async def paced():
        async with gate:
            loop = asyncio.get_running_loop()
            wait = last[0] + gap - loop.time()
            if wait > 0:
                await asyncio.sleep(wait)
            last[0] = loop.time()

    async def one(t):
        nonlocal done
        async with sem:
            await paced()
            try:
                c = _tws_contract(t, Stock, Index)
                q = await asyncio.wait_for(ib.qualifyContractsAsync(c), 10)
                if not q:
                    raise RuntimeError("could not qualify contract")
                c = q[0]
                what = "TRADES"
                bars = await asyncio.wait_for(
                    ib.reqHistoricalDataAsync(
                        c, endDateTime="",
                        durationStr=_tws_duration(olds.get(t), tws.get("initial_duration", "10 Y"), force),
                        barSizeSetting="1 day", whatToShow=what,
                        useRTH=bool(tws.get("use_rth", True)), formatDate=1,
                    ),
                    float(tws.get("history_timeout", 30)),
                )
                if not bars:
                    raise RuntimeError("no bars returned")
                df = pd.DataFrame([{
                    "Date": pd.Timestamp(b.date), "Open": _float(b.open), "High": _float(b.high),
                    "Low": _float(b.low), "Close": _float(b.close),
                    "Volume": (float(b.volume) if b.volume is not None and float(b.volume) >= 0 else np.nan),   # IB sends -1 for "no volume"
                } for b in bars]).set_index("Date")
                out[t] = df
            except Exception as exc:  # per-ticker failure -> free-data fallback
                errs[t] = str(exc) or type(exc).__name__
            finally:
                done += 1
                if progress:
                    progress(done / max(1, len(tickers)), f"TWS {t}")

    await asyncio.gather(*(one(t) for t in tickers))
    return out, errs


async def tws_recent_daily(ib, ticker: str, classes=None, timeout: float = 15.0, days: int = 5, what: str = "TRADES") -> list[dict]:
    """The newest daily bars for one ticker over the shared read-only connection, oldest first. Today's bar is still
    forming in the session. Empty when TWS sends nothing. `what`: TRADES is the raw price, ADJUSTED_LAST takes out dividends
    as Yahoo's saved bars do."""
    if classes is None:
        from ib_async import Index, Stock  # noqa: WPS433 (lazy import)
    else:
        Index, Stock = classes
    c = _tws_contract(ticker, Stock, Index)
    q = await asyncio.wait_for(ib.qualifyContractsAsync(c), 10)
    if not q:
        raise RuntimeError("could not qualify contract")
    bars = await asyncio.wait_for(ib.reqHistoricalDataAsync(q[0], endDateTime="", durationStr=f"{days} D", barSizeSetting="1 day",
                                                             whatToShow=what, useRTH=True, formatDate=1), timeout)
    return [{"date": str(pd.Timestamp(b.date).date()), "open": float(b.open), "high": float(b.high), "low": float(b.low), "close": float(b.close),
             "volume": float(b.volume) if b.volume is not None and float(b.volume) >= 0 else None} for b in bars or [] if None not in (b.open, b.high, b.low, b.close)]


async def tws_latest_daily(ib, ticker: str, classes=None, timeout: float = 15.0) -> dict | None:
    """11 Dec 2026 (ASO drawer): the newest daily bar for one ticker. None when TWS sends nothing."""
    bars = await tws_recent_daily(ib, ticker, classes, timeout)
    return bars[-1] if bars else None


# from: pv scanner/data.py:245
def fetch_tws(settings: dict, tws: TwsReader, tickers: list[str], progress=None, classes=None, force: bool = False):
    """Daily bars from the shared read-only TWS connection (scheduled on its event loop)."""
    t0 = time.time()
    olds = {t: read_cache(settings, "tws", t) for t in tickers}
    budget = 30 + len(tickers) * float(settings.get("tws", {}).get("history_timeout", 30)) / max(
        1, int(settings.get("tws", {}).get("concurrency", 6)))
    new, errs = tws.run(_tws_fetch_async(settings, tws.ib, tickers, olds, progress, classes, force), budget)
    split = []
    for t, df in ({} if force else dict(new)).items():
        try:
            if rescaled(olds.get(t), df):
                split.append(t)
        except Exception as exc:  # noqa: BLE001  one name's odd bars go to the free source; they never stop the other 500 (BUG-217)
            new.pop(t)
            errs[t] = str(exc) or type(exc).__name__
    if split:      # whole history again for these; one that fails is left to the free source
        for t in split:
            new.pop(t)
            olds.pop(t)
        again, errs2 = tws.run(_tws_fetch_async(settings, tws.ib, split, {}, None, classes, True), budget)
        new.update(again)
        errs.update(errs2)
    frames = {}
    for t, df in new.items():
        merged = normalise(df) if force else merge_tail(olds.get(t), df)    # a forced full download replaces the cache
        write_cache(settings, "tws", t, merged)
        frames[t] = merged
    mark_fetched(settings, "tws", frames, t0)
    return frames, errs


# ---------------------------------------------------------------- yfinance

# from: pv scanner/data.py:277
def _yf_download(tickers: list[str], period: str) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    out: dict[str, pd.DataFrame] = {}
    if not tickers:
        return out
    raw = yf.download(
        tickers, period=period, interval="1d", auto_adjust=True, progress=False,
        group_by="ticker", threads=True,
    )
    if raw is None or raw.empty:
        return out
    if isinstance(raw.columns, pd.MultiIndex):
        for t in tickers:
            if t in raw.columns.get_level_values(0):
                df = normalise(raw[t])
                if not df.empty:
                    out[t] = df
    else:
        df = normalise(raw)
        if not df.empty:
            out[tickers[0]] = df
    return out


# from: pv scanner/data.py:302
def fetch_yfinance(settings: dict, tickers: list[str], force: bool = False, progress=None, downloader=None):
    dl = downloader or _yf_download
    yrs = int(settings.get("data", {}).get("history_years", 10))
    full_days = float(settings.get("data", {}).get("full_refresh_days", 7))
    full, tail = [], []
    olds, before = {}, {}
    t0 = time.time()
    for t in tickers:
        old = before[t] = read_cache(settings, "yfinance", t)
        age = cache_age_days(settings, "yfinance", t)
        if force or old is None or old.empty or age is None or age > full_days:
            full.append(t)
        else:
            olds[t] = old
            tail.append(t)
    frames: dict[str, pd.DataFrame] = {}
    errs: dict[str, str] = {}
    marks, kept = fetch_marks(settings, "yfinance"), {}
    chunks = [(full[i:i + 40], f"{yrs}y") for i in range(0, len(full), 40)]
    chunks += [(tail[i:i + 80], "1mo") for i in range(0, len(tail), 80)]
    n, again = 0, []
    while n < len(chunks):
        chunk, period = chunks[n]
        n += 1
        try:
            got = dl(chunk, period)
        except Exception as exc:
            got = {}
            for t in chunk:
                errs[t] = str(exc) or type(exc).__name__
        split = [t for t in chunk if period == "1mo" and rescaled(olds.get(t), got.get(t))]
        if split:
            chunks.append((split, f"{yrs}y"))
        for t in chunk:
            if t in split:
                continue
            if t in got:
                df = got[t] if period != "1mo" else merge_tail(olds.get(t), got[t])
                at = bar_time(before[t], df, fetched_at(settings, "yfinance", t, marks), t0)
                if at != t0:
                    kept[t] = at       # its old time stays, so it still reads as early and is asked for again
                # keep the full refresh clock: only full downloads touch the mtime-based age
                if period != "1mo":
                    write_cache(settings, "yfinance", t, df)
                else:
                    was = _cache_files(settings, "yfinance", t)
                    mtime = was[0].stat().st_mtime if was else None
                    p = write_cache(settings, "yfinance", t, df)
                    if mtime:
                        os.utime(p, (mtime, mtime))
                frames[t] = df
                errs.pop(t, None)
            elif t not in errs:
                errs[t] = "no data returned"
        if progress:
            progress(n / max(1, len(chunks)), f"Yahoo batch {n}/{len(chunks)}")
        if n == len(chunks) and frames and not again:      # one lost batch is asked for once more, in small ones; not when Yahoo gave nothing at all
            again = [t for t in tickers if t in errs]
            chunks += [([t for t in again[i:i + 20] if (t in olds) == (p == "1mo")], p) for i in range(0, len(again), 20) for p in ("1mo", f"{yrs}y")]
            chunks = [c for c in chunks if c[0]]
    mark_fetched(settings, "yfinance", [t for t in frames if t not in kept], t0, kept)
    return frames, errs


# ---------------------------------------------------------------- Stooq

# from: pv scanner/data.py:356
def fetch_stooq(settings: dict, tickers: list[str], progress=None, getter=None):
    """K10 via `sources/stooq.py` (skipped unless data.stooq_apikey is set)."""
    from trading_hub.sources import stooq

    key = (settings.get("data", {}) or {}).get("stooq_apikey") or ""
    frames, errs, kept = {}, {}, {}
    t0, marks = time.time(), fetch_marks(settings, "stooq")
    for i, t in enumerate(tickers, 1):
        try:
            df = normalise(stooq.daily_csv(t, key, get=getter))
            if df.empty:
                raise RuntimeError("empty CSV")
            at = bar_time(read_cache(settings, "stooq", t), df, fetched_at(settings, "stooq", t, marks), t0)
            if at != t0:
                kept[t] = at
            write_cache(settings, "stooq", t, df)
            frames[t] = df
        except Exception as exc:
            errs[t] = str(exc) or type(exc).__name__
        if progress:
            progress(i / max(1, len(tickers)), f"Stooq {t}")
        if errs and len(errs) >= 3 and not frames:
            for rest in tickers[i:]:
                errs[rest] = "skipped: Stooq unavailable"
            break
    mark_fetched(settings, "stooq", [t for t in frames if t not in kept], t0, kept)
    return frames, errs


# ---------------------------------------------------------------- orchestration

# from: pv scanner/data.py:387
def load_universe(
    settings: dict,
    tickers: list[str],
    mode: str | None = None,
    force: bool = False,
    progress: Callable[[float, str], None] | None = None,
    tws: TwsReader | None = None,
    fetchers: dict | None = None,
) -> FetchResult:
    """TWS when the shared read-only connection is up (mode auto/tws), then free sources, then stale cache."""
    fetchers = fetchers or {}
    mode = (mode or settings.get("data", {}).get("mode", "auto")).lower()
    res = FetchResult()
    todo = list(dict.fromkeys(tickers))

    # 1) TWS
    if mode in ("auto", "tws"):
        port = tws if tws is not None else (fetchers.get("probe") or (lambda _s: None))(settings)
        if port:
            res.tws_port = port
            try:
                frames, errs = (fetchers.get("tws") or fetch_tws)(settings, port, todo, progress, force=force)
                for t, df in frames.items():
                    res.frames[t] = df
                    res.source_by_ticker[t] = "TWS"
                if frames:
                    res.primary = "TWS"
                    res.notes.append("TWS connected (the app's shared read-only client).")
                if errs:
                    res.notes.append(f"TWS had no data for {len(errs)} ticker(s); trying free data for those.")
            except Exception as exc:
                res.notes.append(f"TWS bars failed ({str(exc) or type(exc).__name__}); using free data.")
        else:
            res.notes.append("TWS not connected" + ("; using free daily data." if mode == "auto" else "."))
        todo = [t for t in todo if t not in res.frames]
        if mode == "tws":
            res.missing = todo
            return res

    # 2) free sources in order (Stooq only when data.stooq_apikey is set: it
    #    now answers scripts with a browser check)
    has_stooq_key = bool((settings.get("data", {}) or {}).get("stooq_apikey"))
    free = [s for s in settings.get("data", {}).get("free_sources", ["yfinance"])
            if s != "stooq" or has_stooq_key]
    for src in free:
        if not todo:
            break
        try:
            if src == "yfinance":
                frames, errs = (fetchers.get("yfinance") or fetch_yfinance)(settings, todo, force, progress)
                label = "Yahoo"
            elif src == "stooq":
                frames, errs = (fetchers.get("stooq") or fetch_stooq)(settings, todo, progress)
                label = "Stooq"
            else:
                continue
        except Exception as exc:
            res.notes.append(f"{src} failed: {str(exc) or type(exc).__name__}")
            continue
        for t, df in frames.items():
            res.frames[t] = df
            res.source_by_ticker[t] = label
        if frames and res.primary == "none":
            res.primary = label
        if errs and src != free[-1]:
            res.notes.append(f"{label}: no data for {len(errs)} ticker(s); trying the next source.")
        todo = [t for t in todo if t not in res.frames]

    # 3) saved bars, whichever source has the newest (BUG-217: it was the first source that had any, so a week-old TWS file beat today's Yahoo one)
    marks = {src: fetch_marks(settings, src) for src in SOURCES} if todo else {}
    for t in list(todo):
        kept = {src: df for src in SOURCES if (df := read_cache(settings, src, t)) is not None and not df.empty}
        if kept:
            src = max(kept, key=lambda x: (len(kept[x]) >= MIN_BARS, kept[x].index[-1], fetched_at(settings, x, t, marks[x]) or 0))
            res.frames[t] = kept[src]
            res.source_by_ticker[t] = f"{SAVED[src]} cache"
            if res.primary == "none":
                res.primary = res.source_by_ticker[t]
    todo = [t for t in todo if t not in res.frames]
    if any(s.endswith("cache") for s in res.source_by_ticker.values()):
        res.notes.append("Some tickers use cached bars because every live source failed; they may be stale.")
    res.missing = todo
    return res
