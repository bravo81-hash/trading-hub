"""Market tab (C4): regime, big-move signals, VIX conditions and readiness, Market sub-tabs D4a-f,
economic calendar, seasonality, term structure, surface recorder, skew and expected moves.

Domain logic only (no HTTP): routes live in trading_hub.api.market. Data comes in through
trading_hub.sources (K4-K6, K8) and the read-only TWS service, and is kept in the tables
registered by market.store. Old-app ports carry a `# from: <app> <file>:<line>` comment.
"""
