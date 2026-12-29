import copy
import shutil
import sys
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


# What the hub remembers between calls, in module globals. A test must not read what the one before it left (23 Dec 2026):
# phone's _READY goes by the connection's id(), which Python hands out again, so a new database could skip its tables.
CACHES = {"trading_hub.review.signals_loop": {"_seen": {}, "_failing": set()}, "trading_hub.review.service": {"_J_CACHE": {}},
          "trading_hub.api.index": {"_PICK": {}}, "trading_hub.desk.book": {"_POS": {"at": 0.0, "data": None}},
          "trading_hub.stocks.service": {"_CHARTS": {"key": None, "rows": None}}, "trading_hub.stocks.exits": {"_PEERS": {"res": None, "peers": None}},
          "trading_hub.index.service": {"_CACHE": {}}, "trading_hub.index.calendars": {"_FRAME": {}, "_CACHE": {}},
          "trading_hub.market.chain": {"_QUAL": {}, "_QUOTES": {}}, "trading_hub.positions.settlement": {"_provisional": {}},
          "trading_hub.phone.service": {"_READY": set(), "_SLOW": {"at": 0.0, "raw": {}}}}


@pytest.fixture(autouse=True)
def _fresh_caches(hub_root):
    for module, names in CACHES.items():
        if module in sys.modules:
            for name, empty in names.items():
                box = getattr(sys.modules[module], name)
                box.clear()
                box.update(copy.deepcopy(empty))


@pytest.fixture(autouse=True)
def _import_files_in_tmp(tmp_path, monkeypatch):
    """The automatic ONE import files never go to the real Downloads folder."""
    from trading_hub.positions import import_store
    monkeypatch.setattr(import_store, "DEFAULT_DIR", str(tmp_path / "ONE imports"))


@pytest.fixture(autouse=True)
def _no_real_keyring(monkeypatch):
    """The computer's own keyring holds his real token and keys (BUG-196): a test neither reads nor writes it. One that
    needs a keyring puts a made-up one in its place."""
    monkeypatch.setitem(sys.modules, "keyring", None)


@pytest.fixture(autouse=True)
def _no_leaders_download(monkeypatch):
    """The app's update loop ranks 1,200 stocks from Yahoo when nothing is saved: never in a test."""
    from datetime import UTC, datetime

    from trading_hub.system import update
    monkeypatch.setitem(update._leaders_try, "at", datetime.now(UTC))


@pytest.fixture
def calendars_on(hub_root):
    """SPX/RUT calendars un-paused (index.pause_calendars is on by default, and a paused family is left out of every
    new-trade screen, scan and chain fetch)."""
    from trading_hub import state
    state.get().settings.setdefault("index", {})["pause_calendars"] = False


@pytest.fixture(autouse=True)
def _no_network_stock_bars(monkeypatch):
    """C6 (from: pv tests/conftest.py): the Options Structurer's universe bar loader stays offline."""
    from trading_hub.stocks import options_pipeline
    monkeypatch.setattr(options_pipeline, "_bars_for", lambda tickers, settings, mode: {})


@pytest.fixture(autouse=True)
def _no_internet(monkeypatch):
    """Tests never reach the internet (19 Dec audit: background heads-up refreshes fetched SSGA, TradingView and Yahoo
    from CI). A test that needs a web source passes its own fake getter."""
    import requests.adapters

    real = requests.adapters.HTTPAdapter.send

    def send(self, req, *a, **k):
        host = (req.url.split("/")[2] if "://" in req.url else req.url).split(":")[0]
        if host not in ("localhost", "127.0.0.1", "testserver"):
            raise requests.exceptions.ConnectionError(f"internet is off in tests: {req.url[:80]}")
        return real(self, req, *a, **k)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    try:      # yfinance talks through curl_cffi, not requests: six calls to Yahoo got out of the suite (23 Dec 2026)
        import curl_cffi.requests as curl
    except ImportError:
        pass
    else:
        def off(self, method, url, *a, **k):
            raise curl.exceptions.ConnectionError(f"internet is off in tests: {str(url)[:80]}")
        monkeypatch.setattr(curl.Session, "request", off)
    # GET /api/desk/heads starts a background refresh thread; in tests it outlived the test and wrote to the store
    # while the next fixture closed it (segfault in CI). Tests of heads.refresh call it directly.
    from trading_hub.api import desk
    monkeypatch.setattr(desk, "_refresh_bg", lambda: None)
