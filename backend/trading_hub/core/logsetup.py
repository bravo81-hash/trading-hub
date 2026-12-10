"""11 Dec 2026 (freshness audit): hub.log housekeeping.

hub.log had grown to 18.7 MB and never rotated, and about 70% of its lines were untimestamped ib_async messages
("cancelMktData: No subscription", "Unknown contract") that reached Python's last-resort handler because nothing was
set up for the ib_async loggers. Now: one rotating file (about 5 MB x 3), every line timestamped, ib_async at WARNING
through the same handler, and harmless repeats folded into one line with a count.
"""
from __future__ import annotations

import logging
import re
import time

MAX_BYTES = 5 * 1024 * 1024
BACKUPS = 3
FMT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
DATEFMT = "%Y-%m-%d %H:%M:%S%z"
_NUM = re.compile(r"\d+")


class RepeatFilter(logging.Filter):
    """Lets a message through once per `window_s` (digits ignored, so reqIds and conIds don't make it new); the next
    one after the window says how many were folded. ERROR and above always pass."""

    def __init__(self, window_s: float = 600.0, clock=time.monotonic) -> None:
        super().__init__()
        self.window_s, self.clock = window_s, clock
        self.seen: dict[tuple[str, str], list] = {}   # key -> [first_time, folded]

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.ERROR and not record.name.startswith("ib_async"):
            return True
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 - a bad format string: let logging report it
            return True
        key = (record.name, _NUM.sub("#", msg)[:120])
        now = self.clock()
        s = self.seen.get(key)
        if s is not None and now - s[0] < self.window_s:
            s[1] += 1
            return False
        folded = s[1] if s else 0
        self.seen[key] = [now, 0]
        if len(self.seen) > 2000:   # bounded: drop the oldest keys
            for k in sorted(self.seen, key=lambda k: self.seen[k][0])[:1000]:
                self.seen.pop(k, None)
        if folded:
            record.msg, record.args = f"{msg} (+{folded} more like this in the last {self.window_s / 60:.0f} min)", None
        return True


def file_handler_config(path: str) -> dict:
    """The dictConfig handler for hub.log: rotating, timestamped, with the repeat filter."""
    return {"class": "logging.handlers.RotatingFileHandler", "filename": path, "maxBytes": MAX_BYTES,
            "backupCount": BACKUPS, "encoding": "utf-8", "formatter": "hubfile", "filters": ["repeats"],
            "delay": True}
