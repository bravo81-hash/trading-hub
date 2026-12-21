"""`python -m trading_hub.staging`: the staging process (client 77). Keep it running while orders are staged:
TWS deletes untransmitted orders when this connection closes."""
from __future__ import annotations

import asyncio
import logging
import sys

from trading_hub import config
from trading_hub.core.single_instance import AlreadyRunning, InstanceLock

from .runner import run


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        lock = InstanceLock(config.root() / "data" / "staging.lock").acquire()  # noqa: F841  held until exit
    except AlreadyRunning:
        print("The staging process is already running.", file=sys.stderr)
        return 1
    why = asyncio.run(run())  # no settings passed: they are re-read every pass, so the off switch works
    print(why, file=sys.stderr)
    return 0 if why == "stopped" else 2


if __name__ == "__main__":
    sys.exit(main())
