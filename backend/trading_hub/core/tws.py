"""The one read-only TWS connection (K1, PROPOSALS decision 3B).

Every view reads through this service on `tws.read_client_id` (50). It always connects
with `readonly=True`; order code lives only in staging/ on client 77.

- Fixed client IDs, no random fallback (BUG-9: FLY's fallback 42 clashed with OD's 42).
- Port comes from settings; the status says live (7496) or paper (7497) so the top bar
  can always show which (BUG-10).
- With `tws.places` (24 Dec 2026: one hub on the Mac, two computers with TWS on them, one IBKR login) it uses the first
  place whose TWS is really logged in, moves up when a better one opens, and moves on when the login goes elsewhere.
  `Place` and `places()` are the one list; staging follows the place this service is on (`where()`).
- Reconnects with back-off. A clash (IB error 326, client ID in use) is reported in
  plain English instead of silently trying another ID.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from trading_hub.core import clock, db

log = logging.getLogger(__name__)

PAPER_PORTS = {7497, 4002}
LIVE_PORTS = {7496, 4001}

# Plain-English text for the IB errors people actually hit (F13 grows this list).
IB_ERRORS = {
    326: "Client ID {cid} is already in use by another program. Close the other app or change tws.read_client_id.",
    502: "Couldn't reach TWS on {host}:{port}. Is TWS (or IB Gateway) running with the API enabled?",
    504: "Not connected to TWS.",
    1100: "TWS lost its connection to IBKR's servers.",
    1102: "TWS reconnected to IBKR's servers.",
    2110: "TWS lost its connection to IBKR's servers.",
}


# IBKR notices that the connection to its servers or a data farm is OK again.
RESTORED = {1101, 1102, 2104, 2106, 2158}


MIN_IB = (3, 1)      # older ones hand out the last request's prices as new, marked live
REACH_S = 2.0        # how long a place's port may take to answer
SETTLE_S = 2.0       # TWS says within a moment of connecting that it is out of touch with IBKR
PROOF_S = 10.0       # one daily bar of SPX: only a TWS that holds the login can fetch it
AWAY_S = 45.0        # out of touch this long before another place is tried
RETRY_PLACE_S = 120.0  # a place that answered but isn't logged in is left alone this long
ANSWER_S = 30.0      # how long one answer may take; see answer()
CLOSE_S = 2.0        # how long the end of an old connection may take
AGO_S = 45           # `where()`: how old the hub's word may be (it is said at least every 30 s or so, `TwsService.run`)
LOST = {1100, 2110}
TAKEN = 10197        # "No market data during competing live session"
TAKEN_WORDS = "different ip address"   # error 162: "Trading TWS session is connected from a different IP address"


@dataclass(frozen=True)
class Place:
    """One TWS the hub may use. `mode` is said in settings when the port isn't one of TWS's own (a forwarded port)."""
    name: str
    host: str
    port: int
    mode: str


def port_mode(port: int | None) -> str:
    if port in LIVE_PORTS:
        return "live"
    if port in PAPER_PORTS:
        return "paper"
    return "unknown"


db.migration("tws:1", """
CREATE TABLE IF NOT EXISTS tws_where (
    id   INTEGER PRIMARY KEY CHECK (id = 1),
    ts   TEXT NOT NULL,   -- ET
    name TEXT             -- the place in tws.places the hub reads from, NULL: none
)
""")


def places(settings: dict | None) -> list[Place]:
    """Every TWS from settings, best first. Without `tws.places` it is the one at tws.host and tws.port."""
    t = (settings or {}).get("tws") or {}
    out = []
    for i, p in enumerate(t.get("places") or []):
        port = int(p["port"])
        mode = str(p.get("mode") or port_mode(port))
        if mode not in ("live", "paper", "unknown") or (port_mode(port) != "unknown" and mode != port_mode(port)):
            raise ValueError(f"tws.places: port {port} can't be {mode}")
        out.append(Place(str(p.get("name") or f"TWS {i + 1}"), str(p.get("host", "127.0.0.1")), port, mode))
    if len({p.name for p in out}) != len(out):
        raise ValueError("tws.places: two places have the same name")
    port = int(t.get("port", 7496))
    return out or [Place("TWS", str(t.get("host", "127.0.0.1")), port, port_mode(port))]


def note_where(con, p: Place | None, now: datetime | None = None) -> None:
    """Which place the hub reads from now (None: none), for the staging process."""
    con.execute("INSERT INTO tws_where (id, ts, name) VALUES (1,?,?) ON CONFLICT(id) DO UPDATE SET ts=excluded.ts, name=excluded.name",
                (clock.now_et(now).isoformat(timespec="seconds"), p.name if p else None))
    con.commit()


def where(con, settings: dict | None, now: datetime | None = None) -> Place | None:
    """The place the hub said it is on in the last two minutes, or None."""
    r = con.execute("SELECT ts, name FROM tws_where WHERE id=1").fetchone()
    if r is None or not r["name"] or (clock.now_et(now) - datetime.fromisoformat(r["ts"])).total_seconds() > AGO_S:
        return None
    return next((p for p in places(settings) if p.name == r["name"]), None)


async def reach(p: Place, timeout: float = REACH_S) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(p.host, p.port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    w.close()
    return True


async def let_go(ib: Any, timeout: float = CLOSE_S) -> None:
    """Disconnect, and wait until the socket is really closed. ib_async takes the end of the old socket for a refusal by
    the next TWS ("Peer closed connection during the handshake") when the same IB connects again at once (BUG-87)."""
    ib.disconnect()
    conn = getattr(getattr(ib, "client", None), "conn", None)
    for last in (False, True):
        end = asyncio.get_running_loop().time() + timeout
        while getattr(conn, "transport", None) is not None and asyncio.get_running_loop().time() < end:
            await asyncio.sleep(0.02)
        if (t := getattr(conn, "transport", None)) is None or last:
            return
        t.abort()                # the other computer went away without a word: don't wait for its goodbye


async def answer(work: Any, what: str, seconds: float = ANSWER_S) -> Any:
    """Wait for TWS's answer, but not for ever (BUG-115). When the computer sleeps, the end of an answer can get lost while the
    connection lives on. ib_async has no limit of its own, and every later call for the same thing (positions, orders) joins the
    one that never ends. Giving up here ends that request, so the next one is sent afresh. An answer that the computer slept
    through is not taken either: part of it is from before the sleep."""
    began = time.time()
    try:
        got = await asyncio.wait_for(work, seconds)
    except (TimeoutError, asyncio.TimeoutError):
        raise TimeoutError(f"TWS did not answer within {seconds:g} s: {what}") from None
    if time.time() - began > seconds + 5:
        raise TimeoutError(f"the computer slept during the read: {what}")
    return got


async def nap(seconds: float, step: float = 10, wake: Callable[[], Any] | None = None) -> None:
    """Sleep by the wall clock: the timer of `asyncio.sleep` can stand still while the computer sleeps, and the rest of the
    pause was then still waited out. `wake`: ends it early once this says so."""
    end = time.time() + seconds
    while 0 < (left := end - time.time()) <= seconds:
        await asyncio.sleep(min(step, left))
        if wake and wake():
            return


def _taken(code: int, msg: str) -> bool:
    return code == TAKEN or (code == 162 and TAKEN_WORDS in (msg or "").lower())


async def proof(ib: Any) -> bool:
    """One daily bar of SPX. A TWS whose login went to another computer still answers, but can't fetch this."""
    from ib_async import Index
    bars = await asyncio.wait_for(ib.reqHistoricalDataAsync(
        Index("SPX", "CBOE", "USD"), endDateTime="", durationStr="2 D", barSizeSetting="1 day", whatToShow="TRADES", useRTH=True), PROOF_S)
    return bool(bars)


