"""Is the cash behind a cash-secured put there? (23 Dec 2026, second review, brief 6.) All balances here are made up."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.risk import inputs
from trading_hub.stocks import cash

client = TestClient(app, base_url="http://localhost:8800")
H = {"X-Hub-Token": security.TOKEN}
NOW = datetime(2026, 12, 14, 15, 5, tzinfo=clock.ET)


def book(smsf=None, mgn=None, cur="AUD", rate=1.5, **kw):
    m = lambda x: {"available": x, "currency": cur, "rate": rate}  # noqa: E731
    return {"margins": {"SMSF": m(smsf), "MGN": m(mgn)}, "as_of": "2026-12-14T15:00:00-05:00", **kw}


def test_available_funds_are_compared_in_us_dollars():
    ok = cash.behind_put(book(smsf=15_000), "SMSF", 100.0)              # A$15,000 at 1.5 = US$10,000: exactly enough
    assert ok["level"] == "ok" and "$10,000 buys the shares" in ok["text"] and "margin" not in ok["text"]
    assert cash.behind_put(book(smsf=14_999), "SMSF", 100.0)["level"] == "short"
    assert cash.behind_put(book(smsf=15_000), "SMSF", 100.0, lots=2)["level"] == "short"
    assert cash.behind_put(book(smsf=10_000, cur="USD", rate=None), "SMSF", 100.0)["level"] == "ok"


@pytest.mark.parametrize("b,why", [(None, "no Available Funds"), (book(), "no Available Funds"), (book(smsf=1e6, rate=None), "no AUD rate"),
                                   (book(smsf=1e6, demo=True), "demo book")])
def test_a_missing_figure_is_not_checked_never_enough(b, why):
    out = cash.behind_put(b, "SMSF", 100.0)
    assert out["level"] == "unknown" and "Cash not checked" in out["text"] and why in out["text"]


def test_mgn_is_told_it_is_on_margin():
    assert "sold on margin, not secured by cash" in cash.behind_put(book(mgn=1e6), "MGN", 100.0)["text"]


def test_the_card_shows_both_accounts_and_the_smsf_verdict():
    def card():
        return {"key": "csp", "smsf": "Check", "legs": [{"qty": -1, "right": "P", "strike": 100.0}]}
    a, b, c, other = card(), card(), card(), {"key": "bull_put", "smsf": "Allowed", "legs": [{"strike": 1}]}
    cash.on_cards(book(smsf=15_000, mgn=1), [a, other, None])
    cash.on_cards(book(smsf=1), [b])
    cash.on_cards(None, [c])
    assert [x["smsf"] for x in (a, b, c)] == ["Allowed", "Blocked", "Check"] and a["cash"]["MGN"]["level"] == "short"
    assert "cash" not in other and other["smsf"] == "Allowed"


def put(account="SMSF", quantity=1, name="Cash-secured put", **kw):
    return {"source": "stocks", "symbol": "NVDA", "account": account, "name": name, "strategy": "csp", "quantity": quantity,
            "combos": [{"name": name, "limit": -1.0, "legs": [{"qty": -1, "right": "P", "strike": 100.0, "expiry": "20270115"}]}], **kw}


@pytest.fixture
def quoted(monkeypatch):
    from trading_hub import ticket_prices
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or NOW))
    monkeypatch.setattr(ticket_prices, "look_up", lambda st, body: {"ok": True, "source": "tws", "ts": "2026-12-14T15:00:00-05:00", "text": "TWS", "legs": [], "weak": []})
    state.get().settings.setdefault("staging", {})["enabled"] = True


@pytest.mark.parametrize("body,blocked", [
    (put(), False), (put(quantity=2), True), (put("MGN", 2), False),
    (put(quantity=2, strategy="", name="x"), True),                    # what the request calls it doesn't matter
    (put(quantity=2, closing=True), False),
])
def test_an_smsf_put_the_cash_cannot_cover_is_refused_here_not_at_ibkr(monkeypatch, quoted, body, blocked):
    monkeypatch.setattr(inputs, "current", lambda st: book(smsf=15_000, mgn=15_000))
    c = client.post("/api/stage/check", json=body, headers=H).json()
    r = client.post("/api/stage/tickets", json=body, headers=H)
    if blocked:
        assert r.status_code == 422 and "not enough" in r.text and "not enough" in c["block"]
    else:
        assert "not enough" not in r.text and "not enough" not in str(c["block"])
    assert (c["cash"] is None) == bool(body.get("closing"))
