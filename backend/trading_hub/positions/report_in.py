"""ONE's report, handed to the hub over the web (24 Dec 2026). ONE runs on the trading PC and the hub on the Mac, so the PC's
launcher (or the button on Book → ONE check) sends each new export here. Kept in data/one-reports beside the usual folders."""
from __future__ import annotations

import fnmatch
import os
import re
import time
from pathlib import Path

from trading_hub import config

from . import one_reader

MAX_BYTES = 20_000_000
KEEP = 20           # exports kept; the newest is the one read


def folder() -> Path:
    return config.root() / "data" / "one-reports"


def with_folder(dirs: list[str] | None) -> list[str]:
    """The folders ONE's reports are looked for in, this one included."""
    return [*(dirs or one_reader.DEFAULT_EXPORT_DIRS), str(folder())]


def save(name: str, body: bytes, modified: float | None = None, now: float | None = None) -> Path:
    """Keep one export under its own name and time. ValueError says in plain words why it was refused."""
    name = re.split(r"[/\\]", name or "")[-1].strip()
    if not any(fnmatch.fnmatchcase(name, g) for g in one_reader.EXPORT_GLOBS) or not re.fullmatch(r"[\w .()+,&-]{1,150}", name):
        raise ValueError("That is not a ONE export: its name holds ONESummaryReport or ONEDetailReport and ends in .csv")
    if not body or len(body) > MAX_BYTES:
        raise ValueError("The file is empty" if not body else "The file is larger than 20 MB")
    # one UTF-16 found a byte out of step is the other one: b"T\0r\0" sits in both
    enc = "utf-8" if b"TradeId" in body else next((e for e in ("utf-16-le", "utf-16-be") if (i := body.find("TradeId".encode(e))) >= 0 and i % 2 == 0), None)
    if not enc:
        raise ValueError("The file has no trades table: export it from ONE again")
    if enc != "utf-8":       # the reader takes UTF-8 only
        try:
            body = body.decode(enc).lstrip("\ufeff").encode("utf-8")
        except UnicodeError:
            raise ValueError("The file is damaged: export it from ONE again") from None
    now = now or time.time()
    d = folder()
    d.mkdir(parents=True, exist_ok=True)
    out, tmp = d / name, d / (name + ".part")
    tmp.write_bytes(body)
    at = min(modified, now) if modified and modified > 0 else now    # a clock that runs ahead must not outrank later exports
    os.utime(tmp, (at, at))
    os.replace(tmp, out)
    for old in sorted(d.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]:
        old.unlink(missing_ok=True)
    return out