def mine(ib: Any, accounts: frozenset[str]) -> bool:
    """This TWS shows one of the accounts in settings (any account while settings name none): a paper or another person's login doesn't."""
    there = set(ib.managedAccounts() or [])
    return bool(there & accounts if accounts else there)


async def logged_in(ib: Any, p: Place, client_id: int, timeout: float, accounts: frozenset[str] = frozenset()) -> bool:
    """Ask a TWS, on a connection of its own, whether it holds his IBKR login. Read-only, and always disconnected again."""
    bad: list[int] = []

    def note(_id: int, code: int, msg: str, *_: Any) -> None:
        if code in LOST or _taken(code, msg):
            bad.append(code)

    ib.errorEvent += note
    try:
        await ib.connectAsync(p.host, p.port, clientId=client_id, timeout=timeout, readonly=True)
        if not mine(ib, accounts):
            log.warning("TWS on %s is not logged in with an account from settings", p.name)
            return False
        await asyncio.sleep(SETTLE_S)
        if bad:
            return False
        return await proof(ib) and not bad
    except Exception as e:  # noqa: BLE001  any failure means: not this one now
        log.info("TWS on %s isn't ready: %s: %s", p.name, type(e).__name__, e)
        return False
    finally:
        try:
            ib.disconnect()
        except Exception:  # noqa: BLE001
            pass


