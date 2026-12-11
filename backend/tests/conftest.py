import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def hub_root(tmp_path, monkeypatch):
    """Each test gets its own root (settings + data/), so nothing is written into the repo."""
    shutil.copy(REPO / "settings.example.yaml", tmp_path / "settings.example.yaml")
    (tmp_path / "settings.local.yaml").write_text("tws:\n  autoconnect: false\nlegacy:\n  enabled: false\n")
    monkeypatch.setenv("TRADING_HUB_ROOT", str(tmp_path))
    from trading_hub import snapshot, state
    monkeypatch.setattr(snapshot, "BACKGROUND", False)
    state.reset()
    yield tmp_path
    state.reset()


@pytest.fixture(autouse=True)
def _no_network_stock_bars(monkeypatch):
    """C6 (from: pv tests/conftest.py): the Options Structurer's universe bar loader stays offline."""
    from trading_hub.stocks import options_pipeline
    monkeypatch.setattr(options_pipeline, "_bars_for", lambda tickers, settings, mode: {})
