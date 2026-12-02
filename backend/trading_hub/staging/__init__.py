"""Order staging (J1). The ONLY package allowed to build or place orders.

Rules (docs/PROPOSALS.md, "Order staging"):
- Runs as its own process (`python -m trading_hub.staging`) with its own TWS client ID (77) and a persistent
  session: TWS deletes a client's untransmitted orders when it disconnects, so the process stays connected.
- Orders are always built with transmit off (literal False); there is no setting to change it.
- Staging is off unless settings `staging.enabled` is true.
- Tickets come only from Index ("Send to Stage") and need the box ticked and the symbol typed (trading_hub.tickets).
- Nothing outside this package imports it (tests/test_no_order_code.py).

from: FLY orders.py and staging_session.py.
"""
