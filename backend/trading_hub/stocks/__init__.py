"""Stocks tab (C6): PV price-volume scan + Options Structurer, ported from PV (`pv_scanner_v2`).

Feature IDs: E5, G1-G9, G13, G16, K7, K10. Domain logic only (no HTTP; the router is api/stocks.py).
Look-only: no order code, and no TWS connection of its own (reads go through core/tws.py, client 50).
"""

from . import store as _store  # noqa: F401  registers the stocks:1 IV-history migration
