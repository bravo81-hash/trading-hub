"""Strategy labels, and the unified trade list for Evidence (I2): OptionStrat history before ONE took
over, ONE from then on. OptionStrat is no longer used (decision 2 Dec 2026): its expired-trades export
is imported ONCE into `optionstrat_trades` and read from there; there is no live OptionStrat link.
"""
from __future__ import annotations

import datetime as dt
import re

from trading_hub.core import clock

from . import one_report as one

ONE_START = "2026-06-01"  # OD config.json trade_files.one_start: ONE took over from here
STRATS = [  # (label, patterns matched against group + name, upper-case)
    ("TimeEdge", [r"\bTE\b", r"TIMEEDGE", r"TIME EDGE", r"DUALCAL", r"DUALDIAG", r"DUALDIAL"]),
    ("TimeZone", [r"\bTZ\b", r"TIMEZONE", r"TIME ZONE"]),
    ("Triple Cal", [r"TRIPLE", r"TRIPPLE"]),
    ("Flyagonal", [r"FLYAGONAL", r"FLYDIAG"]),
    ("F49", [r"\bF49\b"]),
    ("A14", [r"\bA14\b"]),
    ("HV7", [r"\bHV7\b"]),
    ("Allantis", [r"ALLANTIS"]),
    ("IF", [r"\bIF\b", r"SPX - IF"]),
    ("Batman", [r"BATMAN"]),
    ("M200", [r"M200"]),
    ("Earnings", [r"EARNINGS", r"^ER\."]),
]
CALENDAR_FAMILY = {"TimeEdge", "TimeZone", "Triple Cal", "Flyagonal"}


def one_start(settings: dict | None) -> str:
    return str(((settings or {}).get("review") or {}).get("one_start") or ONE_START)


