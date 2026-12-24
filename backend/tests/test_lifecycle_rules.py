"""5 Dec 2026 lifecycle changes (docs/research/LIFECYCLE.md, approved by Bhavik): RUT A14 target +10%,
Allantis out by day 45 in the trade, and the hub keeps each open trade's daily mark."""
import json
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from trading_hub.core import db as coredb
from trading_hub.positions import one_reader
from trading_hub.review import journal
from trading_hub.review.store import Db
from trading_hub.risk import plans
from trading_hub.risk.model import prep

BOOK = json.loads((Path(__file__).parent / "fixtures" / "c3_book.json").read_text(encoding="utf-8"))
NOW = datetime.fromisoformat(BOOK["now"])


def at(i, pct, ivts=0.9, **k):
    t = prep({**BOOK["trades"][i], **k}, NOW)
    t["total_pct"] = pct
    t["ivts_close"] = None if ivts is None else {"value": ivts, "date": "2026-10-02"}
    return t


# ---- 1. RUT A14 target +10% ----
def test_rut_a14_target_is_10_and_spx_stays_7():
    assert plans.card_for({"strategy": "A14", "underlying": "RUT"})["tp"] == 10
    assert plans.card_for({"strategy": "A14", "underlying": "SPX"})["tp"] == 7
    assert plans.card_for({"strategy": "A14", "underlying": "RUT"}, {"target_pct": 6})["tp"] == 6  # saved value wins


def test_rut_a14_at_8_pct_holds_and_at_10_takes_profit():
    assert plans.plan_of(at(1, 8.0), NOW)["act"] != "close"
    assert plans.plan_of(at(1, 10.5), NOW)["act"] == "close"
    assert plans.plan_of(at(0, 7.5), NOW)["act"] == "close"  # SPX keeps +7


# ---- 2. Allantis out by day 45 ----
def _allantis(days, pct=2.0):
    return at(2, pct, strategy="Allantis", opened=(NOW - timedelta(days=days)).isoformat())


def test_allantis_closes_by_day_45_in_the_trade():
    assert plans.CARDS["Allantis"]["max_days"] == 45
    p = plans.plan_of(_allantis(46), NOW)
    assert p["act"] == "close" and p["label"] == "Close: days in trade"
    assert "day 45" in p["why"] and p["max_days"] == 45 and p["dit"] == 46
    red = plans.plan_of(_allantis(46, -7.0), NOW)
    assert red["act"] == "close" and red["adj"]["ok"] == "no" and "day 45" in red["adj"]["why"]  # never "roll out"


def test_allantis_before_day_45_is_not_closed_for_time():
    p = plans.plan_of(_allantis(30), NOW)
    assert p["label"] != "Close: days in trade" and p["dit"] == 30


def test_allantis_with_unknown_days_never_reads_as_a_pass_or_a_close():
    t = _allantis(46)
    t["dit_now"] = None
    p = plans.plan_of(t, NOW)
    assert p["label"] != "Close: days in trade"


def test_other_cards_have_no_day_limit():
    assert all("max_days" not in c for k, c in plans.CARDS.items() if k != "Allantis")


# ---- 3. realised P&L from the Detail fills ----
def _fill(qty, price, trade="7", strike=6500.0, comm=0.0, **k):
    return {"account": "A14+HV7", "trade_id": trade, "tradingClass": "SPXW", "expiry": "20261218", "strike": strike,
            "right": "P", "qty": qty, "open_price": price, "comm": comm, "trade_name": "x", **k}


def test_detail_fills_realise_at_average_cost_less_commission():
    legs = one_reader._collapse_detail_transactions([
        _fill(-2, 10.0, comm=2.0), _fill(-2, 12.0, comm=2.0),  # short 4 at avg 11
        _fill(1, 5.0, comm=1.0),                               # buy 1 back: +600
        _fill(1, 20.0, strike=6600.0, comm=1.0)])              # a separate long leg, no realised
    by = {lg["strike"]: lg for lg in legs}
    assert by[6500.0]["qty"] == -3 and by[6500.0]["open_price"] == pytest.approx(11.0)
    assert all(lg["realized"] == pytest.approx(600 - 6.0) for lg in legs)


def test_detail_fill_through_flat_realises_only_the_closing_part():
    legs = one_reader._collapse_detail_transactions([_fill(-1, 10.0), _fill(3, 4.0)])
    assert legs[0]["qty"] == 2 and legs[0]["open_price"] == pytest.approx(4.0)
    assert legs[0]["realized"] == pytest.approx(600.0)  # 1 closed at 10 -> 4; the other 2 open long at 4


def test_detail_fill_without_a_price_leaves_realised_missing():
    legs = one_reader._collapse_detail_transactions([_fill(-2, 10.0), _fill(1, 0.0, open_price_missing=True)])
    assert legs[0].get("realized_missing") is True and "realized" not in legs[0]


# ---- 4. daily marks ----
@pytest.fixture()
def rdb(tmp_path):
    con = coredb.open_db(tmp_path / "t.db")
    return Db(con, threading.RLock())


def _open(**k):
    leg = {"qty": -1.0, "open_price": 10.0, "mark": {"mid": 6.0}}
    return {"id": "Margin:191", "one_key": "1.A14+HV7#191", "name": "SPX A14", "account": "Margin",
            "underlying": "SPX", "margin": 5000.0, "one_pnl": 150.0, "realized_missing": False, "legs": [leg], **k}


def test_snapshot_stores_realised_plus_open_marks_under_the_journal_key(rdb):
    assert journal.snapshot_open(rdb, [_open()], NOW) == 1
    rows = rdb.query("SELECT date, trade_key, pnl FROM trade_pnl")
    assert rows == [{"date": "2026-10-05", "trade_key": "A14+HV7#191", "pnl": 550.0}]  # 150 + (10-6)*100
    # the journal reads it by ONE's raw key, account number and all
    assert journal._marked_path(rdb, "1.A14+HV7#191") == [{"d": "2026-10-05", "v": 550.0}]
    journal.snapshot_open(rdb, [_open(one_pnl=200.0)], NOW + timedelta(hours=1))  # later the same day: last mark wins
    assert journal._marked_path(rdb, "1.A14+HV7#191") == [{"d": "2026-10-05", "v": 600.0}]


@pytest.mark.parametrize("bad", [
    {"realized_missing": True, "one_pnl": None},
    {"one_pnl": None},
    {"legs": [{"qty": -1.0, "open_price": 10.0, "mark": None}]},
    {"legs": [{"qty": -1.0, "open_price": None, "mark": {"mid": 6.0}}]},
    {"legs": []},
])
def test_snapshot_skips_part_priced_trades(rdb, bad):
    assert journal.snapshot_open(rdb, [_open(**bad)], NOW) == 0
    assert rdb.query("SELECT * FROM trade_pnl") == []


def test_mark_key_drops_only_the_account_number():
    assert journal.mark_key("1.A14+HV7#191") == "A14+HV7#191"
    assert journal.mark_key("A14+HV7#191") == "A14+HV7#191"
    assert journal.mark_key("SMSF#202") == "SMSF#202"
