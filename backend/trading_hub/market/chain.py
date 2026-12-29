"""Option-chain reads over the shared read-only TWS connection (core.tws, client 50).

Market-data snapshots and contract details only. No connection of its own: it borrows `tws.ib`
and refuses to run when TWS is down (callers show the recorder / expected moves as missing).
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime

from trading_hub.core import calendar as nyse
from trading_hub.core import quotes
from trading_hub.core.lines import Lines
from trading_hub.core.tws import answer

UNDER_WAIT_S = 10  # longest wait for the underlying's price
QUOTE_BATCH = 45     # streamed option lines at once (the account's market-data line limit is shared with the risk feed)
QUOTE_WAIT_S = 10.0  # longest wait for one batch
NEARLY_S, NEARLY_FRAC = 4.0, 0.95   # after this long, stop once this share of the batch has its greeks
POLL_S = 0.2
BA_GRACE_S = 0.6     # a line with its greeks waits this long for bid/ask (a no-bid line never gets one) before it counts as done
CLOSE_GRACE_S = 1.0  # only yesterday's close has arrived: wait this long for a price of today
TYPE_GRACE_S = 1.0   # the price is in, TWS has not said yet whether it is live
QUOTE_TTL_S = 120    # a quote this fresh is reused (the four FLY scans ask for many of the same SPX lines)
SHORT_TTL_S = 20     # a line that came back without greeks or a price is read again after this long, not after QUOTE_TTL_S
_QUAL: dict = {}     # (sym, expiry, strike, right, class) -> qualified Option, or None when TWS has no such contract
_QUOTES: dict = {}   # same key -> (monotonic time, row, ttl seconds)
log = logging.getLogger(__name__)
AM_INDEXES = ("SPX", "RUT", "NDX")   # their standard monthlies settle at the open; TWS lists them a session early
INDEX_EXCH = {"SPX": "CBOE", "RUT": "RUSSELL", "NDX": "NASDAQ", "XSP": "CBOE", "VIX": "CBOE", "VIX9D": "CBOE", "VIX3M": "CBOE"}


def _num(v, lo=0.0):
    return v if v is not None and not (isinstance(v, float) and math.isnan(v)) and v >= lo else None


class TwsChain:
    def __init__(self, tws):
        if tws is None or tws.ib is None or not tws.status.connected:
            raise RuntimeError("TWS is not connected (read-only connection on client 50).")
        self.ib = tws.ib
        self.live: dict = {}     # sym -> did the last level come from a live quote (not frozen, delayed or yesterday's close)?
        self.kind: dict = {}     # sym -> what TWS says the last level is: "live", "frozen", "delayed", ..., "close" (only yesterday's close came), None: not said

    async def _underlying(self, sym):
        from ib_async import Index, Stock
        c = Index(sym, INDEX_EXCH[sym], "USD") if sym in INDEX_EXCH else Stock(sym, "SMART", "USD")
        q = await answer(self.ib.qualifyContractsAsync(c), sym)
        if not q or not c.conId:
            raise LookupError(f"{sym}: unknown underlying")
        self.ib.reqMarketDataType(2)  # live in session, frozen close otherwise
        # streamed, not reqTickersAsync: a snapshot never completes for an index (no bid/ask) and hung (seen live)
        # nothing on the ticker is reset: ib_async 3.1 (core/tws.MIN_IB) gives an empty one, or the one a running stream keeps up to date, whose type TWS won't say again
        px, now, waited, had_close, unsaid = None, None, 0.0, 0.0, 0.0
        with Lines(self.ib) as lines:
            tk = lines.stream(c)
            while now is None and waited < UNDER_WAIT_S and had_close < CLOSE_GRACE_S or now is not None and tk.marketDataType is None and unsaid < TYPE_GRACE_S:
                await asyncio.sleep(0.25)
                waited += 0.25
                now = next((v for v in (tk.last, tk.marketPrice()) if _num(v, 1e-9)), None)
                px = now if now is not None else tk.close if _num(tk.close, 1e-9) else None
                unsaid += 0.25 if now is not None else 0.0
                had_close += 0.25 if px is not None else 0.0     # yesterday's close can land just before today's price does
            self.live[sym] = now is not None and tk.marketDataType == quotes.LIVE     # not said is not live
            self.kind[sym] = None if px is None else "close" if now is None else "live" if self.live[sym] else quotes.NOT_LIVE.get(tk.marketDataType)
        return c, px

    async def level(self, sym):
        """Live (in session) or frozen-close level of an index such as VIX; None when TWS sends nothing."""
        try:
            return (await self._underlying(sym))[1]
        except LookupError:
            return None

    async def live_level(self, sym):
        """The same, but None unless it is a live quote: yesterday's close must not decide anything today."""
        px = await self.level(sym)
        return px if self.live.get(sym) else None

    async def index_spot_and_params(self, sym, exchange):
        """(spot, [{trading_class, expirations, strikes}]) for the SMART option chain."""
        und, spot = await self._underlying(sym)
        if not spot:
            raise RuntimeError(f"{sym}: no underlying price")
        params = await answer(self.ib.reqSecDefOptParamsAsync(sym, "", und.secType, und.conId), f"{sym} expiries")
        return spot, [{"trading_class": p.tradingClass, "expirations": list(p.expirations), "strikes": list(p.strikes)}
                      for p in params if p.exchange == "SMART"]

    # from: OD desk/chain.py:55 (option_params)
    async def option_params_for(self, sym):
        """(spot, {settle_expiry: (trading_class, strikes, ib_expiry)}); AM monthlies keyed by their Friday."""
        und, spot = await self._underlying(sym)
        params = [p for p in await answer(self.ib.reqSecDefOptParamsAsync(und.symbol, "", und.secType, und.conId), f"{sym} expiries") if p.exchange == "SMART"]
        out, std = {}, und.symbol
        for p in params:
            for e in p.expirations:
                d = datetime.strptime(e, "%Y%m%d").date()
                k = nyse.settle_date(d) if p.tradingClass == std and sym in AM_INDEXES else d
                key = k.strftime("%Y%m%d")
                monthly = k == nyse.monthly_settlement(k.year, k.month)
                prefer = (p.tradingClass == std) if monthly else (p.tradingClass != std)
                if key not in out or prefer:
                    out[key] = (p.tradingClass, sorted(p.strikes), e)
        return spot, out

    # from: OD desk/chain.py:79 (snapshot), streamed since 10 Dec 2026
    async def quotes(self, sym, grid, batch=QUOTE_BATCH):
        """grid [(ib_expiry, strike, right, trading_class)] -> quote rows (bid/ask/mid, IBKR model IV and greeks).

        10 Dec 2026: the SPX/RUT chain took 6.4 min and the FLY chains 10+ min in a live session. Each batch of 45 was a
        reqTickersAsync snapshot, and an option snapshot only ends when IBKR closes it (about 11 s, up to the 30 s cap),
        whatever has already arrived. Now each batch streams and is cancelled as soon as every line has its model greeks
        (usually 1-3 s), or once nearly all have, or at QUOTE_WAIT_S. Qualified contracts (and strikes TWS says don't
        exist) are remembered for the day, and quotes for QUOTE_TTL_S, so the four FLY scans and repeat clicks don't
        re-ask TWS for the same SPX lines."""
        import time

        from ib_async import Option
        t0 = time.monotonic()
        keys = [(sym, e, float(k), r, cls) for e, k, r, cls in grid]
        from ..core.clock import us_date
        day = us_date()
        if _QUAL.get("day") != day:      # before the cache is read: a quote from before midnight ET is never served today
            _QUAL.clear()
            _QUOTES.clear()
            _QUAL["day"] = day
        now = time.monotonic()
        rows_by: dict = {}
        todo = []
        for key in dict.fromkeys(keys):
            hit = _QUOTES.get(key)
            if hit and now - hit[0] <= min(hit[2], QUOTE_TTL_S):
                rows_by[key] = hit[1]
            else:
                todo.append(key)
        cached = len(rows_by)
        new = [key for key in todo if key not in _QUAL]
        for i in range(0, len(new), 50):
            keys_i = new[i:i + 50]
            part = [Option(s, e, k, r, "SMART", tradingClass=cls) for s, e, k, r, cls in keys_i]
            await answer(self.ib.qualifyContractsAsync(*part), "option contracts", 60)     # fills conId in place; unknown ones stay at 0
            if not any(c.conId for c in part):
                continue        # nothing qualified: more likely a TWS hiccup than 50 missing strikes, so ask again next time
            for key, c in zip(keys_i, part):
                _QUAL[key] = c if c.conId else None          # None: TWS has no such contract (remembered for the day)
        q = [(key, _QUAL[key]) for key in todo if _QUAL.get(key) is not None]
        waited = []
        for i in range(0, len(q), batch):
            part = q[i:i + batch]
            seen: dict = {}      # id(ticker) -> when its greeks first showed
            with Lines(self.ib) as lines:
                tks = [lines.stream(c) for _, c in part]
                t_b = time.monotonic()
                while True:
                    await asyncio.sleep(POLL_S)
                    el = time.monotonic() - t_b
                    done = sum(1 for t in tks if _settled(t, seen, time.monotonic()))
                    if done == len(tks) or el >= QUOTE_WAIT_S or (el >= NEARLY_S and done >= NEARLY_FRAC * len(tks)):
                        break
            waited.append(round(time.monotonic() - t_b, 1))
            stamp = time.monotonic()
            for (key, c), t in zip(part, tks):
                row = _row(c, t)
                rows_by[key] = row
                # a line that came back without greeks or a price is read again soon, not poisoned for QUOTE_TTL_S; but
                # not at once either: a dead line makes its batch wait out QUOTE_WAIT_S every time it is asked for
                _QUOTES[key] = (stamp, row, QUOTE_TTL_S if _usable(row) else SHORT_TTL_S)
        rows = [rows_by[k] for k in dict.fromkeys(keys) if k in rows_by]
        log.info("chain quotes %s: %d asked, %d cached, %d read in %d batches (%s s each), %d rows, %.1f s",
                 sym, len(keys), cached, len(q), len(waited), "/".join(map(str, waited)) or "-", len(rows),
                 time.monotonic() - t0)
        return rows

    def unlisted(self, sym, grid) -> list[tuple]:
        """Which of `grid` TWS said it has no contract for when `quotes` asked today."""
        return [g for g in grid if _QUAL.get((sym, g[0], float(g[1]), g[2], g[3]), False) is None]


