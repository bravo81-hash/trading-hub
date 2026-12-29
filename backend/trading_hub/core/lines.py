"""Prices streamed from TWS, shared by whoever reads them (BUG-158, 27 Dec 2026).

`ib_async` keeps one stream per contract: a second request for it joins the first, a snapshot included, and one cancel ends it for
everybody. So the chain reader and the risk step, reading the same SPX option, cut each other off. Every read goes through here:

    with Lines(ib) as lines:
        t = lines.stream(contract)

What was opened is let go at the end, whatever happens, and TWS is told to stop only when the last reader has left.

IBKR allows about 100 of them at once for his login, TWS's own windows included. The live prices (live/feed.py, C30) hold some all the
time, so they leave `ib._hub_room` here: it is called before another reader opens a new one, and gives up one of theirs if need be.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)


class Lines:
    def __init__(self, ib: Any):
        self.ib, self._mine = ib, []
        self.asks = True          # False for the live prices: they are who is asked
        if not hasattr(ib, "_hub_readers"):
            ib._hub_readers = {}          # one count per connection: {contract: how many read its stream}
        self._readers: dict = ib._hub_readers

    def __enter__(self) -> Lines:
        return self

    def __exit__(self, *_: Any) -> None:
        last, mine, self._mine = [], self._mine, []
        for c in mine:                    # all counted down before anything is sent: a dead connection can't leave a reader behind
            k = _key(c)
            self._readers[k] -= 1
            if not self._readers[k]:
                del self._readers[k]
                last.append(c)
        for c in last:
            try:
                self.ib.cancelMktData(c)
            except Exception as exc:  # noqa: BLE001  the others must still be stopped, and what was read (or why it failed) must reach the caller
                log.warning("stopping the price of %s failed: %s", getattr(c, "symbol", None) or _key(c), exc)

    def stream(self, c: Any) -> Any:
        """The running price of a contract that TWS knows (qualified)."""
        self._room(c)
        t = self.ib.reqMktData(c, "", False, False)
        self._hold(c)
        return t

    def snapshot(self, c: Any) -> Any:
        """One look, which TWS ends itself: nothing to cancel. Where a stream runs `ib_async` hands that out instead, so it is kept open."""
        self._room(c)
        t = self.ib.reqMktData(c, "", snapshot=True, regulatorySnapshot=False)
        if _key(c) in self._readers:
            self._hold(c)
        return t

    def _room(self, c: Any) -> None:
        make = getattr(self.ib, "_hub_room", None)
        if self.asks and callable(make) and _key(c) not in self._readers:
            make()

    def _hold(self, c: Any) -> None:
        k = _key(c)
        self._readers[k] = self._readers.get(k, 0) + 1
        self._mine.append(c)


def _key(c: Any) -> int:
    return getattr(c, "conId", 0) or -id(c)
