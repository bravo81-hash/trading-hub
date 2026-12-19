"""Phone companion sync (19 Dec 2026).

The hub on the trading PC builds a compact, phone-shaped copy of what it knows (payload.py), encrypts it with a key
only the PC and the paired phone hold (crypt.py) and pushes it to a private GitHub repository (github.py). The phone
app (frontend/phone/) reads it from there when the PC is off. Notes, watch-list adds and trade flags written on the
phone go the other way, into an inbox the hub imports on its next cycle (service.py). Read-only: nothing here can
reach an order path, and the phone can never ask the hub to trade.
"""
