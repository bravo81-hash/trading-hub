from fastapi.testclient import TestClient

from trading_hub.app import app

client = TestClient(app, base_url="http://localhost:8800")


def test_health():
    assert client.get("/api/health").json() == {"ok": True, "app": "trading-hub"}


def test_shell_defaults():
    body = client.get("/api/shell").json()
    assert body["tabs"][:2] == ["session", "positions"]
    assert body["landing"] in ("desk", "session")
    assert body["account"] == "MGN"
    assert body["staging_enabled"] is False  # off until cutover


def test_not_configured_with_placeholder_accounts():
    assert client.get("/api/shell").json()["configured"] is False
