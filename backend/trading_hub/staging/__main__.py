"""`python -m trading_hub.staging`: the staging process (client 77). Keep it running while orders are staged:
TWS deletes untransmitted orders when this connection closes."""
from __future__ import annotations

import asyncio
import logging
import logging.handlers
import os
import sys

from trading_hub import config
from trading_hub.core import logsetup
from trading_hub.core.single_instance import AlreadyRunning, InstanceLock

from trading_hub.twin import role

from .runner import run


log = logging.getLogger("trading_hub.staging")


def _log_setup() -> None:
    """Started without a console (pythonw), what it says goes to data/staging.log: on 24 Dec 2026 it was closed overnight
    and had left no trace of when or why."""
    if sys.stderr is not None and os.environ.get("TRADING_HUB_LOG") != "file":   # "file": started by macOS (launcher/mac)
        logging.basicConfig(level=logging.INFO, format=logsetup.FMT)
        return
    h = logging.handlers.RotatingFileHandler(config.root() / "data" / "staging.log", maxBytes=1024 * 1024, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter(logsetup.FMT, logsetup.DATEFMT))
    h.addFilter(logsetup.RepeatFilter())
    logging.basicConfig(level=logging.INFO, handlers=[h])
    logging.getLogger("ib_async").setLevel(logging.WARNING)


def main() -> int:
    if not role.may_start_staging():      # N21: before the log and the lock, because macOS asks again every minute
        print("The hub isn't running on this computer, so staging doesn't either.", file=sys.stderr)
        return 2
    try:
        lock = InstanceLock(config.root() / "data" / "staging.lock").acquire()  # noqa: F841  held until exit
    except AlreadyRunning:
        print("The staging process is already running.", file=sys.stderr)
        return 1
    _log_setup()   # after the lock: a second start must not open the running one's log file
    log.info("staging started, pid %s", os.getpid())
    try:
        why = asyncio.run(run())  # no settings passed: they are re-read every pass, so the off switch works
    except BaseException:
        log.exception("staging ended")
        raise
    log.info("staging ended: %s", why)
    print(why, file=sys.stderr)
    return 0 if why == "stopped" else 2


if __name__ == "__main__":
    sys.exit(main())
