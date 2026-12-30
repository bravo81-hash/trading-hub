"""Saves the ONE import files to disk, so nobody has to press Download before the day rolls over (A9).

After each positions cycle every account with option fills gets one file, named by alias and trade date and
kept KEEP_DAYS days. from: TWS Matcher flex_export.py save_account_files / save_previous_sessions. Differences:
- TM overwrote one undated file per account; here each trading day has its own.
- An earlier day is rebuilt from TWS only when it holds fills newer than the hub's last look at that day (the hub
  was off). Its position check can't be run any more, so the file says NOT_CHECKED instead of passing as complete.
"""
from __future__ import annotations

import csv
import functools
import hashlib
import io
import logging
import os
import re
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import flex_export

log = logging.getLogger(__name__)

DEFAULT_DIR = "~/Downloads/ONE imports"
KEEP_DAYS = 7
NOT_CHECKED = "NOT_CHECKED"
STATUSES = (flex_export.COMPLETE, flex_export.POSSIBLY_INCOMPLETE, NOT_CHECKED)
LOOKS_KEY = "flex_last_look"   # {trade date: time of the hub's last cycle that day}
_NAME = re.compile(rf"ONE_import_(?P<acct>.+?)_(?P<day>\d{{8}})(?:_(?P<status>{flex_export.POSSIBLY_INCOMPLETE}|{NOT_CHECKED}))?\.csv")


def label(alias: str) -> str:
    """The alias as it goes into a file name: letters, digits, "-" and "_" only, so it can't point outside the folder. A
    name that lost anything but its spaces gets a short mark of the original: two accounts never share a file."""
    plain = alias.replace(" ", "_").replace("…", "")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", plain).strip("_")
    clash = safe != plain or not safe or "_" in alias      # "a b" is written a_b, so a name that really has the _ is marked
    return f"{safe or 'account'}~{hashlib.sha1(alias.encode()).hexdigest()[:4]}" if clash else safe


def _date(m: re.Match) -> str | None:
    """The file's trade date, None when the digits aren't a date (then the file isn't one of ours)."""
    try:
        return datetime.strptime(m["day"], "%Y%m%d").date().isoformat()
    except ValueError:
        return None


def _name(account: str, day: str, status: str) -> str:
    stem = f"ONE_import_{account}_{day.replace('-', '')}"
    return f"{stem}.csv" if status == flex_export.COMPLETE else f"{stem}_{status}.csv"


def _read(path: Path) -> str | None:
    """None when there is no such file, or when it is a link: the hub writes none, so it isn't ours and could lead anywhere."""
    if path.is_symlink():
        return None
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def _write(folder: Path, account: str, day: str, status: str, text: str) -> None:
    """Put one account's day on disk under exactly one name. An unchanged file is left alone."""
    path = folder / _name(account, day, status)
    if _read(path) != text:
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".ONE_import_", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    _drop(folder, account, day, keep=status)


def _drop(folder: Path, account: str, day: str, keep: str | None = None) -> None:
    for status in STATUSES:
        path = folder / _name(account, day, status)
        if status != keep and not path.is_symlink():
            path.unlink(missing_ok=True)


def _saved(folder: Path, account: str, day: str) -> tuple[str, str] | None:
    for status in STATUSES:
        text = _read(folder / _name(account, day, status))
        if text is not None:
            return status, text
    return None


def _contracts(text: str) -> dict[tuple, float]:
    """Quantity per contract and side. ONE's Symbol column is the full OSI symbol: root, expiry, right and strike."""
    out: dict[tuple, float] = defaultdict(float)
    for row in csv.DictReader(io.StringIO(text)):
        out[(row["Symbol"], row["Buy/Sell"])] += abs(float(row["Quantity"]))
    return out


def _covers(new: str, old: str) -> bool:
    have = _contracts(new)
    return all(have.get(k, 0.0) >= q - 1e-9 for k, q in _contracts(old).items())


def _save_today(folder: Path, files: list[dict], csv_for, ibkr_errors: bool) -> None:
    for f in files:
        account, day = label(f["account"]), f["trade_date"]
        if not f["rows"]:            # ONE rejects a header-only file; every fill of the day was busted
            if not ibkr_errors:      # after a failed request, no fills means nothing was heard, not that there are none
                _drop(folder, account, day)
            continue
        text, status = csv_for(f["account"]), f["status"]
        if ibkr_errors and status != flex_export.COMPLETE and _saved(folder, account, day) == (flex_export.COMPLETE, text):
            continue                 # a failed IBKR request says nothing new about a file already checked
        _write(folder, account, day, status, text)


