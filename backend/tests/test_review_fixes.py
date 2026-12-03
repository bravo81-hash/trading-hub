"""PR #12 review fixes: scoreboard weekly P&L via C2's grid (aliases, flows), NAV lookup by currency, empty OptionStrat import,
and aware-vs-naive ticket times. Account IDs here are fake placeholders."""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import security
from trading_hub.review import positions, scoreboard, trades
from trading_hub.review.store import Db

ID = "U9990001"      # fake IBKR account ID
ID2 = "U9990002"
SETTINGS = {"accounts": {"MGN": ID}, "positions": {"one_accounts": {"MGN GROUP": "MGN"}}}
H = {"X-Hub-Token": security.TOKEN}


def _nav(db, rows):
    db.write("INSERT OR REPLACE INTO account_daily (date, account, nav, ibkr_daily, currency, source, updated) VALUES (?,?,?,?,?,?,?)",
             [(d, a, n, None, cur, "test", "2026-12-01T00:00:00+00:00") for d, a, n, cur in rows], many=True)


# ------------------------------------------------------------------ item 2: scoreboard weekly P&L
def test_weekly_from_db_uses_aliases_and_takes_flows_out():
    db = Db.memory()
    _nav(db, [("2026-11-20", ID, 100000.0, "USD"), ("2026-11-27", ID, 90000.0, "USD"), ("2026-11-20", ID2, 50000.0, "USD"), ("2026-11-27", ID2, 55000.0, "USD")])
    st = {"accounts": {"MGN": ID}, "pnl": {"cash_flows": [{"date": "2026-11-27", "account": "MGN", "amount": -10000}]}}
    W = scoreboard.weekly_from_db(db, st)
    labels = [a["label"] for a in W["accounts"]]
    assert sorted(labels) == ["Account 1", "MGN"] and ID not in str(W) and ID2 not in str(W)
    wk = W["weeks"][0]["acct"]
    assert wk["MGN"]["pct"] == pytest.approx(0.0)           # a $10,000 withdrawal is not a 10% loss
    assert wk["Account 1"]["pct"] == pytest.approx(10.0)
    assert scoreboard.drawdown(W)["MGN"] == {"now": 0.0, "worst": 0.0, "series": [{"d": "2026-11-23", "v": 0.0}], "weeks": 1}
    # the same history without the withdrawal is a real 10% fall
    assert scoreboard.drawdown(scoreboard.weekly_from_db(db, {"accounts": {"MGN": ID}}))["MGN"]["worst"] == pytest.approx(-10.0)


def test_weekly_from_db_stored_cash_flows_count_too():
    db = Db.memory()
    _nav(db, [("2026-11-20", ID, 100000.0, "USD"), ("2026-11-27", ID, 110000.0, "USD")])
    db.write("INSERT INTO cash_flows (id, date, account, amount, kind) VALUES (?,?,?,?,?)", ("f1", "2026-11-27", ID, 10000.0, "deposit"))
    assert scoreboard.weekly_from_db(db, {"accounts": {"MGN": ID}})["weeks"][0]["acct"]["MGN"]["pct"] == pytest.approx(0.0)


def test_weekly_from_db_missing_without_history():
    assert scoreboard.weekly_from_db(Db.memory(), SETTINGS) is None


def test_scoreboard_api_never_returns_raw_account_ids():
    st = state.get()
    st.settings["accounts"] = {"MGN": ID}
    st.settings["pnl"] = {"cash_flows": [{"date": "2026-11-27", "account": "MGN", "amount": -10000}]}
    db = Db(st.con, st.lock)
    _nav(db, [("2026-11-20", ID, 100000.0, "USD"), ("2026-11-27", ID, 90000.0, "USD"), ("2026-11-20", ID2, 50000.0, "AUD"), ("2026-11-27", ID2, 51000.0, "AUD")])
    r = TestClient(app, base_url="http://localhost:8800").get("/api/review/scoreboard")
    assert r.status_code == 200
    assert ID not in r.text and ID2 not in r.text and "U99900" not in r.text
    dd = r.json()["scoreboard"]["drawdown"]
    assert set(dd) == {"MGN", "Account 1"}
    assert dd["MGN"]["worst"] == pytest.approx(0.0)         # flows do not distort the drawdown
    assert r.json()["source"]["nav"] == "account_daily"


# ------------------------------------------------------------------ item 3: NAV lookup
def test_nav_usd_needs_no_fx_rows():
    db = Db.memory()
    _nav(db, [("2026-11-20", ID, 250000.0, "USD")])
    assert not db.query("SELECT * FROM fx_daily")
    f = positions.nav_lookup(db, SETTINGS)
    assert f("MGN", "2026-11-20") == 250000.0
    assert f("MGN", "2026-12-02") == 250000.0               # last reading on or before the day
    assert f("MGN", "2026-11-19") is None                   # nothing yet on that day


def test_nav_alias_and_one_group_map_to_the_ibkr_id():
    db = Db.memory()
    _nav(db, [("2026-11-20", ID, 100.0, "USD"), ("2026-11-20", ID2, 999.0, "USD")])
    f = positions.nav_lookup(db, SETTINGS)
    assert f("MGN", "2026-11-20") == 100.0
    assert f("MGN GROUP", "2026-11-20") == 100.0            # ONE group name -> alias -> ID
    assert f(ID, "2026-11-20") is None                      # a raw ID is not a journal key
    assert f("SMSF", "2026-11-20") is None                  # not configured: missing, not another account's NAV
    assert positions.nav_ids({"accounts": {"X": "U0000000"}}) == {}   # placeholder ID is not an account