# from: OD desk/trades.py:30 (fix_name; name_fixes come from settings review.name_fixes, not config.local.json)
def fix_name(name, name_fixes: dict | None = None):
    """A trade's name tidied for display. Trade ids don't use the name. Corrections (review.name_fixes: {"MNG": "MGN"}) as whole
    words, then months in capitals and "2LOTS", "1 LOTS" as "2 LOTS", "1 LOT"."""
    if not name:
        return name
    for wrong, right in (name_fixes or {}).items():
        name = re.sub(rf"\b{re.escape(wrong)}\b", right, name)
    name = re.sub(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)(?=\s*'\d\d|\.)", lambda m: m[1].upper(), name)
    return re.sub(r"(?i)\b(\d+)\s*LOTS?\b", lambda m: f"{m[1]} LOT{'' if int(m[1]) == 1 else 'S'}", name)


# from: OD desk/trades.py:41 (labels)
def labels(group, name):
    """Every strategy a trade's group and name mention, in STRATS order."""
    text = f"{group or ''} | {name or ''}".upper().replace(".", " ")
    return [label for label, pats in STRATS if any(re.search(p, text) for p in pats)]


# from: OD desk/trades.py:47 (classify)
def classify(group, name):
    return (labels(group, name) or ["Other"])[0]


# from: OD desk/trades.py:51 (_f)
def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# from: OD desk/trades.py:58 (_one_dt)
def _one_dt(s):
    """ONE times are local (AEST/AEDT); entry ~6am local = previous US session close."""
    if not s:
        return None
    for fmt in ("%d/%m/%Y %I:%M %p", "%d/%m/%Y %I:%M:%S %p", "%d/%m/%Y"):
        try:
            local = dt.datetime.strptime(s.strip(), fmt)
            return (local - dt.timedelta(hours=14)).date()  # local -> US/Eastern trading date
        except ValueError:
            continue
    return None


# from: OD desk/trades.py:71 (_os_session)
def _os_session(x):
    """OptionStrat times are local too (entries cluster 5-9am, the last US hours): same shift as ONE, a weekend time is the Friday session."""
    d = (x - dt.timedelta(hours=14)).date()
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


# from: OD desk/trades.py:79 (load_one)
def load_one(path, name_fixes=None):
    trades, path, _ = one.read(path)
    return [dict(source="ONE", group=t["account"], name=fix_name(t["name"], name_fixes), underlying=t["underlying"], status=t["status"],
                 opened=_one_dt(t["opened"]), closed=_one_dt(t["closed"]), pnl=t["pnl"], ret_pct=t["ret"],
                 margin=t["margin"], strategy=classify(t["account"], t["name"])) for t in trades], path


# from: OD desk/trades.py:86 (load_optionstrat; the sheet rows are passed in, so the parser needs no openpyxl)
def parse_optionstrat_rows(rows):
    """OptionStrat's 'all expired by symbol' sheet rows (values only, header rows included) -> trades."""
    out = []
    for r in list(rows)[2:]:
        r = list(r) + [None] * max(0, 19 - len(r))
        if r[3] is None or not isinstance(r[3], dt.datetime):
            continue
        created, closed = r[3], r[4]
        to_et = lambda x: _os_session(x) if isinstance(x, dt.datetime) else None  # noqa: E731
        name = str(r[0] or "")
        und = name.split(" ")[0].split(".")[1] if name.upper().startswith(("SMSF.", "ER.")) and "." in name else name.split(" ")[0].split(".")[0]
        out.append(dict(source="OptionStrat", group=r[18] or "", name=name, underlying=und, status="Closed",
                        opened=to_et(created), closed=to_et(closed), pnl=_f(r[2]),
                        ret_pct=(_f(r[1]) or 0) * 100, margin=None, strategy=classify(r[18], name)))
    return out


def read_optionstrat_xlsx(path):
    """The workbook's first sheet, values only. openpyxl is the optional `review` extra (one-time import)."""
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise RuntimeError("the one-time OptionStrat import needs openpyxl: pip install -e .[review]") from exc
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return list(wb.worksheets[0].iter_rows(values_only=True))
    finally:
        wb.close()


def import_optionstrat(db, trades, file_label: str, now=None) -> dict:
    """Store OptionStrat history once. Re-importing replaces the earlier import (same history, no duplicates)."""
    if not trades:
        raise ValueError("no OptionStrat trades to import; the earlier import was left as it was")
    stamp = clock.now_et(now).isoformat(timespec="seconds")
    rows = [(t["group"], t["name"], t["underlying"], t["status"], t["opened"].isoformat() if t["opened"] else None,
             t["closed"].isoformat() if t["closed"] else None, t["pnl"], t["ret_pct"], t["strategy"], file_label, stamp) for t in trades]
    db.write("DELETE FROM optionstrat_trades")
    if rows:
        db.write("INSERT INTO optionstrat_trades (grp, name, underlying, status, opened, closed, pnl, ret_pct, strategy, file, imported) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows, many=True)
    db.set_meta("optionstrat_import", {"file": file_label, "rows": len(rows), "imported": stamp})
    return {"ok": True, "rows": len(rows), "file": file_label, "imported": stamp}


def stored_optionstrat(db):
    """The imported OptionStrat trades, in load_optionstrat's shape."""
    d = lambda s: dt.date.fromisoformat(s) if s else None  # noqa: E731
    return [dict(source="OptionStrat", group=r["grp"], name=r["name"], underlying=r["underlying"], status=r["status"],
                 opened=d(r["opened"]), closed=d(r["closed"]), pnl=r["pnl"], ret_pct=r["ret_pct"], margin=None, strategy=r["strategy"])
            for r in db.query("SELECT * FROM optionstrat_trades ORDER BY id")]


# from: OD desk/trades.py:106 (journal)
def journal(db, one_path, settings=None):
    """OptionStrat for trades opened before ONE took over, ONE from then on."""
    cut = dt.date.fromisoformat(one_start(settings))
    one_t, one_path = load_one(one_path, ((settings or {}).get("review") or {}).get("name_fixes"))
    os_ = stored_optionstrat(db)
    meta = db.get_meta("optionstrat_import")
    trades = [t for t in os_ if t["opened"] and t["opened"] < cut] + [t for t in one_t if t["opened"] and t["opened"] >= cut]
    trades.sort(key=lambda t: t["opened"])
    return trades, {"one": one_path, "optionstrat": meta}
