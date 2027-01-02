"""25 Dec 2026, from the review of Bhavik's old apps: HV7 and the Flyagonal say what they are (BUG-110, BUG-111), and the fall
from peak he types per account (B10). Synthetic numbers only."""
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from trading_hub import state
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.market import vix_readiness as vr
from trading_hub.review import scoreboard as SB
from trading_hub.review import signals
from trading_hub.review.store import Db
from trading_hub.risk import plans
from trading_hub.strategies import library
from trading_hub.tradeplan import rules

ID = "U1111111"


def test_hv7_is_one_expiry_and_no_signal():
    row = next(c for c in vr.CONDITIONS if c[0] == "hv7")
    assert row[1] == "note" and "No signal to enter" in row[3]          # neither an opportunity nor a caution
    size = vr.size_call([{"id": "hv7", "kind": "note", "active": True, "label": "x"}], {"stats": {"dd5": 5}, "range": "25-30"})
    assert size[0] == "Full size"
    assert "regime_exit" not in plans.CARDS["HV7"] and "HV7" not in rules.CALENDARS
    said = next(x for x in library.not_used() if x["name"] == "HV7")
    assert "two expiries" not in said["say"] + said["why"] and said["result"] == "lost"


def test_the_hubs_fly_and_call_diagonal_is_the_allantis_card():
    x = signals.index_exits("fly", "SPX", 60)
    assert x == {"card": "Allantis", "tp": 7, "stop": -10, "time_dte": 2, "max_days": 45, "exit_term": 0.95}
    assert rules.FAMILY == signals.INDEX_CARDS
    # a trade he names Flyagonal himself keeps its own card
    assert plans.card_for({"strategy": "Flyagonal", "underlying": "SPX", "entry_dte": 9})["stop"] == -15


def test_a_followed_fly_idea_ends_on_day_45():
    sig = {"day": "2026-10-01", "first_exp": "20261220", "legs": [{"qty": 1, "right": "P", "strike": 6000}], "entry": {"dte": 80, "max_loss": 1000.0}, "exits": signals.index_exits("fly", "SPX", 80)}
    fired = lambda d: signals.exit_reason(sig, pnl_mid=10.0, day=d, spot=6500.0, term=0.85)  # noqa: E731
    assert fired(date(2026, 11, 14)) is None and fired(date(2026, 11, 15)) == "day 45 in the trade"


# ------------------------------------------------------------------ the fall from peak he types
def _hub(monkeypatch, days=("2026-11-20", "2026-11-27"), navs=(100000.0, 88000.0)):
    st = state.get()
    st.settings["accounts"] = {"MGN": ID}
    Db(st.con, st.lock).write("INSERT OR REPLACE INTO account_daily (date, account, nav, ibkr_daily, currency, source, updated) VALUES (?,?,?,?,?,?,?)",
                              [(d, ID, n, None, "AUD", "test", "x") for d, n in zip(days, navs, strict=True)], many=True)
    monkeypatch.setattr(clock, "us_date", lambda *_a, **_k: date(2026, 11, 30))
    return TestClient(app, base_url="http://localhost:8800")


def _set(c, value, key="fall@MGN"):
    return c.post("/api/risk/limits", json={"key": key, "value": value}, headers={"X-Hub-Token": security.TOKEN})


def test_the_level_is_off_until_he_types_one_then_warns(monkeypatch):
    c = _hub(monkeypatch)
    a = c.get("/api/review/fall").json()["accounts"]["MGN"]
    assert a["state"] == "off" and a["level"] is None and a["now"] == pytest.approx(-12.0) and a["asof"] == "2026-11-27"
    assert _set(c, 10).status_code == 200
    a = c.get("/api/review/fall").json()["accounts"]["MGN"]
    assert a["state"] == "over" and a["level"] == 10
    # looser waits for the next US session, so it can't be moved away in the moment it is passed
    assert _set(c, 25).status_code == 200
    a = c.get("/api/review/fall").json()["accounts"]["MGN"]
    assert a["level"] == 10 and a["state"] == "over" and a["pending"]["new"] == 25
    r = c.get("/api/review/scoreboard").json()
    assert r["scoreboard"]["fall"]["MGN"]["level"] == 10 and ID not in json.dumps(r)
    assert _set(c, 0).status_code == 400 and _set(c, 10, "fall@NOPE").status_code == 400
    assert c.post("/api/risk/limits", json={"key": "fall@MGN", "value": 5}).status_code in (401, 403)


def test_missing_and_old_values_are_never_inside():
    dd = SB.drawdown({"accounts": [{"id": "MGN", "label": "MGN"}], "weeks": [{"week": "2026-11-02", "acct": {"MGN": {"pct": -4.0}}}]})
    cfg = {"values": {"fall": {"MGN": 10.0}}, "pending": []}
    state_ = lambda asof, now="2026-12-24": SB.fall_lines(dd, cfg, asof, date.fromisoformat(now))["MGN"]["state"]  # noqa: E731
    assert state_({"MGN": "2026-12-23"}) == "ok"
    assert state_({"MGN": "2026-11-06"}) == "unknown" and state_({}) == "unknown"


def test_no_history_says_so():
    r = TestClient(app, base_url="http://localhost:8800").get("/api/review/fall").json()
    assert r["status"] == "missing" and r["accounts"] == {}


def test_the_demo_scoreboard_carries_no_level():
    r = TestClient(app, base_url="http://localhost:8800").get("/api/review/scoreboard?demo=true").json()
    assert "fall" not in r["scoreboard"]
