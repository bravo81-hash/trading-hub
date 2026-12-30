"""Which prices the hub keeps streaming from TWS, and what they say (C30, 30 Dec 2026).

IBKR allows a login about 100 streamed prices at once, TWS's own windows included, so not everything can stream. In this order:
  1. SPX, RUT and VIX, always;
  2. every option of the trades on his screen (the page says which, once a second);
  3. the tickers he holds;
  4. the rest of the book in rounds: a trade at a time, all its options together, open only until they have answered.
`step` runs twice a second. It works out what should be open, and opens and closes the difference. When another part of the hub needs room
(`core/lines.py` asks), the last in that order go first. When IBKR refuses one for want of room (error 101) the feed gets smaller and
grows back slowly. Read-only: nothing here knows about orders.
"""
from __future__ import annotations

import copy
import logging
import re
import time
from datetime import UTC, datetime
from typing import Any

from trading_hub.core.lines import Lines, _key
from trading_hub.core.tws import answer
from trading_hub.positions.settlement import INDEX_EXCHANGE, _num
from trading_hub.risk import metrics
from trading_hub.risk.feed import market_mid

log = logging.getLogger(__name__)

ALWAYS = ("SPX", "RUT", "VIX")
CAP = 40            # prices the feed keeps open at most (settings tws.live_lines; 0 = off)
TOTAL = 60          # and the whole hub, so that TWS's own windows keep the other 40 or so
FLOOR = 6
ROUND = 12          # of the feed's own, kept for the rounds
RATE = 12.0         # messages a second the rounds may send on average. IBKR allows 50 for everything, and ib_async lets the rest of the hub wait behind them
OPENS = 8           # and never more new prices than this in one look, half a second
TURN_S = 6.0        # a trade that hasn't answered by then has to wait for its next turn
PART_S = 2.5        # how long to wait for the rest of an answer
WATCH_S = 8.0       # a trade counts as on screen this long after the page last asked for it
QUIET_S = 45.0      # with nothing moving for this long the prices have stopped, whatever the connection says
REST_S = 10.0       # after a refusal nothing new is opened for this long
GROW_S = 300.0
ASK_AGAIN_S = 300.0
NO_ROOM = 101
FARM_DOWN, FARM_UP = 2103, 2104
LOST, BACK, BACK_EMPTY, ELSEWHERE = {1100, 2110}, 1102, 1101, 10197


def option_key(cls: str, right: str, strike: float, expiry: str) -> tuple:
    from trading_hub.risk.live_book import contract
    return contract("", cls, right, strike, expiry)[1:]


def groups(data: dict | None) -> dict[str, list[tuple]]:
    """{trade id: the contracts of its options} of every option trade he holds."""
    from trading_hub.risk import inputs
    return {str(t.get("id")): [option_key(lg.get("root") or t["underlying"], lg["right"], lg["strike"], lg["expiry"]) for lg in t["legs"]]
            for t in (inputs.everything(data) if data else [])}