def _save_earlier(folder: Path, fills: list[dict], today: str, looks: dict, alias, tz_name: str) -> None:
    tz = flex_export._resolve_tz(tz_name)
    first = (datetime.fromisoformat(today) - timedelta(days=KEEP_DAYS)).date().isoformat()
    by_day: dict[str, list[dict]] = defaultdict(list)
    for f in fills or []:
        t = flex_export._parse_fill_time(f.get("time")) if flex_export._option_key(f) else None
        if t:
            day = t.astimezone(flex_export.TRADING_TZ).date().isoformat()
            if first <= day < today:
                by_day[day].append(f)
    for day, rows in by_day.items():
        look = looks.get(day)
        if look and max(flex_export._parse_fill_time(f["time"]) for f in rows) <= datetime.fromisoformat(look):
            continue                 # the hub saw the whole day; that file passed (or failed) the real check
        masters = [f for f in rows if flex_export.is_advisor_master(f["account"])]
        others, left = flex_export.drop_covered_master_fills(
            [f for f in rows if not flex_export.is_advisor_master(f["account"])], masters)
        # a master order the clients' own fills don't cover: any client's file may be short
        status = flex_export.POSSIBLY_INCOMPLETE if left else NOT_CHECKED
        by_acct: dict[str, list[dict]] = defaultdict(list)
        for f in others + left:
            by_acct[label(alias(f["account"]))].append(f)
        for account, mine in by_acct.items():
            mine.sort(key=lambda f: str(f.get("time") or ""))
            text = flex_export.to_csv([flex_export.fill_to_row(f, tz) for f in mine])
            old = _saved(folder, account, day)
            if old and not _covers(text, old[1]):
                # TWS no longer reports all of what was saved: keep the saved fills, but not as complete
                _write(folder, account, day, flex_export.POSSIBLY_INCOMPLETE, old[1])
            else:
                _write(folder, account, day, status, text)


def _prune(folder: Path, today: str) -> None:
    """Delete this module's own files older than KEEP_DAYS. Anything else in the folder is left alone."""
    cutoff = (datetime.fromisoformat(today) - timedelta(days=KEEP_DAYS)).strftime("%Y%m%d")
    for p in folder.glob("ONE_import_*.csv"):
        m = _NAME.fullmatch(p.name)
        if m and _date(m) and m["day"] < cutoff and not p.is_symlink():
            p.unlink(missing_ok=True)


def save(folder: str | None, *, files: list[dict], csv_for, all_fills: list[dict], alias, kv, captured_at: str,
         tz_name: str, ibkr_errors: bool = False) -> str | None:
    """Save today's files and any earlier day the hub missed. Returns the error text, or None.

    A failure (file open in Excel, folder not writable) must never break the positions cycle: it is shown on the page.
    """
    if not folder:
        return None
    try:
        path = Path(folder)
        now = datetime.fromisoformat(captured_at)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        today = now.astimezone(flex_export.TRADING_TZ).date().isoformat()
        looks = kv.get(LOOKS_KEY) or {}
        _save_today(path, files, csv_for, ibkr_errors)
        _save_earlier(path, all_fills, today, looks, alias, tz_name)
        _prune(path, today)
        if not ibkr_errors:          # recorded last: a cycle that failed to save doesn't count as having seen the day
            first = (datetime.fromisoformat(today) - timedelta(days=KEEP_DAYS)).date().isoformat()
            kv.put(LOOKS_KEY, {**{d: t for d, t in looks.items() if d >= first}, today: now.isoformat()})
        return None
    except Exception as exc:  # noqa: BLE001  reported on the page, not hidden
        log.exception("ONE import files not saved")
        return f"{type(exc).__name__}: {exc}"


@functools.lru_cache(maxsize=256)
def _rows(path: Path, _mtime: int, _size: int) -> int:
    """Fills in a saved file, read once per version of it: the page asks for the list every few seconds."""
    return max(0, len((_read(path) or "").splitlines()) - 1)


def listing(folder: str | None) -> list[dict]:
    """Saved files, newest trading day first."""
    out = []
    for p in Path(folder).glob("ONE_import_*.csv") if folder else ():
        m = _NAME.fullmatch(p.name)
        if not m or not _date(m) or p.is_symlink():
            continue
        try:
            was = p.stat()
            rows, at = _rows(p, was.st_mtime_ns, was.st_size), was.st_mtime
        except OSError:
            continue
        out.append({"name": p.name, "account": m["acct"].split("~")[0].replace("_", " "), "trade_date": _date(m),
                    "status": m["status"] or flex_export.COMPLETE, "rows": rows,
                    "saved_at": datetime.fromtimestamp(at, timezone.utc).isoformat()})
    out.sort(key=lambda f: f["account"])
    return sorted(out, key=lambda f: f["trade_date"], reverse=True)


def read(folder: str | None, name: str) -> str | None:
    """One saved file's text. Only names this module writes are served."""
    return _read(Path(folder) / name) if folder and _NAME.fullmatch(name) and "/" not in name and "\\" not in name else None


# ------------------------------------------------------------------ on the other computer (twin/imports.py)
def _ours(name: str) -> re.Match | None:
    m = _NAME.fullmatch(name)
    return m if m and _date(m) and re.fullmatch(r"[A-Za-z0-9_~-]+", m["acct"]) else None


def same(folder: Path, name: str, at: float) -> bool:
    """Is this very version of the file here already?"""
    try:
        return bool(_ours(name)) and not (folder / name).is_symlink() and abs((folder / name).stat().st_mtime - at) < 1
    except OSError:
        return False


def put(folder: Path, name: str, text: str, at: float) -> bool:
    """A file the hub on the other computer saved, with its time. It takes the place of the same day under another status."""
    m = _ours(name)
    if not m:
        return False
    _write(folder, m["acct"], _date(m), m["status"] or flex_export.COMPLETE, text)
    os.utime(folder / name, (at, at))
    return True


def take_back(folder: Path, name: str) -> None:
    if _ours(name) and not (folder / name).is_symlink():
        (folder / name).unlink(missing_ok=True)


def prune(folder: str, today: str) -> None:
    _prune(Path(folder), today)
