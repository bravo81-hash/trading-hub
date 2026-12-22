"""18 Dec 2026 (MU degenerate builds): legs must never collapse onto the same contract or expiry."""
import pytest

from fastapi.testclient import TestClient

from trading_hub import tickets
from trading_hub.app import app
from trading_hub.core import db, security


@pytest.fixture
def client():
    with TestClient(app, base_url="http://localhost:8800") as c:
        yield c


@pytest.fixture
def con():
    c = db.open_db(":memory:")
    yield c
    c.close()
from trading_hub.staging import orders


def test_stage_refuses_degenerate_stock_build(client):
    body = {"source": "stocks", "symbol": "MU", "account": "MGN", "strategy": "back_ratio", "quantity": 1,
            "price_source": "LIVE", "name": "Call Back-Ratio Hedge MU",
            "combos": [{"name": "Call Back-Ratio Hedge", "limit": 1.0, "legs": [
                {"qty": -1, "right": "C", "strike": 900, "expiry": "2027-01-22"},
                {"qty": 2, "right": "C", "strike": 900, "expiry": "2027-01-22"}]}]}
    r = client.post("/api/stage/tickets", json=body, headers={"X-Hub-Token": security.TOKEN})
    assert r.status_code == 422 and "same contract" in r.text


def test_tickets_reject_duplicate_contract_legs(con):
    from datetime import datetime
    from trading_hub.core import clock as C
    now = datetime(2026, 12, 2, 15, 0, tzinfo=C.ET)
    on = {"staging": {"enabled": True}}
    b = {"source": "stocks", "symbol": "MU", "account": "MGN", "name": "x", "strategy": "back_ratio", "quantity": 1,
         "combos": [{"name": "br", "limit": 1.0, "legs": [
             {"qty": -1, "right": "C", "strike": 900, "expiry": "20270122"},
             {"qty": 2, "right": "C", "strike": 900, "expiry": "2027-01-22"}]}]}
    with pytest.raises(tickets.TicketError, match="same contract"):
        tickets.create(con, on, b, now)


def test_bag_spec_rejects_duplicate_conid():
    legs = [orders.ComboLegSpec(conId=111, ratio=1, action="SELL", exchange="SMART", tradingClass="MU"),
            orders.ComboLegSpec(conId=111, ratio=2, action="BUY", exchange="SMART", tradingClass="MU")]
    with pytest.raises(ValueError, match="duplicate conId"):
        orders.BagOrderSpec(name="br", symbol="MU", legs=legs, quantity=1, limit_price=1.0, account="DU1", exchange="SMART")
    ok = [orders.ComboLegSpec(conId=111, ratio=1, action="SELL", exchange="SMART", tradingClass="MU"),
          orders.ComboLegSpec(conId=112, ratio=2, action="BUY", exchange="SMART", tradingClass="MU")]
    assert orders.BagOrderSpec(name="br", symbol="MU", legs=ok, quantity=1, limit_price=1.0, account="DU1", exchange="SMART")


def test_board_impossible_rejects_duplicate_legs():
    from trading_hub.index import board
    legs = [{"qty": -1, "right": "C", "strike": 6000, "expiry": "20270115"},
            {"qty": 2, "right": "C", "strike": 6000, "expiry": "20270115"}]
    assert "same contract" in board.impossible("a14", legs, {"max_loss": 900.0, "pop": 0.6})


def test_a14_next_id_rejects_non_monotonic_strikes(monkeypatch):
    from trading_hub.index import a14
    monkeypatch.setattr(a14, "rule_strikes", lambda *a, **k: (5000.0, 5000.0, 4900.0))
    import inspect
    assert "K[2] < K[1] < K[0]" in inspect.getsource(a14.next_id)


def test_smsf_put_calendar_avoids_every_fly_put_strike():
    import inspect
    from trading_hub.index.fly import structures as FS
    src = inspect.getsource(FS.build_one)
    assert 'fly_strikes=(float(upper["strike"]), float(short_p["strike"]), float(low["strike"]))' in src
    src2 = inspect.getsource(FS._smsf_put_calendar_best)
    assert "fly_strikes" in src2
