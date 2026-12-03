"""The one read-only TWS connection (K1, PROPOSALS decision 3B).

Every view reads through this service on `tws.read_client_id` (50). It always connects
with `readonly=True`; order code lives only in staging/ on client 77.

- Fixed client IDs, no random fallback (BUG-9: FLY's fallback 42 clashed with OD's 42).
- Port comes from settings; the status says live (7496) or paper (7497) so the top bar
  can always show which (BUG-10).
- Reconnects with back-off. A clash (IB error 326, client ID in use) is reported in
  plain English instead of silently trying another ID.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from trading_hub.core import clock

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


def port_mode(port: int | None) -> str:
    if port in LIVE_PORTS:
        return "live"
    if port in PAPER_PORTS:
        return "paper"
    return "unknown"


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

    def public(self, aliases: dict[str, str] | None = None) -> dict:
        """Status for the API: account IDs are mapped to aliases, unknown ones hidden."""
        rev = {v: k for k, v in (aliases or {}).items()}
        return {
            "host": self.host, "port": self.port, "client_id": self.client_id,
            "connected": self.connected, "mode": self.mode, "readonly": self.readonly,
            "last_error": self.last_error, "last_error_code": self.last_error_code,
            "connected_at": self.connected_at, "attempts": self.attempts,
            "accounts": sorted(rev.get(a, "other") for a in self.accounts),
        }


def _default_ib_factory() -> Any:
    from ib_async import IB  # optional dependency: pip install -e .[tws]
    return IB()


class TwsService:
    """Owns the read-only IB connection. One per process."""

    def __init__(self, settings: dict, ib_factory: Callable[[], Any] = _default_ib_factory,
                 on_ok: Callable[[], None] | None = None, on_fail: Callable[[str], None] | None = None):
        t = settings.get("tws", {}) or {}
        self.status = TwsStatus(
            host=str(t.get("host", "127.0.0.1")),
            port=int(t.get("port", 7496)),
            client_id=int(t.get("read_client_id", 50)),
        )
        self.status.mode = port_mode(self.status.port)
        if self.status.client_id == int(t.get("staging_client_id", 77)):
            raise ValueError("tws.read_client_id must differ from tws.staging_client_id")
        self.timeout = float(t.get("connect_timeout_s", 8))
        self.backoff = [float(x) for x in t.get("reconnect_backoff_s", [2, 5, 15, 30, 60])]
        self._factory = ib_factory
        self._on_ok, self._on_fail = on_ok, on_fail
        self.ib: Any = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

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
            self._restored()

    def _restored(self) -> None:
        """TWS is back in touch with IBKR (1101/1102, 2104/2106/2158 farm OK)."""
        s = self.status
        if s.last_error_code in (1100, 2110, 504) or not s.connected:
            s.connected = True
            s.last_error = s.last_error_code = None
            if self._on_ok:
                self._on_ok()

    def _on_disconnect(self) -> None:
        self.status.connected = False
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

    async def run(self) -> None:
        """Keep the connection up until stop(). Back-off between failed attempts."""
        fails = 0
        while not self._stop.is_set():
            if not (self.ib is not None and self._is_connected()):
                if await self.connect_once():
                    fails = 0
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
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=30)
            except asyncio.TimeoutError:
                pass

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
