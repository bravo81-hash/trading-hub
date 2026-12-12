"""11-12 Dec 2026: Yahoo fills the VIX family (now with VVIX and RVX) for finished sessions CBOE hasn't posted yet."""
import threading
from datetime import datetime

import pandas as pd

from trading_hub.core import clock, db
from trading_hub.market import service
from trading_hub.market.store import Store

NOW = datetime(2026, 12, 11, 20, 0, tzinfo=clock.ET)   # after Friday 11 Dec's close


def _download(symbols, period):
    idx = pd.to_datetime(["2026-12-10", "2026-12-11"])
    cols = pd.MultiIndex.from_product([symbols, ["Open", "High", "Low", "Close", "Volume"]])
    vals = [[10.0 + i, 11.0 + i, 9.0 + i, 10.5 + i, 0.0] * len(symbols) for i in range(2)]
    return pd.DataFrame(vals, index=idx, columns=cols)


def test_vvix_and_rvx_are_filled_after_cboe_like_vix():
    store = Store(db.open_db(":memory:"), threading.RLock())
    for sym in ("VIX", "VIX3M", "VIX9D", "VVIX", "RVX"):
        store.set_meta(f"cboe_through:{sym}", "2026-12-10")      # CBOE's files stop a session behind
    out = service.refresh_vix_closes(store, download=_download, now=NOW)
    assert out["rows"] == 5                                      # only 11 Dec, one per symbol
    for sym in ("VVIX", "RVX"):
        s = store.dseries(sym)
        assert s.index[-1].strftime("%Y-%m-%d") == "2026-12-11" and s.iloc[-1] == 11.5