def test_nav_aud_uses_the_fx_close_on_or_before_never_a_later_one():
    db = Db.memory()
    _nav(db, [("2026-11-20", ID, 100000.0, "AUD")])
    db.write("CREATE TABLE IF NOT EXISTS fx_daily (date TEXT, pair TEXT, close REAL, PRIMARY KEY (date, pair))")
    db.write("INSERT INTO fx_daily VALUES ('2026-11-25', 'AUDUSD', 0.70)")   # AFTER the NAV reading: must not be used
    f = positions.nav_lookup(db, SETTINGS)
    assert f("MGN", "2026-11-20") is None and f("MGN", "2026-12-02") is None
    db.write("INSERT INTO fx_daily VALUES ('2026-11-18', 'AUDUSD', 0.65)")
    db.write("INSERT INTO fx_daily VALUES ('2026-11-19', 'AUDUSD', 0.66)")
    f = positions.nav_lookup(db, SETTINGS)
    assert f("MGN", "2026-11-20") == pytest.approx(66000.0)   # the 19th, the last close on or before the reading
    assert f("MGN", "2026-12-02") == pytest.approx(66000.0)


def test_nav_aud_without_any_fx_is_missing_unless_asking_about_today_with_a_live_rate():
    now = dt.datetime(2026, 12, 2, 20, 0, tzinfo=dt.timezone.utc)   # Wed 2 Dec in the US
    db = Db.memory()
    _nav(db, [("2026-12-01", ID, 100000.0, "AUD")])
    assert positions.nav_lookup(db, SETTINGS)("MGN", "2026-12-02") is None
    live = positions.nav_lookup(db, SETTINGS, live_usd_per_aud=0.64, now=now)
    assert live("MGN", "2026-12-02") == pytest.approx(64000.0)
    assert live("MGN", "2026-11-30") is None                          # a live rate says nothing about an old date
    assert live("MGN", "2026-12-01") is None


def test_nav_unknown_currency_is_missing():
    db = Db.memory()
    _nav(db, [("2026-11-20", ID, 100.0, "EUR")])
    assert positions.nav_lookup(db, SETTINGS)("MGN", "2026-11-20") is None


# ------------------------------------------------------------------ item 4: Codex P2 notes
def test_empty_optionstrat_import_keeps_existing_history():
    db = Db.memory()
    rows = [["h"] + [None] * 18, ["Name"] + [None] * 18, ["SPX TE May", 0.05, 150.0, dt.datetime(2026, 3, 2, 6, 30), dt.datetime(2026, 3, 9, 6, 30)] + [None] * 13 + ["TE"]]
    assert trades.import_optionstrat(db, trades.parse_optionstrat_rows(rows), "good.xlsx")["rows"] == 1
    with pytest.raises(ValueError):
        trades.import_optionstrat(db, [], "empty.xlsx")
    assert len(trades.stored_optionstrat(db)) == 1


def test_empty_optionstrat_import_via_api_is_refused_and_keeps_history():
    c = TestClient(app, base_url="http://localhost:8800")
    sheet = [["h"] + [None] * 18, ["Name"] + [None] * 18,
             ["SPX TE May", 0.05, 150.0, "2026-03-02T06:30:00", "2026-03-09T06:30:00"] + [None] * 13 + ["TE"]]
    assert c.post("/api/review/optionstrat/import", json={"rows": sheet}, headers=H).json()["rows"] == 1
    r = c.post("/api/review/optionstrat/import", json={"rows": sheet[:2]}, headers=H)
    assert r.status_code == 400 and "nothing was changed" in r.json()["detail"]
    assert len(trades.stored_optionstrat(Db(state.get().con, state.get().lock))) == 1


def test_ticket_times_aware_and_naive_compare():
    entry = dt.datetime(2026, 12, 3, 6, 40)                     # ONE: naive Sydney local
    dec = [{"decision": "d1", "ticker": "SPX", "strategy": "A14", "entry": entry}]
    # an ET-stamped ticket written 10:00 ET Wed 2 Dec = 02:00 Thu 3 Dec Sydney, before the fill
    aware = {"id": "t1", "created": "2026-12-02T10:00:00-05:00", "ticker": "SPX", "strategy": "A14"}
    assert positions.link_tickets(dec, [aware]) == {"d1": {"ticket": "t1", "before_fill": True}}
    naive = {"id": "t2", "created": "2026-12-03T07:30:00", "ticker": "SPX", "strategy": "A14"}   # no offset: Sydney, after the fill
    assert positions.link_tickets(dec, [naive]) == {"d1": {"ticket": "t2", "before_fill": False}}
    both = positions.link_tickets(dec + [{**dec[0], "decision": "d2", "entry": entry + dt.timedelta(hours=1)}], [aware, naive])
    assert set(both) == {"d1", "d2"}                            # mixed aware and naive no longer raises
    assert positions.one_local("2026-12-02T10:00:00-05:00") == dt.datetime(2026, 12, 3, 2, 0)


def test_saved_ticket_links_in_the_journal_book():
    """A ticket saved through the API (stamped with an offset) must not break the journal build."""
    c = TestClient(app, base_url="http://localhost:8800")
    r = c.post("/api/review/journal/ticket", json={"demo": True, "strategy": "A14", "ticker": "SPX", "worst": 1500, "stop_pct": 20}, headers=H)
    assert r.status_code == 200
    assert c.get("/api/review/journal?demo=true").status_code == 200
