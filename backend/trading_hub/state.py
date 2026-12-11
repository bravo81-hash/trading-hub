"""Process-wide services (database, freshness, TWS), created lazily or by the app's lifespan."""
from __future__ import annotations

import logging
import sqlite3
import threading
from dataclasses import dataclass, field

from trading_hub import config
from trading_hub.core import db, freshness
from trading_hub.core.tws import TwsService


@dataclass
class State:
    settings: dict
    con: sqlite3.Connection
    fresh: freshness.Registry
    lock: threading.RLock = field(default_factory=threading.RLock)  # hold it for any use of `con`
    tws: TwsService | None = None
    extras: dict = field(default_factory=dict)


_state: State | None = None


def get() -> State:
    global _state
    if _state is None:
        s = config.load_settings()
        imported = None
        try:  # first start: pick up the old apps' account setup (legacy.py) so nothing has to be typed in
            from trading_hub import legacy
            imported = legacy.import_if_needed(config.root(), s)
            if imported:
                s = config.load_settings()
        except Exception:
            logging.getLogger(__name__).exception("legacy settings import failed")
        con = db.open_db(db.db_path(s))
        lock = threading.RLock()
        _state = State(settings=s, con=con, fresh=freshness.Registry(con, lock), lock=lock)
        if imported:
            _state.extras["legacy_import"] = imported
    return _state


def reset() -> None:
    """For tests: drop the cached state so the next get() re-reads settings."""
    global _state
    from trading_hub import snapshot
    snapshot.reset()   # waits for a background build: it must not read a closed connection
    if _state is not None:
        _state.con.close()
    _state = None
    from trading_hub.core import respcache
    respcache.clear()  # kept GET answers belonged to the old state
