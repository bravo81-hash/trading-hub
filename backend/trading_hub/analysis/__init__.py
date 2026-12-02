"""Offline diagnostics, run from the command line (B7, B8). Not in the UI.

    python -m trading_hub.analysis perf <ONE Summary/Detail CSVs...>
    python -m trading_hub.analysis statement <IBKR Activity Statement CSVs...>
    python -m trading_hub.analysis attribute --detail <ONE Detail CSV> <statements...>

ONE's trade P&L is its own model value, and IBKR's statements are the record
(IBKR is the source of truth). These tools compare the two; they never replace
the broker's figures. Results use account aliases, never account IDs.
"""