def _complete(t) -> bool:
    g = getattr(t, "modelGreeks", None)
    return g is not None and _num(getattr(g, "impliedVol", None)) is not None


def _settled(t, seen: dict, now: float) -> bool:
    """Greeks in, and bid/ask in too (model greeks can land before the quote ticks). A line with no bid never gets one,
    so BA_GRACE_S after its greeks it counts as done anyway: the wait is bounded, not NEARLY_S."""
    if not _complete(t):
        return False
    if _num(getattr(t, "bid", None)) is not None and _num(getattr(t, "ask", None), 1e-12) is not None:
        return True
    return now - seen.setdefault(id(t), now) >= BA_GRACE_S


def _usable(row: dict) -> bool:
    return row["ib_iv"] is not None and (row["mid"] is not None or row["ask"] is not None)


def _row(c, t) -> dict:
    bid, ask = _num(t.bid), _num(t.ask, 1e-12)
    if bid is not None and ask is not None and bid > ask:
        bid = ask = None   # a crossed quote is a data error: missing, not a mid with no spread
    g = t.modelGreeks
    return dict(expiry=c.lastTradeDateOrContractMonth, strike=c.strike, right=c.right,
                bid=bid, ask=ask, mid=quotes.mid(bid, ask),
                ib_iv=_num(g.impliedVol) if g else None, gamma=g.gamma if g else None,
                vega=g.vega if g else None, theta=g.theta if g else None,
                delta=g.delta if g else None, con_id=c.conId, trading_class=c.tradingClass,
                mdt=getattr(t, "marketDataType", None))
