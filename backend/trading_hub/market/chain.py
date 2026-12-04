"""Option-chain reads over the shared read-only TWS connection (core.tws, client 50).

Market-data snapshots and contract details only. No connection of its own: it borrows `tws.ib`
and refuses to run when TWS is down (callers show the recorder / expected moves as missing).
"""
from __future__ import annotations

import asyncio
import math
from datetime import datetime, timedelta

UNDER_WAIT_S = 10  # longest wait for the underlying's price
SNAP_WAIT_S = 30  # longest wait for one batch of option snapshots
INDEX_EXCH = {"SPX": "CBOE", "RUT": "RUSSELL", "NDX": "NASDAQ", "XSP": "CBOE", "VIX": "CBOE", "VIX9D": "CBOE", "VIX3M": "CBOE"}


class _Empty:  # a contract with no ticker at all: every field missing
    bid = ask = last = close = modelGreeks = None


def _num(v, lo=0.0):
    return v if v is not None and not (isinstance(v, float) and math.isnan(v)) and v >= lo else None


class TwsChain:
    def __init__(self, tws):
        if tws is None or tws.ib is None or not tws.status.connected:
            raise RuntimeError("TWS is not connected (read-only connection on client 50).")
        self.ib = tws.ib

    async def _underlying(self, sym):
        from ib_async import Index, Stock
        c = Index(sym, INDEX_EXCH[sym], "USD") if sym in INDEX_EXCH else Stock(sym, "SMART", "USD")
        q = await self.ib.qualifyContractsAsync(c)
        if not q or not c.conId:
            raise LookupError(f"{sym}: unknown underlying")
        self.ib.reqMarketDataType(2)  # live in session, frozen close otherwise
        # streamed, not reqTickersAsync: a snapshot never completes for an index (no bid/ask) and hung (seen live)
        tk = self.ib.reqMktData(c, "", False, False)
        px, waited = None, 0.0
        try:
            while px is None and waited < UNDER_WAIT_S:
                await asyncio.sleep(0.25)
                waited += 0.25
                px = next((v for v in (tk.last, tk.marketPrice(), tk.close) if _num(v, 1e-9)), None)
        finally:
            self.ib.cancelMktData(c)
        return c, px

    async def level(self, sym):
        """Live (in session) or frozen-close level of an index such as VIX; None when TWS sends nothing."""
        try:
            return (await self._underlying(sym))[1]
        except LookupError:
            return None

    async def index_spot_and_params(self, sym, exchange):
        """(spot, [{trading_class, expirations, strikes}]) for the SMART option chain."""
        und, spot = await self._underlying(sym)
        if not spot:
            raise RuntimeError(f"{sym}: no underlying price")
        params = await self.ib.reqSecDefOptParamsAsync(sym, "", und.secType, und.conId)
        return spot, [{"trading_class": p.tradingClass, "expirations": list(p.expirations), "strikes": list(p.strikes)}
                      for p in params if p.exchange == "SMART"]

    # from: OD desk/chain.py:55 (option_params)
    async def option_params_for(self, sym):
        """(spot, {settle_expiry: (trading_class, strikes, ib_expiry)}); AM monthlies keyed by their Friday."""
        und, spot = await self._underlying(sym)
        params = [p for p in await self.ib.reqSecDefOptParamsAsync(und.symbol, "", und.secType, und.conId) if p.exchange == "SMART"]
        out, std = {}, und.symbol
        for p in params:
            for e in p.expirations:
                d = datetime.strptime(e, "%Y%m%d").date()
                key = e
                if p.tradingClass == std and d.weekday() == 3 and 15 <= (d + timedelta(days=1)).day <= 21:
                    key = (d + timedelta(days=1)).strftime("%Y%m%d")
                k = datetime.strptime(key, "%Y%m%d").date()
                third_fri = k.weekday() == 4 and 15 <= k.day <= 21
                prefer = (p.tradingClass == std) if third_fri else (p.tradingClass != std)
                if key not in out or prefer:
                    out[key] = (p.tradingClass, sorted(p.strikes), e)
        return spot, out

    # from: OD desk/chain.py:79 (snapshot)
    async def quotes(self, sym, grid, batch=45):
        """grid [(ib_expiry, strike, right, trading_class)] -> quote rows (bid/ask/mid, IBKR model IV and greeks)."""
        from ib_async import Option
        cons = [Option(sym, e, k, r, "SMART", tradingClass=cls) for e, k, r, cls in grid]
        q = []
        for i in range(0, len(cons), 50):
            q += [c for c in await self.ib.qualifyContractsAsync(*cons[i:i + 50]) if c and c.conId]
        rows = []
        for i in range(0, len(q), batch):
            part = q[i:i + batch]
            try:  # a snapshot that never ends must not hang the recorder: take what arrived
                tks = await asyncio.wait_for(self.ib.reqTickersAsync(*part), SNAP_WAIT_S)
            except asyncio.TimeoutError:
                tks = [self.ib.ticker(c) or _Empty() for c in part]
            await asyncio.sleep(0)
            for c, t in zip(part, tks):
                bid, ask = _num(t.bid), _num(t.ask, 1e-12)
                g = t.modelGreeks
                rows.append(dict(expiry=c.lastTradeDateOrContractMonth, strike=c.strike, right=c.right,
                                 bid=bid, ask=ask, mid=(bid + ask) / 2 if bid is not None and ask is not None else None,
                                 ib_iv=_num(g.impliedVol) if g else None, gamma=g.gamma if g else None,
                                 vega=g.vega if g else None, theta=g.theta if g else None,
                                 delta=g.delta if g else None, con_id=c.conId, trading_class=c.tradingClass,
                                 mdt=getattr(t, "marketDataType", None)))
        return rows
