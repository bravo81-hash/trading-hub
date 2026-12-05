"""TradingView webhook listener: one write-only route behind a secret; the hub only shows the notes."""
import json

from starlette.testclient import TestClient

from trading_hub import alerts
from trading_hub.alerts import receiver
from trading_hub.core.db import open_db

SECRET = "s" * 30


def _client(con, **kw):
    return TestClient(receiver.build_app(SECRET, con, **kw))


def test_secret_required_and_short_secret_refused():
    con = open_db(":memory:")
    try:
        receiver.build_app("short", con)
        raise AssertionError("short secret accepted")
    except ValueError:
        pass
    c = _client(con)
    assert c.post("/tv/wrong", content=b"hi").status_code == 404
    assert c.get(f"/tv/{SECRET}").status_code in (404, 405)
    assert c.get("/").status_code == 404
    assert alerts.recent(con) == []


def test_json_alert_is_stored_without_the_secret():
    con = open_db(":memory:")
    body = json.dumps({"ticker": "NVDA", "kind": "pv", "msg": "new long call", "secret": SECRET}).encode()
    r = _client(con).post(f"/tv/{SECRET}", content=body)
    assert r.status_code == 200
    (row,) = alerts.recent(con)
    assert row["ticker"] == "NVDA" and row["kind"] == "pv" and SECRET not in row["body"]


def test_plain_text_size_cap_and_rate_limit():
    con = open_db(":memory:")
    c = _client(con)
    assert c.post(f"/tv/{SECRET}", content=b"VIX/VIX3M crossed 0.90").status_code == 200
    assert alerts.recent(con)[0]["ticker"] is None
    assert c.post(f"/tv/{SECRET}", content=b"x" * (alerts.MAX_BODY + 1)).status_code == 413
    codes = [c.post(f"/tv/{SECRET}", content=b"x").status_code for _ in range(receiver.RATE_PER_MIN + 2)]
    assert 429 in codes


def test_tradingview_ip_allowlist():
    con = open_db(":memory:")
    c = _client(con, require_tv_ips=True)
    assert c.post(f"/tv/{SECRET}", content=b"x", headers={"x-forwarded-for": "1.2.3.4"}).status_code == 404
    assert c.post(f"/tv/{SECRET}", content=b"x", headers={"x-forwarded-for": "52.89.214.238"}).status_code == 200
