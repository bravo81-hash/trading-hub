import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def hub_root(tmp_path, monkeypatch):
    """Each test gets its own root (settings + data/), so nothing is written into the repo."""
    shutil.copy(REPO / "settings.example.yaml", tmp_path / "settings.example.yaml")
    (tmp_path / "settings.local.yaml").write_text("tws:\n  autoconnect: false\n")
    monkeypatch.setenv("TRADING_HUB_ROOT", str(tmp_path))
    from trading_hub import state
    state.reset()
    yield tmp_path
    state.reset()