class Feed:
    def __init__(self, cap: int = CAP, clock=time.monotonic):
        self.max = self.cap = int(cap)
        self._clock = clock
        self.options: dict[tuple, dict] = {}     # {contract: its last reading, with "at"}
        self.quotes: dict[str, dict] = {}        # {ticker: {px, chg_pct, at}}
        self.watched: dict[str, float] = {}
        self.trades: dict[str, list[tuple]] = {}
        self.refused = 0                         # how often IBKR had no room, this connection
        self._down: dict[str, str] = {}
        self._ib: Any = None
        self._forget()

    # ------------------------------------------------------------ what the page asks for
    def watch(self, ids) -> None:
        t = self._clock()
        for i in ids:
            self.watched[str(i)] = t

    def on_screen(self) -> list[str]:
        t = self._clock()
        self.watched = {i: at for i, at in self.watched.items() if t - at < WATCH_S}
        return sorted(self.watched, key=lambda i: -self.watched[i])

    # ------------------------------------------------------------ the connection
    def _forget(self) -> None:
        self._open: dict[tuple, tuple[Lines, Any, Any, float]] = {}     # {("opt", contract) or ("px", ticker): (its line, contract, stream, since)}, most wanted first
        self._turn: list[tuple] = []
        self._turn_at = self._rest_until = self._began = 0.0
        self._cut_at = self._clock()
        self._contracts: dict[str, Any] = {}
        self._asked: dict[str, float] = {}
        self._held: dict[tuple, Any] = {}
        self._held_from: Any = None
        self.read_at: dict[tuple, float] = {}        # when a contract last had its turn, answered or not

    def attach(self, ib: Any) -> None:
        """Take up this connection. A new one starts with nothing open; the last readings keep their times."""
        if ib is self._ib:
            return
        self.detach()
        self._ib, self.cap, self.refused, self._down = ib, self.max, 0, {}
        self._forget()
        self._began = self._clock()
        ib._hub_room = self.make_room
        if hasattr(ib, "errorEvent"):
            ib.errorEvent += self._error
        if callable(getattr(ib, "reqMarketDataType", None)):
            ib.reqMarketDataType(2)      # as the risk step asks: live in the session

    def detach(self) -> None:
        ib, self._ib = self._ib, None
        if ib is None:
            return
        for line, *_ in self._open.values():
            line.__exit__()
        self._forget()
        ib._hub_room = None
        if hasattr(ib, "errorEvent"):
            ib.errorEvent -= self._error

    def _error(self, _id: int, code: int, msg: str = "", c: Any = None, *_: Any) -> None:
        if code == NO_ROOM:
            now = self._clock()
            if now >= self._rest_until:       # a burst of refusals is one
                self.refused += 1
                self.cap = max(min(FLOOR, self.max), int(min(self.cap, len(self._open) or self.cap) * 0.6))
                log.warning("IBKR has no room for more streamed prices: the live prices go down to %d", self.cap)
            self._rest_until, self._cut_at = now + REST_S, now
            for k in [k for k, (_l, own, *_) in self._open.items() if c is not None and _key(own) == _key(c)] + list(self._open)[self.cap:]:
                self._close(k)
        elif code in LOST:
            self._down["ibkr"] = "TWS lost its connection to IBKR"
        elif code == ELSEWHERE:
            self._down["login"] = "IBKR sends live prices to another login of yours"
        elif code == FARM_DOWN:
            if (farm := _farm(msg)).startswith("us"):
                self._down[farm] = "TWS lost IBKR's price server"
        elif code == FARM_UP:
            self._down.pop(_farm(msg), None)
        elif code in (BACK, BACK_EMPTY):
            self._down.clear()
            if code == BACK_EMPTY:       # TWS forgot what was streaming
                for k in list(self._open):
                    self._close(k)

    def why(self) -> str | None:
        """Why nothing is live now, or None."""
        if self._ib is None:
            return "TWS is not connected"
        if self._down:
            return next(iter(self._down.values()))
        moved = [t.timestamp() for _l, _c, x, _s in self._open.values() if (t := getattr(x, "time", None))]
        if self._clock() - self._began > QUIET_S and (not moved or time.time() - max(moved) > QUIET_S):
            return "no price has moved for a while"
        return None

    # ------------------------------------------------------------ room
    def _others(self) -> int:
        readers, own = getattr(self._ib, "_hub_readers", {}), {_key(c) for _l, c, *_ in self._open.values()}
        return sum(1 for k, n in readers.items() if n > (k in own))

    def make_room(self) -> None:
        """Another reader is about to open one more price."""
        if self._ib is None or len(getattr(self._ib, "_hub_readers", {})) < TOTAL:
            return
        readers = self._ib._hub_readers
        for k in reversed(list(self._open)):
            if readers.get(_key(self._open[k][1]), 0) == 1:      # shared with another reader, closing it would free nothing
                self._close(k)
                return

    def _close(self, k: tuple) -> None:
        if (got := self._open.pop(k, None)) is not None:
            got[0].__exit__()

    # ------------------------------------------------------------ what should be open
    def hold(self, positions) -> None:
        """The options he holds, by contract."""
        stamp = tuple((id(p.contract), float(p.position)) for p in positions)
        if stamp == self._held_from:
            return
        self._held, self._held_from = {}, stamp
        for p in positions:
            c = p.contract
            if c.secType != "OPT" or not p.position or not c.conId:
                continue
            k = option_key(c.tradingClass or c.symbol, c.right, c.strike, c.lastTradeDateOrContractMonth)
            if k not in self._held:
                own = copy.copy(c)       # the positions list is ib_async's own
                own.exchange = "SMART"
                self._held[k] = own

    def tickers(self, positions) -> list[str]:
        have = {p.contract.symbol for p in positions if p.position and (p.contract.secType == "OPT" or p.contract.secType == "STK" and (p.contract.currency or "USD") == "USD")}
        return [*ALWAYS, *sorted(s for s in have if s and s not in ALWAYS)]

    def unknown(self, names) -> list[str]:
        now = self._clock()
        return [s for s in names if s not in self._contracts and now - self._asked.get(s, -1e9) >= ASK_AGAIN_S]

    async def learn(self, names) -> None:
        """TWS's own number for each ticker, asked once. One it doesn't know is asked for again later."""
        ib = self._ib
        for sym in self.unknown(names):
            if ib is None or ib is not self._ib:
                return
            self._asked[sym] = self._clock()
            try:
                c = metrics._underlying(sym)
                got = await answer(ib.qualifyContractsAsync(c), sym)
                if ib is self._ib and got and got[0] is not None:
                    self._contracts[sym] = got[0]
            except Exception as exc:  # noqa: BLE001  the others still stream
                log.warning("no live price for %s: %s", sym, exc)

    def _wanted(self, trades: dict[str, list[tuple]], names: list[str], room: int) -> list[tuple[tuple, Any]]:
        """[(name of the line, contract)], most wanted first, never more than `room`."""
        out: dict[tuple, Any] = {("px", s): self._contracts[s] for s in ALWAYS if s in self._contracts}
        out = dict(list(out.items())[:room])
        now = self._clock()
        held = {i: [k for k in dict.fromkeys(ks) if k in self._held] for i, ks in trades.items()}
        watched = [i for i in self.on_screen() if i in held]
        every, first = {("opt", k) for ks in held.values() for k in ks}, True
        for i in watched:
            new = {("opt", k): self._held[k] for k in held[i] if ("opt", k) not in out}
            # all of a trade or none of it: half a trade has no P&L. After the first the rounds keep their share, or the trades that don't fit are never read whole
            left = room if first or every <= out.keys() | new.keys() else room - ROUND
            if new and len(out) + len(new) <= left:
                out |= new
                first = False
        rest = {i: ks for i, ks in held.items() if any(("opt", k) not in out for k in ks)}
        spare = [(("px", s), self._contracts[s]) for s in names if s in self._contracts and ("px", s) not in out]
        keep = min(ROUND, max(room - len(out), 0)) if rest else 0
        out |= dict(spare[:max(room - len(out) - keep, 0)])
        space = max(room - len(out), 0)
        # the rounds
        self._turn = [k for k in self._turn if k in self._held and ("opt", k) not in out]
        settled = all((o := self._open.get(("opt", k))) and _ready(o[2], now - o[3]) for k in self._turn)
        paced = now - self._turn_at >= 2 * len(self._turn) / RATE        # each of them was opened and will be closed
        if self._turn and (settled and paced or now - self._turn_at >= TURN_S or len(self._turn) > space):
            for k in self._turn if len(self._turn) <= space else ():
                self.read_at[k] = now
            self._turn = []
        if not self._turn and space:
            last = lambda k: self.read_at.get(k, -1e9)  # noqa: E731
            due = lambda i: (now - min(last(k) for k in rest[i] if ("opt", k) not in out)) * (3 if i in watched else 1)  # noqa: E731
            for i in sorted(rest, key=lambda i: (-due(i), i)):
                new = [k for k in rest[i] if ("opt", k) not in out and k not in self._turn]
                if len(self._turn) + len(new) <= space:
                    self._turn += new
                elif not self._turn:         # more options than the rounds have room for: a part at a time, the oldest first
                    self._turn = sorted(new, key=last)[:space]
                if len(self._turn) >= space:
                    break
            self._turn_at = now
        return [*out.items(), *((("opt", k), self._held[k]) for k in self._turn)]

    # ------------------------------------------------------------ one look
    def step(self, positions, trades: dict[str, list[tuple]]) -> None:
        """Read what is open, then open and close what has changed. No waiting in here."""
        if self._ib is None:
            return
        now = self._clock()
        self.hold(positions)
        self.trades = trades
        self.collect()
        if self.cap < self.max and now - self._cut_at > GROW_S:
            self.cap, self._cut_at = min(self.max, self.cap + 4), now
        for k in [k for k, (_l, _c, t, _s) in self._open.items() if _over(t)]:       # TWS refused or ended it
            self._close(k)
        want = self._wanted(trades, self.tickers(positions), max(min(self.cap, TOTAL - self._others()), 0))
        names = dict(want)
        for k in [k for k in self._open if k not in names]:
            self._close(k)
        kept, self._open, new = self._open, {}, 0
        try:
            for k, c in want:
                if k in kept:
                    self._open[k] = kept.pop(k)
                elif now >= self._rest_until and new < OPENS:       # the others at the next look, the most wanted first
                    new += 1
                    line = Lines(self._ib)
                    line.asks = False
                    self._open[k] = (line, c, line.stream(c), now)
        finally:
            self._open |= kept

    def collect(self) -> None:
        """Write down what every open price says now. One that isn't live, or hasn't answered, leaves its last reading and that one's time."""
        if self.why():
            return
        at = datetime.now(UTC)
        for (kind, k), (_l, c, t, since) in self._open.items():
            if kind == "opt":
                if _ready(t, self._clock() - since):
                    self.options[k] = {**metrics.reading(c, t), "at": at}
            elif (q := _price(c, t)) is not None:
                self.quotes[k] = {**q, "at": at}

    def streaming(self) -> tuple[int, int]:
        """(trades on screen that stream whole, trades on screen)."""
        ids = [i for i in self.on_screen() if self.trades.get(i)]
        return sum(all(("opt", k) in self._open for k in self.trades[i]) for i in ids), len(ids)

    def lines(self) -> int:
        return len(self._open)


