"""Order staging (J1). The ONLY package allowed to build or place orders.

Rules (docs/PROPOSALS.md, "Order staging"):
- Runs as its own process with its own TWS client ID (77) and a persistent session.
- transmit=False is hard-coded; there is no setting to change it.
- Staging is off unless settings `staging.enabled` is true.
- Tickets come only from Index ("Send candidate to Stage") and need an explicit confirm.

Ported from spx_fly_app in a later chunk.
"""