@dataclass
class TwsStatus:
    host: str
    port: int
    client_id: int
    connected: bool = False
    mode: str = "unknown"  # live / paper / unknown (from the port)
    readonly: bool = True
    last_error: str | None = None
    last_error_code: int | None = None
    connected_at: str | None = None
    attempts: int = 0
    accounts: list[str] = field(default_factory=list)  # never sent to the page as raw IDs
    place: str | None = None  # which computer's TWS, when settings name more than one

    def public(self, aliases: dict[str, str] | None = None) -> dict:
        """Status for the API: account IDs are mapped to aliases, unknown ones hidden."""
        rev = {v: k for k, v in (aliases or {}).items()}
        return {
            "host": self.host, "port": self.port, "client_id": self.client_id,
            "connected": self.connected, "mode": self.mode, "readonly": self.readonly,
            "last_error": self.last_error, "last_error_code": self.last_error_code,
            "connected_at": self.connected_at, "attempts": self.attempts,
            "place": self.place,
            "accounts": sorted(rev.get(a, "other") for a in self.accounts),
        }


def _default_ib_factory() -> Any:
    from ib_async import IB  # optional dependency: pip install -e .[tws]
    return IB()


def too_old() -> str | None:
    """Why the installed ib_async can't be used, or None. An update of the hub's files alone doesn't update it."""
    from importlib.metadata import PackageNotFoundError, version
    try:
        v = version("ib_async")
    except PackageNotFoundError:
        return "ib_async is not installed on this computer, so the hub can't read TWS. In backend, run: pip install -e .[tws] -c constraints.txt, then restart the hub."
    if tuple(int(re.sub(r"\D.*", "", x) or 0) for x in v.split(".")[:2]) >= MIN_IB:
        return None
    return f"ib_async {v} on this computer is too old to tell a live price from an old one: the hub needs {MIN_IB[0]}.{MIN_IB[1]}. In backend, run: pip install -e .[tws] -c constraints.txt, then restart the hub."


