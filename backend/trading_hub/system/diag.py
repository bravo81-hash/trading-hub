"""F13: "Test TWS connection". Plain checks in order, each with a plain-English result:
port reachable (a socket only, no client ID used), the hub's read-only session, then one SPX quote to show the market-data
type and whether the index subscription is there. Read-only: a quote request, never an order."""
from __future__ import annotations

import asyncio
import math
import socket

from trading_hub.core.lines import Lines

# IB error codes the old apps explained (FLY ib_live.py, OD recorder), in plain words
CODES = {
    326: "Client ID already in use: another app is connected with the same ID. Close it or change tws.read_client_id.",
    502: "Couldn't connect: TWS isn't running, or API connections are off (TWS → Global Configuration → API → Settings → Enable ActiveX and Socket Clients), or the port is wrong.",
    504: "Not connected to TWS.",
    1100: "TWS lost its connection to IBKR. It reconnects by itself; data stops until then.",
    2110: "TWS lost its connection to IBKR's servers. It reconnects by itself.",
    354: "No market-data subscription for this instrument (Account → Market Data Subscriptions in Client Portal).",
    10089: "This needs a market-data subscription; delayed data is shown if enabled.",
    10167: "Showing delayed data: no live subscription for this instrument.",
    10197: "No market data while another session (for example TWS on another PC or the mobile app) holds the live data.",
    200: "No security definition: IBKR doesn't recognise the contract.",
    162: "Historical data request refused (pacing, or no permission for this data).",
}
MDT = {1: "live", 2: "frozen (live after the close)", 3: "delayed", 4: "delayed frozen"}


def explain(code: int | None) -> str | None:
    return CODES.get(code) if code is not None else None


def port_open(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


async def _quote(ib, timeout: float = 8.0) -> dict:
    """One SPX quote, streamed and polled until a price arrives (a snapshot request could hang off-hours)."""
    from ib_async import Index  # optional dependency
    c = Index("SPX", "CBOE", "USD")
    await asyncio.wait_for(ib.qualifyContractsAsync(c), timeout)
    ib.reqMarketDataType(2)  # live in session, frozen (last close) otherwise
    with Lines(ib) as lines:
        t = lines.stream(c)
        px, waited = None, 0.0
        while px is None and waited < timeout:
            await asyncio.sleep(0.25)
            waited += 0.25
            px = next((x for x in (t.last, t.close, t.marketPrice()) if x is not None and not math.isnan(x) and x > 0), None)
    mdt = getattr(t, "marketDataType", None)
    return {"price": px, "market_data_type": MDT.get(mdt, "unknown") if mdt else None}


async def test(st) -> dict:
    t = st.settings.get("tws") or {}
    at = getattr(st.tws, "place", None)      # TWS on two computers: the one in use
    host, port = (at.host, at.port) if at else (str(t.get("host", "127.0.0.1")), int(t.get("port", 7496)))
    checks: list[dict] = []
    reach = await asyncio.to_thread(port_open, host, port)
    checks.append({"check": f"TWS listening on {at.name if at and st.tws.many else f'{host}:{port}'}", "ok": reach,
                   "detail": "port open" if reach else CODES[502]})
    s = st.tws.status if st.tws else None
    if s is None:
        checks.append({"check": "Hub's read-only session", "ok": False,
                       "detail": "not started (tws.autoconnect is off, or the hub is in demo mode)"})
    else:
        why = explain(s.last_error_code) or s.last_error
        checks.append({"check": f"Hub's read-only session (client {s.client_id}, {s.mode})", "ok": s.connected,
                       "detail": f"connected since {s.connected_at}" if s.connected else (why or "not connected yet")})
    if s is not None and s.connected and st.tws.ib is not None:
        try:
            q = await _quote(st.tws.ib)
            ok = q["price"] is not None
            checks.append({"check": "SPX quote (index subscription)", "ok": ok,
                           "detail": (f"{q['price']:,.2f}, {q['market_data_type'] or 'type not reported'}" if ok
                                      else "no price returned: check the CBOE index subscription")})
        except Exception as e:  # noqa: BLE001 - shown as the check's result
            code = getattr(e, "code", None)
            checks.append({"check": "SPX quote (index subscription)", "ok": False,
                           "detail": explain(code) or f"{type(e).__name__}: {e}"})
    else:
        checks.append({"check": "SPX quote (index subscription)", "ok": None, "detail": "not tried: no session"})
    return {"checks": checks, "ok": all(c["ok"] for c in checks),
            "status": s.public(st.settings.get("accounts")) if s else None}
