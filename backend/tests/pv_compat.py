"""Stand-in for PV's `config` module in the ported PV tests."""
from __future__ import annotations

from trading_hub.stocks import settings as _settings
from trading_hub.stocks.paths import parse_pasted  # noqa: F401


def load_settings(path=None) -> dict:
    """PV `config.load_settings()`: the Stocks defaults (a fresh copy, so tests can mutate it)."""
    return _settings.load({})
