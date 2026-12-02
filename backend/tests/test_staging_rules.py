"""Staging rules (docs/PROPOSALS.md): transmit=False hard-coded, no setting for it, off by default."""
from pathlib import Path

import pytest
import yaml

from order_guard import reads_transmit_setting, staging_problems

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "backend" / "trading_hub"
STAGING = PKG / "staging"


def test_staging_files_only_ever_set_transmit_false():
    hits = []
    for p in STAGING.rglob("*.py"):
        hits += staging_problems(p.read_text(encoding="utf-8"), str(p.relative_to(PKG)))
    assert not hits, "\n".join(hits)


def test_no_code_reads_a_transmit_setting():
    hits = []
    for p in PKG.rglob("*.py"):
        hits += reads_transmit_setting(p.read_text(encoding="utf-8"), str(p.relative_to(PKG)))
    assert not hits, "\n".join(hits)


def test_no_transmit_key_in_settings_example():
    text = (ROOT / "settings.example.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)

    def keys(d):
        for k, v in d.items():
            yield str(k).lower()
            if isinstance(v, dict):
                yield from keys(v)

    assert "transmit" not in set(keys(data))


def test_staging_off_by_default():
    data = yaml.safe_load((ROOT / "settings.example.yaml").read_text(encoding="utf-8"))
    assert data["staging"]["enabled"] is False


@pytest.mark.parametrize("src", [
    "Order(action='SELL', transmit=True)",
    "Order(transmit=cfg['x'])",
    "o.transmit = True",
    "o.transmit = settings.transmit",
    "setattr(o, 'transmit', True)",
    "setattr(o, name, True)",
    "Order(action='SELL', totalQuantity=1)",
    "LimitOrder('SELL', 1, 1.85)",
    "MarketOrder('BUY', 1)",
    "StopOrder('SELL', 1, 2100)",
    "StopLimitOrder('SELL', 1, 2100, 2099)",
    "from ib_async import Order as O\nO(action='SELL')",
    "import ib_async\nib_async.Order(action='SELL')",
    "LimitOrder('SELL', 1, 1.85, **extra)",
    "ib.bracketOrder('BUY', 1, 10, 11, 9)",
])
def test_staging_guard_catches(src):
    assert staging_problems(src), src


@pytest.mark.parametrize("src", [
    "Order(action='SELL', transmit=False)",
    "o.transmit = False",
    "LimitOrder('SELL', 1, 1.85, transmit=False)",
    "from ib_async import Order as O\nO(action='SELL', transmit=False)",
])
def test_staging_guard_allows(src):
    assert staging_problems(src) == [], src


def test_transmit_setting_read_is_caught():
    assert reads_transmit_setting("x = settings['staging']['transmit']")
