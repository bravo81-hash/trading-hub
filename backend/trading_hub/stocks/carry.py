"""The last stock scan, small enough to go along to the other computer (N22, 31 Dec 2026).

On disk the scan is about 500 MB, nearly all of it worked out from the daily bars. This keeps the bars, the picks and the option structures (about
53 MB for 500 names, seen 1 Jan 2027) and works the rest out again there, with the same code, settings and volume scale, so the numbers are the same. The bars also go
into the other computer's price files, and with them the ones downloaded for the fund pages, so nothing there has to be fetched again.

The file is a pickle: it is only ever read after it came encrypted with the key that his two computers hold (twin/store.py)."""
from __future__ import annotations

import copy
import logging
import os
import pickle
import time
import zlib
from pathlib import Path

from . import data as D

log = logging.getLogger(__name__)
SHAPE = 1
FRESH_S = 36 * 3600.0           # price files read longer ago than this stay behind
LABEL = {"TWS": "tws", "Yahoo": "yfinance", "Stooq": "stooq"}


def out_path() -> Path:
    from .paths import data_dir
    return data_dir() / "last_ideas.z"


def in_path() -> Path:
    from .paths import data_dir
    return data_dir() / "last_ideas.in"


def _bars(b: dict, S: dict) -> list[tuple]:
    """(source, name, when asked for, the file's own time, its bars or None when the scan has them)."""
    res, out, seen = b["res"], [], set()

    def add(src: str, t: str, at: float, df) -> None:
        files = D._cache_files(S, src, t)
        out.append((src, t, at, files[0].stat().st_mtime if files else at, df))
        seen.add((src, t))
    for t, label in (getattr(res, "source_by_ticker", None) or {}).items():
        at = (b.get("bar_marks") or {}).get(t)
        if label in LABEL and at and t in res.frames:
            add(LABEL[label], t, at, None)
    for t, at in D.fetch_marks(S, "yfinance").items():
        if time.time() - at < FRESH_S and ("yfinance", t) not in seen and (df := D.read_cache(S, "yfinance", t)) is not None and len(df):
            add("yfinance", t, at, df)
    return out


def pack(box: dict, S: dict) -> bytes:
    b = {k: v for k, v in box["scan"].items() if k != "analysed"}
    b["res"] = copy.copy(b["res"])
    b["res"].tws_port = None
    out = {k: v for k, v in box["structurer"].items() if k != "tws"}
    d = {"shape": SHAPE, "scan": b, "structurer": out, "names": list(box["scan"].get("analysed") or {}), "settings": S, "bars": _bars(b, S)}
    return zlib.compress(pickle.dumps(d, protocol=pickle.HIGHEST_PROTOCOL), 6)


def unpack(raw: bytes) -> dict:
    """{"scan", "structurer", "bars"}, the scan whole again."""
    from .engine import analyse
    d = pickle.loads(zlib.decompress(raw))  # noqa: S301 - see above
    if d.get("shape") != SHAPE:
        raise ValueError("made by another version")
    b, S = d["scan"], d["settings"]
    frames, scale = b["res"].frames, b.get("volume_scale") or {}
    spy = frames.get("SPY")
    close = spy["Close"] if spy is not None and not spy.empty else None
    b["analysed"] = {t: analyse(frames[t], close, S, scale.get(t, 1.0)) for t in d["names"]}
    return {"scan": b, "structurer": d["structurer"], "bars": d["bars"]}


def put_bars(S: dict, d: dict) -> int:
    """The bars into this computer's price files, where they are newer than its own."""
    marks, new = {src: D.fetch_marks(S, src) for src in D.SOURCES}, {}
    for src, t, at, mtime, df in d["bars"]:
        have = D.fetched_at(S, src, t, marks[src])
        if have is not None and have >= at:
            continue
        p = D.write_cache(S, src, t, df if df is not None else d["scan"]["res"].frames[t])
        os.utime(p, (mtime, mtime))             # when the whole history was last read: a week later it is read again
        for f in D._cache_files(S, src, t):     # an older file of the other kind must not win over it
            if f != p and f.stat().st_mtime >= mtime:
                os.utime(f, (mtime - 1, mtime - 1))
        new.setdefault(src, {})[t] = at
    for src, xs in new.items():
        D.mark_fetched(S, src, [], 0, xs)
    return sum(map(len, new.values()))


def save(box: dict, S: dict) -> bool:
    """The file the other computer gets. Only with two computers, and never from a demo run. Never raises: the scan here is in use already."""
    from trading_hub.twin import role
    b, out = box.get("scan"), box.get("structurer")
    if not role.on() or not b or not out or b.get("demo") or out.get("demo") or not out.get("at_iso"):
        return False
    try:
        p = out_path()
        part = p.with_name(p.name + ".part")
        part.write_bytes(pack(box, S))
        os.replace(part, p)
        return True
    except Exception:  # noqa: BLE001
        log.exception("the scan for the other computer was not saved")
        return False


def load(box: dict, S: dict, kept: Path) -> bool:
    """The scan that came with the hub from the other computer, if it is newer than the one `kept` here."""
    p = in_path()
    if not p.exists():
        return False
    try:
        if kept.exists() and kept.stat().st_mtime >= p.stat().st_mtime:
            p.unlink()
            return False
        d = unpack(p.read_bytes())
    except Exception:  # noqa: BLE001 - the one kept here is still there
        log.exception("the scan from the other computer can't be used")
        p.unlink(missing_ok=True)
        return False
    box["scan"], box["structurer"] = d["scan"], d["structurer"]
    try:
        log.info("the scan came along from the other computer, with the bars of %s names", put_bars(S, d))
    except Exception:  # noqa: BLE001 - they are fetched again when a page needs them
        log.exception("the bars from the other computer were not saved")
    os.replace(p, out_path())
    return True