def _farm(msg: str) -> str:
    return (re.split(r"[:;]", msg or "")[-1]).strip().lower()


def _over(t: Any) -> bool:
    e = getattr(t, "updateEvent", None)
    return bool(e is not None and callable(getattr(e, "done", None)) and e.done())


def _ready(t: Any, open_s: float) -> bool:
    """A live answer: bid, ask and IB's Greeks. An option nobody bids for, or that IB's model leaves out, never sends all of them: after a moment
    what there is counts (`risk/feed.price_of` then says "IB model" where the price isn't the market's)."""
    if t.marketDataType != 1:
        return False
    quoted = market_mid(_num(getattr(t, "bid", None)), _num(getattr(t, "ask", None))) is not None
    model = _num(getattr(t.modelGreeks, "optPrice", None)) is not None
    return (quoted and model) or ((quoted or model) and open_s >= PART_S)


def _price(c: Any, t: Any) -> dict | None:
    """The price of an index or a share: its last trade, or halfway bid and ask where the last one lies outside them."""
    if t.marketDataType != 1:
        return None
    last, close = _num(getattr(t, "last", None)), _num(getattr(t, "close", None))
    mid = None if c.symbol in INDEX_EXCHANGE else market_mid(_num(getattr(t, "bid", None)), _num(getattr(t, "ask", None)))
    px = mid if mid and (not last or not _num(t.bid) <= last <= _num(t.ask)) else last
    if not px or px <= 0:
        return None
    return {"px": px, "chg_pct": 100 * (px / close - 1) if close and close > 0 else None}