class TwsService:
    """Owns the read-only IB connection. One per process."""

    def __init__(self, settings: dict, ib_factory: Callable[[], Any] = _default_ib_factory,
                 on_ok: Callable[[], None] | None = None, on_fail: Callable[[str], None] | None = None,
                 on_place: Callable[[Place | None], None] | None = None):
        t = settings.get("tws", {}) or {}
        self.places = places(settings)
        self._accounts = frozenset(str(a) for a in (settings.get("accounts") or {}).values() if a and a != "U0000000")
        self.status = TwsStatus(host="", port=0, client_id=int(t.get("read_client_id", 50)))
        self._on_place = on_place
        self._use(self.places[0])
        ask = self.status.client_id + 1          # the look at another TWS has an ID of its own, so it never blocks the real one
        self._ask_id = ask + 1 if ask == int(t.get("staging_client_id", 77)) else ask
        self._away_since: float | None = None    # out of touch with IBKR since (event loop time)
        self._leave: dict[str, float] = {}       # place name: not tried again before
        self._moving = False
        self._proving: asyncio.Task | None = None
        if self.status.client_id == int(t.get("staging_client_id", 77)):
            raise ValueError("tws.read_client_id must differ from tws.staging_client_id")
        self.timeout = float(t.get("connect_timeout_s", 8))
        self.backoff = [float(x) for x in t.get("reconnect_backoff_s", [2, 5, 15, 30, 60])]
        self._factory = ib_factory
        self._on_ok, self._on_fail = on_ok, on_fail
        self.ib: Any = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    # --- which TWS ----------------------------------------------------------
    @property
    def many(self) -> bool:
        return len(self.places) > 1

    def _use(self, p: Place) -> None:
        self.place = p
        s = self.status
        s.host, s.port, s.mode, s.place = p.host, p.port, p.mode, (p.name if len(self.places) > 1 else None)

    async def _ready(self, p: Place) -> bool:
        """A place other than the one in use: its port answers and its TWS holds the login."""
        now = asyncio.get_running_loop().time()
        if self._leave.get(p.name, 0) > now or not await reach(p):
            return False
        if await logged_in(self._factory(), p, self._ask_id, self.timeout, self._accounts):
            return True
        self._leave[p.name] = now + RETRY_PLACE_S
        return False

    async def _holds(self) -> bool:
        """The TWS the hub is connected to has his login now."""
        try:
            return mine(self.ib, self._accounts) and await proof(self.ib)
        except Exception:  # noqa: BLE001
            return False

    async def _settle(self, p: Place) -> bool:
        """Move to a place that has just shown it holds the login, and ask once more on the connection that stays."""
        if not await self._move(p):
            return False
        if not await self._holds():
            self._away_since = asyncio.get_running_loop().time()
            self._error(1100, "the login left while the hub was moving")
        return True

    async def _move(self, p: Place) -> bool:
        log.warning("TWS: moving from %s to %s", self.place.name, p.name)
        self._moving = True
        self.status.connected = False
        self._tell()             # staging places nothing until the new TWS has shown it holds the login
        try:
            if self.ib is not None:
                await let_go(self.ib)
        finally:
            self._moving = False
        self.status.connected = False
        self._away_since = None
        self._use(p)
        return await self.connect_once()

    async def _find(self) -> bool:
        """Not connected anywhere: the first place that holds the login. None does: the first that answers at all, which
        then waits there for its login, and says so."""
        for p in self.places:
            if await self._ready(p):
                return await self._settle(p)
        for p in self.places:
            if await reach(p) and await self._move(p):
                self._away_since = asyncio.get_running_loop().time()
                self._error(1100, "no proof of a login")
                self.status.last_error = f"TWS on {p.name} answers but isn't logged in to IBKR with your accounts. Log in there, or on another computer."
                return True
        self._use(self.places[0])
        names = " or ".join(p.name for p in self.places)
        self._error(502, "no TWS answered")
        self.status.last_error = f"No TWS answers on {names}. Log in to TWS on one of them."
        return False

    async def _better(self) -> None:
        """Connected: move to a better place that has opened, or, out of touch for a while, to any that holds the login."""
        now = asyncio.get_running_loop().time()
        if self.status.connected and self._away_since is None:
            tries = self.places[:self.places.index(self.place)]
        else:
            self._away_since = self._away_since or now
            if now - self._away_since < AWAY_S:
                return
            if await self._holds():      # it is back, and TWS didn't say so
                self._restored()
                return
            tries = [p for p in self.places if p != self.place]
        for p in tries:
            if await self._ready(p):
                await self._settle(p)
                return

    # --- connection ---------------------------------------------------------
    async def connect_once(self) -> bool:
        s = self.status
        s.attempts += 1
        if self.ib is None:
            self.ib = self._factory()
            self._wire(self.ib)
        try:
            await self.ib.connectAsync(s.host, s.port, clientId=s.client_id, timeout=self.timeout, readonly=True)
        except Exception as e:  # noqa: BLE001  connection failures are reported, not hidden (BUG-12)
            self._error(getattr(e, "code", None) or (502 if isinstance(e, (ConnectionError, OSError, TimeoutError)) else None), str(e))
            return False
        s.connected = True
        s.connected_at = clock.now_et().isoformat()
        try:  # live in session, frozen (last close) outside it: without this TWS sends stock options nothing off-hours
            self.ib.reqMarketDataType(2)
        except Exception:  # noqa: BLE001  the risk step sets it again before it asks
            pass
        s.last_error = s.last_error_code = None
        try:
            s.accounts = list(self.ib.managedAccounts() or [])
        except Exception as e:  # noqa: BLE001
            log.warning("managedAccounts failed: %s", e)
        if self._on_ok:
            self._on_ok()
        return True

    def _wire(self, ib: Any) -> None:
        ib.errorEvent += self._on_ib_error
        ib.disconnectedEvent += self._on_disconnect

    def _on_ib_error(self, req_id: int, code: int, msg: str, *_: Any) -> None:
        if code in (326, 502, 504, 1100, 2110):
            self._error(code, msg)
        elif code in RESTORED and self._is_connected():
            if not self.many:
                self._restored()
            elif (self._away_since is not None or not self.status.connected) and not (self._proving and not self._proving.done()):
                self._proving = asyncio.get_running_loop().create_task(self._prove())     # a farm says OK; is it his login?
        elif self.many and _taken(code, msg) and self._away_since is None:
            self._away_since = asyncio.get_event_loop().time()    # the login went to another computer: look there
            self._tell()

    async def _prove(self) -> None:
        """With two computers a data farm that says OK isn't enough: the login must be shown to be here."""
        if await self._holds() and self._is_connected() and not self._moving:
            self._restored()
            self._tell()

    def _restored(self) -> None:
        """TWS is back in touch with IBKR (1101/1102, 2104/2106/2158 farm OK)."""
        s = self.status
        self._away_since = None
        if s.last_error_code in (1100, 2110, 504) or not s.connected:
            s.connected = True
            s.last_error = s.last_error_code = None
            if self._on_ok:
                self._on_ok()

    def _on_disconnect(self) -> None:
        self.status.connected = False
        self._tell()
        if self._moving:
            return
        if not self.status.last_error:
            self._error(504, "disconnected")

    def _error(self, code: int | None, raw: str) -> None:
        s = self.status
        s.connected = False
        tmpl = IB_ERRORS.get(code or 0)
        s.last_error = tmpl.format(cid=s.client_id, host=s.host, port=s.port) if tmpl else (raw or "unknown TWS error")
        s.last_error_code = code
        log.warning("TWS: %s (%s)", s.last_error, raw)
        if self._on_fail:
            self._on_fail(s.last_error)
        self._tell()

    async def run(self) -> None:
        """Keep the connection up until stop(). Back-off between failed attempts."""
        fails = 0
        if self._factory is _default_ib_factory and (why := too_old()):
            self._error(None, why)
            return
        while not self._stop.is_set():
            if not (self.ib is not None and self._is_connected()):
                if await (self._find() if self.many else self.connect_once()):
                    fails = 0
                    self._tell()
                else:
                    wait = self.backoff[min(fails, len(self.backoff) - 1)]
                    fails += 1
                    try:
                        await asyncio.wait_for(self._stop.wait(), timeout=wait)
                    except asyncio.TimeoutError:
                        pass
                    continue
            elif self._on_ok and self.status.connected:
                self._on_ok()  # heartbeat; not while TWS reports IBKR's servers lost (1100/2110)
            if self.many:
                self._tell()          # the look at the other TWS can take half a minute
                await self._better()
                self._tell()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=30)
            except asyncio.TimeoutError:
                pass

    async def renew(self) -> None:
        """TWS looks connected but doesn't answer (BUG-115: the computer slept). Hang up: run() connects again within half a minute."""
        if self.ib is not None and self._is_connected() and not self._moving:
            log.warning("TWS stopped answering: connecting again")
            await let_go(self.ib)

    def _tell(self) -> None:
        """Say at once when the login is gone or in doubt: staging must not go by an old answer."""
        if self._on_place and self.many:
            try:
                self._on_place(self.place if self.status.connected and self._away_since is None else None)
            except Exception:  # noqa: BLE001  staging then goes by its own look
                log.exception("could not note which TWS is in use")

    def _is_connected(self) -> bool:
        try:
            return bool(self.ib.isConnected())
        except Exception:  # noqa: BLE001
            return False

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self.run())

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await self._task
        if self.ib is not None and self._is_connected():
            self.ib.disconnect()
        self.status.connected = False
