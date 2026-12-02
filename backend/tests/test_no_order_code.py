"""Only trading_hub/staging/ may build or place orders; every other TWS connection is read-only."""
from pathlib import Path

import pytest

from order_guard import outside_staging_problems

PKG = Path(__file__).resolve().parents[1] / "trading_hub"
STAGING = PKG / "staging"


def _files_outside_staging():
    return [p for p in PKG.rglob("*.py") if STAGING not in p.parents]


def test_package_has_no_order_code_outside_staging():
    hits = []
    for p in _files_outside_staging():
        hits += outside_staging_problems(p.read_text(encoding="utf-8"), str(p.relative_to(PKG)))
    assert not hits, "\n".join(hits)


# The guard itself must catch these (review on PR #1).
BYPASSES = [
    "ib.placeOrder(c, o)",
    "ib.modifyOrder(o)",
    "ib.reqGlobalCancel()",
    "ib.whatIfOrder(c, o)",
    "from ib_async import Order as O\nO(action='BUY')",
    "from ib_insync import LimitOrder",
    "from ib_async import *",
    "import ib_async\nib_async.Order()",
    "getattr(ib, 'place' + 'Order')(c, o)",
    "getattr(ib, 'placeOrder')(c, o)",
    "f = ib.placeOrder",
    "o.transmit = False",
    "ib.connect('127.0.0.1', 7496, 50)",
    "ib.connect('127.0.0.1', 7496, clientId=50)",
    "ib.connect(host, clientId=int(cfg.get('id')), readonly=x)",
    "ib.connect(host, readonly=True if live else False)",
    "ib.connect(**kw, readonly=True)",
    "await ib.connectAsync('127.0.0.1', 7496, 50)",
    "from trading_hub.staging import tickets",
    "from trading_hub import staging",
    "import trading_hub.staging.orders",
    "from ..staging import orders",
    "import importlib\nimportlib.import_module('trading_hub.staging')",
]


@pytest.mark.parametrize("src", BYPASSES)
def test_guard_catches(src):
    assert outside_staging_problems(src), src


CLEAN = [
    "ib.connect('127.0.0.1', 7496, clientId=50, readonly=True)",
    "ib.connect(host, clientId=int(cfg.get('id')), readonly=True)",
    "import sqlite3\ncon = sqlite3.connect('x.db')",
    "trades = ib.openTrades()\norders = ib.reqOpenOrders()",
    '"""Docstring mentioning placeOrder is fine."""\nx = 1',
    'def f():\n    """Never calls placeOrder."""\n    return 1',
    "# ib.placeOrder in a comment is fine\nx = 1",
    "label = 'Orders & alerts to have in TWS'",
    "getattr(obj, 'name', None)",
]


@pytest.mark.parametrize("src", CLEAN)
def test_guard_allows(src):
    assert outside_staging_problems(src) == [], src
