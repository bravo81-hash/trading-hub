"""C3 unit and API tests: ported OD test_limits.py cases, editable limits, plan store, routes, safety."""
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import security
from trading_hub.risk import graph, inputs, limits, plans
from trading_hub.risk.model import prep, value

BOOK = json.loads((Path(__file__).parent / "fixtures" / "c3_book.json").read_text(encoding="utf-8"))
NOW = datetime.fromisoformat(BOOK["now"])
client = TestClient(app, base_url="http://localhost:8800")
TOKEN = {"X-Hub-Token": security.TOKEN}


# ------------------------------------------------------------------ ported from OD tests/test_limits.py
def leg(qty, strike, right="P", open_price=10.0, exp="2026-12-31"):
    return {"qty": qty, "strike": strike, "right": right, "open_price": open_price, "expiry": exp}


def bwb(acct="MGN", und="SPX", lots=1, one_pnl=0.0, opened="2026-11-06T06:00:00-05:00", strategy="A14", **k):
    """Put BWB 7050/6950/6800 for a 2.80 credit: worst case (150 - 100 - 2.80) x 100 = $4,720 a lot."""
    return {"id": f"{acct}#{und}{lots}{opened}", "name": f"{und} {acct} {lots} lots", "account": acct, "underlying": und,
            "strategy": strategy, "one_pnl": one_pnl, "opened": opened,
            "legs": [leg(lots, 7050, open_price=60.0), leg(-2 * lots, 6950, open_price=40.0), leg(lots, 6800, open_price=17.2)], **k}


def test_an_id_worst_case_is_intrinsic_at_any_price_with_what_it_has_realised():
    assert limits.id_worst(bwb()) == pytest.approx(-4720.0)
    assert limits.id_worst(bwb(lots=2, one_pnl=-500.0)) == pytest.approx(-9940.0)
    assert limits.id_worst({**bwb(), "legs": [leg(-1, 7400, "C")]}) == float("-inf")
    assert limits.id_worst({**bwb(), "legs": [leg(1, 7050, open_price=None)]}) is None


def test_book_flags_an_id_over_seven_and_a_half_percent_and_a_ticker_over_the_cap():
    navs = {"MGN": 100000.0, "SMSF": 50000.0}
    rows = [bwb("MGN", opened=f"2026-11-{d:02d}T06:00:00-05:00") for d in (3, 10, 17, 24, 30)] + \
        [bwb("SMSF", lots=1), bwb("SMSF", und="RUT", lots=2, opened="2026-10-20T06:00:00-04:00")]
    B = limits.a14_book(rows, navs)
    m, s = B["MGN"], B["SMSF"]
    assert m["ids"] == {"SPX": 5} and m["over"] == [] and m["largest"] == pytest.approx(4.7) and m["worst_pct"] == pytest.approx(23.6)
    assert m["alerts"] == ["5 SPX ids open: the rule's cap is 4"]
    assert s["ids"] == {"SPX": 1, "RUT": 1} and s["largest"] == pytest.approx(18.9)
    assert [o["pct"] for o in s["over"]] == [pytest.approx(9.4), pytest.approx(18.9)]
    assert s["over"][1]["before"] is True and s["over"][0]["before"] is False
    assert "over the rule's 7.5%" in s["alerts"][0] and s["alerts"][1].endswith("(opened before the 2 Nov rules)")


def test_book_counts_only_a14_and_says_when_it_cannot_price_an_id():
    B = limits.a14_book([bwb(strategy="TimeEdge"), {**bwb(), "legs": [leg(1, 7050, open_price=None)]}], {"MGN": 100000.0})
    assert B["MGN"]["ids"] == {"SPX": 1} and B["MGN"]["unpriced"] == 1 and B["MGN"]["alerts"] == []


def grid_for(down, up, label="MGN"):
    gaps = [-10, -7, -5, -3, -1.5, 1.5, 3, 5, 7, 10]
    cells = [[{-5: down, 5: up, -10: 2 * down, 10: 2 * up}.get(g, 0.0)] + [0.0] * 4 for g in gaps]
    return {"gaps": gaps, "vols": ["joint", -3, 0, 3, 6], "accounts": [{"label": label, "cells": cells}]}


MARGINS = {"MGN": {"nav": 145000.0, "rate": 1.45}}  # A$145k = US$100k
TR = [bwb()]


def ev(trades, grid, vals, move=5.0, margins=MARGINS):
    return limits.evaluate(trades, margins, grid, vals, move)[0]


def test_stress_is_the_worse_side_of_a_five_percent_day_as_percent_of_nav():
    L = ev(TR, grid_for(-21000.0, -9000.0), {"stress": None})
    assert L["nav_usd"] == 100000 and L["stress"]["pct"] == 21.0 and L["stress"]["limit"] is None and L["stress"]["ten"] == [-42000.0, -18000.0]
    assert L["alerts"] == []
    assert ev(TR, grid_for(-3000.0, -16000.0), {})["stress"]["pct"] == 16.0


def test_stress_alerts_only_past_the_limit_and_per_account_limits_work():
    assert ev(TR, grid_for(-21000.0, 0.0), {"stress": 12.5})["alerts"] == [
        "a 5% day with IVs moving with it would cost 21.0% of NAV, over your 12.5% limit"]
    assert ev(TR, grid_for(-12000.0, 0.0), {"stress": 12.5})["alerts"] == []
    per = ev(TR, grid_for(-21000.0, 0.0), {"stress": {"MGN": 25, "SMSF": 10}})
    assert per["stress"]["limit"] == 25 and per["alerts"] == []


def test_stress_reads_the_default_smile_and_shows_the_sticky_strike_figure_beside_it():
    g = {**grid_for(-9000.0, 0.0), "mode": "moneyness", "modes": {"strike": grid_for(-18000.0, 0.0)}}
    s = ev(TR, g, {"stress": 12.5})
    assert s["stress"]["pct"] == 9.0 and s["stress"]["strike_pct"] == 18.0 and s["stress"]["mode"] == "moneyness" and s["alerts"] == []
    assert ev(TR, grid_for(-9000.0, 0.0), {})["stress"]["strike_pct"] is None


def test_the_worst_case_cap_alerts_and_marks_the_account_over():
    g = grid_for(-5000.0, 0.0)
    over = ev(TR * 5, g, {"stress": 10, "cap:A14": 20})
    assert over["over"] is True and over["cap"] == 20 and "all A14 worst cases add to 23.6% of NAV, over your 20% cap" in over["alerts"]
    under = ev(TR * 4, g, {"stress": 10, "cap:A14": 20})
    assert under["over"] is False and under["alerts"] == []
    assert ev(TR, grid_for(-11000.0, 0.0), {"stress": 10, "cap:A14": 20})["over"] is True


def test_each_strategy_has_its_own_cap_and_one_cap_covers_them_all():
    g, tent = grid_for(-1000.0, 0.0), bwb(strategy="F49")
    L = ev(TR * 2 + [tent] * 2, g, {"cap:A14": 20, "cap:F49": 5, "cap:total": 30})
    caps = {c["key"]: c for c in L["caps"]}
    assert (caps["A14"]["pct"], caps["A14"]["over"]) == (9.4, False) and (caps["F49"]["pct"], caps["F49"]["cap"], caps["F49"]["over"]) == (9.4, 5, True)
    assert (caps["total"]["pct"], caps["total"]["n"], caps["total"]["over"]) == (18.9, 4, False)
    assert L["over"] is True and L["alerts"] == ["all F49 worst cases add to 9.4% of NAV, over your 5% cap"]
    tot = ev(TR * 2 + [tent] * 2, g, {"cap:A14": 20, "cap:total": 15})
    assert tot["over"] is True and tot["alerts"] == ["all strategies together add to 18.9% of NAV, over your 15% cap"]
    assert [c["key"] for c in tot["caps"]] == ["A14", "F49", "total"] and tot["caps"][1]["cap"] is None
    none = ev(TR, g, {})
    assert [c["key"] for c in none["caps"]] == ["A14", "total"] and none["over"] is False
    naked = {**tent, "legs": [leg(-1, 7400, "C")]}
    assert ev([naked], g, {"cap:F49": 5})["alerts"] == ["an F49 id has no ceiling: over your 5% cap"]


def test_stress_without_a_nav_reads_nothing_and_rule_alerts_still_come_through():
    L = ev(TR * 5, grid_for(-21000.0, 0.0), {"stress": 10}, margins={})
    assert L["stress"]["pct"] is None and L["nav_usd"] is None and L["alerts"] == ["5 SPX ids open: the rule's cap is 4"]


def test_a_fully_priced_account_with_a_nav_is_checked():
    L = ev(TR, grid_for(-3000.0, -1000.0), {"stress": 12.5})
    assert L["checked"] is True and L["reason"] is None and L["unchecked_reasons"] == []


def test_no_nav_means_the_account_was_not_checked_not_that_it_passed():
    L = ev(TR, grid_for(-21000.0, 0.0), {"stress": 10}, margins={})
    assert L["checked"] is False and L["over"] is False and L["alerts"] == []  # nothing to alert on, and that is not a pass
    assert L["unchecked_reasons"] == ["no NAV for this account"] and L["reason"] == "no NAV for this account"


def test_a_missing_stress_pct_means_not_checked():
    empty = {"gaps": [], "vols": ["joint"], "accounts": [{"label": "MGN", "cells": []}]}  # book could not be priced at any gap
    L = ev(TR, empty, {"stress": 10})
    assert L["nav_usd"] == 100000 and L["stress"]["pct"] is None
    assert L["checked"] is False and "no stress figure" in L["reason"]


def test_an_unpriced_trade_id_means_not_checked_even_with_a_nav_and_a_stress_figure():
    unpriced = {**bwb(), "legs": [leg(1, 7050, open_price=None)]}
    L = ev([unpriced], grid_for(-3000.0, -1000.0), {"stress": 12.5})
    assert L["stress"]["pct"] == 3.0 and L["over"] is False and L["alerts"] == []
    assert L["checked"] is False and L["reason"] == "1 trade id not priced"


def test_every_reason_it_could_not_check_is_listed():
    unpriced = {**bwb(), "legs": [leg(1, 7050, open_price=None)]}
    L = ev([unpriced], grid_for(-3000.0, -1000.0), {}, margins={})
    assert L["checked"] is False and L["unchecked_reasons"] == ["no NAV for this account", "1 trade id not priced"]


def test_the_limits_route_reports_checked_per_account():
    r = client.get("/api/risk/limits").json()
    if r["status"] == "ok":  # only with demo inputs; the flag must be there for every account
        assert all(isinstance(a["checked"], bool) and "unchecked_reasons" in a for a in r["accounts"])


def test_the_id_cap_limit_changes_the_rule_cap():
    assert ev(TR * 5, grid_for(0.0, 0.0), {"ids:A14": 6})["alerts"] == []


# ------------------------------------------------------------------ editable limits (from OD limitcfg)
ET = ZoneInfo("America/New_York")


@pytest.fixture
def lm():
    st = state.get()
    return limits.Limits(st.con, st.lock, {"risk": {"limits": {"stress": 12.5, "move": 5}}})


def test_a_tighter_limit_applies_this_session_and_a_looser_one_next_session(lm):
    mon = datetime(2026, 10, 5, 11, 0, tzinfo=ET)
    assert lm.current(mon)["values"]["stress"] == 12.5
    cur = lm.save("stress", 10, now=mon)
    assert cur["values"]["stress"] == 10 and cur["pending"] == []
    cur = lm.save("stress", 15, now=mon)
    assert cur["values"]["stress"] == 10 and cur["pending"][0]["new"] == 15 and cur["pending"][0]["effective"] == "2026-10-06"
    assert lm.current(datetime(2026, 10, 6, 10, 0, tzinfo=ET))["values"]["stress"] == 15
    assert lm.on("stress", "2026-10-05") == 10  # what a trade entered that day is scored against


def test_removing_a_limit_waits_and_a_friday_change_waits_for_monday(lm):
    fri = datetime(2026, 10, 9, 15, 0, tzinfo=ET)
    cur = lm.save("stress", None, now=fri)
    assert cur["values"]["stress"] == 12.5 and cur["pending"][0]["effective"] == "2026-10-12"


def test_pre_open_belongs_to_the_previous_session(lm):
    assert limits.session_date(datetime(2026, 10, 6, 8, 0, tzinfo=ET)).isoformat() == "2026-10-05"
    assert limits.session_date(datetime(2026, 10, 10, 12, 0, tzinfo=ET)).isoformat() == "2026-10-09"
    assert limits.session_date(datetime(2026, 11, 26, 12, 0, tzinfo=ET)).isoformat() == "2026-11-25"  # Thanksgiving


@pytest.fixture
def lm_mixed():
    st = state.get()
    cfg = {"risk": {"limits": {"cap:A14": {"MGN": 20, "SMSF": 10}, "stress": 12.5, "move": 5}}}
    return limits.Limits(st.con, st.lock, cfg)


MON = datetime(2026, 10, 5, 11, 0, tzinfo=ET)


def test_a_number_between_two_per_account_limits_tightens_one_and_loosens_the_other_so_it_waits(lm_mixed):
    # {MGN: 20, SMSF: 10} -> 15 tightens MGN but loosens SMSF: SMSF must not be loosened this session
    cur = lm_mixed.save("cap:A14", 15, now=MON)
    assert cur["values"]["cap:A14"] == {"MGN": 20, "SMSF": 10}
    assert [(p["new"], p["effective"]) for p in cur["pending"]] == [(15.0, "2026-10-06")]
    assert lm_mixed.current(datetime(2026, 10, 6, 10, 0, tzinfo=ET))["values"]["cap:A14"] == 15.0


def test_a_number_equal_to_the_highest_per_account_limit_still_loosens_the_lowest(lm_mixed):
    cur = lm_mixed.save("cap:A14", 20, now=MON)  # SMSF 10 -> 20
    assert cur["values"]["cap:A14"] == {"MGN": 20, "SMSF": 10} and cur["pending"][0]["effective"] == "2026-10-06"


def test_a_number_at_or_below_every_per_account_limit_applies_now(lm_mixed):
    cur = lm_mixed.save("cap:A14", 8, now=MON)
    assert cur["values"]["cap:A14"] == 8.0 and cur["pending"] == []


def test_removing_a_per_account_limit_waits(lm_mixed):
    cur = lm_mixed.save("cap:A14", None, now=MON)
    assert cur["values"]["cap:A14"] == {"MGN": 20, "SMSF": 10} and cur["pending"][0]["new"] is None


@pytest.mark.parametrize("key,val,err", [("nope", 1, "Unknown limit"), ("stress", "x", "is a number"),
                                         ("stress", 0, "between 0 and 100"), ("ids:A14", 2.5, "whole number")])
def test_bad_limits_are_refused(lm, key, val, err):
    assert err in lm.save(key, val)["error"]


# ------------------------------------------------------------------ plan store
def test_saved_plan_values_override_the_card_and_can_be_cleared():
    st = state.get()
    ps = plans.PlanStore(st.con, st.lock)
    key = "MGN#101"
    assert ps.save(key, {"target_pct": 5.0, "notes": "take it early"})["target_pct"] == 5.0
    assert ps.save(key, {"stop_pct": -15.0})["notes"] == "take it early"  # left out = kept
    t = BOOK["trades"][0]
    out = {p["key"]: p for p in plans.plans([t], NOW, ps.all())}[key]["plan"]
    assert (out["tp"], out["stop"], out["custom"], out["notes"]) == (5.0, -15.0, True, "take it early")
    ps.save(key, {"target_pct": None, "stop_pct": None})
    out = plans.plans([t], NOW, ps.all())[0]["plan"]
    assert (out["tp"], out["stop"]) == (7.0, -20)
    assert ps.delete(key) and ps.get(key) is None


@pytest.mark.parametrize("bad", [{"target_pct": -1}, {"stop_pct": 3}, {"decide_pct": -30, "stop_pct": -20},
                                 {"time_dte": 2.5}, {"adjust": "always"}, {"colour": "red"}])
def test_bad_plan_values_are_refused(bad):
    st = state.get()
    assert "error" in plans.PlanStore(st.con, st.lock).save("k", bad)


def test_a_trade_with_no_card_gets_a_plan_only_from_a_saved_target():
    t = {**BOOK["trades"][0], "strategy": "Custom"}
    assert plans.plans([t], NOW) == []
    assert plans.plans([t], NOW, {"MGN#101": {"target_pct": 4.0}})[0]["plan"]["adj"]["ok"] == "no"


# ------------------------------------------------------------------ BUG-6 and DST
def test_bug6_the_same_instant_in_melbourne_utc_and_et_gives_identical_curves():
    mel = NOW.astimezone(ZoneInfo("Australia/Melbourne"))
    utc = NOW.astimezone(timezone.utc)
    outs = [graph.book_move(BOOK["trades"], n, days=3, dv=0.01) for n in (NOW, mel, utc)]
    assert outs[0]["total"] == outs[1]["total"] == outs[2]["total"]
    assert graph.trade_graph(BOOK["trades"][1], mel)["today"] == graph.trade_graph(BOOK["trades"][1], utc)["today"]


def test_naive_times_are_refused():
    with pytest.raises(ValueError):
        prep({**BOOK["trades"][0], "opened": "2026-09-11T10:15:00"}, NOW)
    with pytest.raises(ValueError):
        prep(BOOK["trades"][0], NOW.replace(tzinfo=None))


def test_time_to_expiry_is_absolute_across_the_dst_change():
    """An October `now` against a November expiry: both in ET, an hour apart in wall clock vs real time."""
    t = prep(BOOK["trades"][3], NOW)
    at = datetime(2026, 10, 6, 9, 30, tzinfo=ET)
    one_hour_later = datetime(2026, 10, 6, 14, 30, tzinfo=timezone.utc)  # same instant as `at` + 1h
    assert value(t, 6600, at) != value(t, 6600, one_hour_later)
    assert value(t, 6600, at) == value(t, 6600, at.astimezone(timezone.utc))


def test_am_settled_monthlies_expire_at_the_open():
    t = prep(BOOK["trades"][1], NOW)  # RUT 16 Oct 2026, third Friday
    assert {lg["exp_at"].isoformat() for lg in t["legs"]} == {"2026-10-16T09:30:00-04:00"}
    t = prep(BOOK["trades"][0], NOW)  # SPXW weekly
    assert {lg["exp_at"].isoformat() for lg in t["legs"]} == {"2026-10-30T16:00:00-04:00"}


def test_missing_marks_are_partial_never_a_full_total():
    t = prep(BOOK["trades"][3], NOW)
    assert t["basis"] == "partial" and t["marked"] is False and t["day_chg"] is None
    assert prep({**BOOK["trades"][0], "spot": None}, NOW)["priced"] is False


# ------------------------------------------------------------------ inputs and API
def test_inputs_refuse_raw_account_ids():
    with pytest.raises(ValueError, match="account ID"):
        inputs.validate({"trades": [{**BOOK["trades"][0], "name": "U1234567 A14"}]})
    with pytest.raises(ValueError, match="account ID"):
        inputs.validate({"trades": [{**BOOK["trades"][0], "account": "DU7654321"}]})
    assert inputs.validate({"trades": BOOK["trades"]})["trades"][0]["account"] == "MGN"


@pytest.mark.parametrize("path", ["/api/risk/trades", "/api/risk/book", "/api/risk/gap", "/api/risk/capital"])
def test_routes_say_missing_without_inputs(path):
    r = client.get(path)
    assert r.status_code == 200 and r.json()["status"] == "missing" and r.json()["freshness"]["last_ok"] is None


def test_limits_and_plans_say_missing_but_still_show_config():
    assert client.get("/api/risk/limits").json()["config"]["names"]["stress"] == "stress limit"
    assert client.get("/api/risk/plans").json()["status"] == "missing"


@pytest.fixture
def loaded():
    st = state.get()
    inputs.set_inputs(st, {k: v for k, v in BOOK.items() if k != "now"})
    return st


def test_routes_price_the_loaded_book(loaded):
    t = client.get("/api/risk/trades", params={"days": 7, "dv": 2, "range": 10}).json()
    assert t["status"] == "ok" and len(t["trades"]) == 5 and t["model"] is True and len(t["trades"][0]["today"]) == 81
    assert client.get("/api/risk/trades", params={"account": "SMSF"}).json()["trades"][0]["trade"]["account"] == "SMSF"
    assert client.get("/api/risk/trades/MGN%23101").json()["status"] == "ok"
    assert client.get("/api/risk/trades/nope").status_code == 404
    b = client.get("/api/risk/book", params={"horizon": 5}).json()
    assert b["status"] == "ok" and set(b["accounts"]) == {"MGN", "SMSF"} and b["what_if"]["status"] == "ok"
    g = client.get("/api/risk/gap").json()
    assert g["status"] == "ok" and "Futures now" in g["rows"] and g["overnight"]["vix"] == 17.5
    assert client.get("/api/risk/capital").json()["buckets"]
    assert {p["key"] for p in client.get("/api/risk/plans").json()["plans"]} == {t["id"] for t in BOOK["trades"]}
    lim = client.get("/api/risk/limits").json()
    assert [a["label"] for a in lim["accounts"]] == ["MGN", "SMSF"]
    assert client.get("/api/risk/limits").json()["freshness"]["last_ok"] is not None


@pytest.mark.parametrize("path,body", [("/api/risk/limits", {"key": "stress", "value": 10}),
                                       ("/api/risk/plans/MGN%23101", {"target_pct": 5}),
                                       ("/api/risk/plans/MGN%23101/delete", {})])
def test_state_changing_routes_need_the_token(path, body):
    assert client.post(path, json=body).status_code == 403
    assert client.post(path, json=body, headers={"X-Hub-Token": "wrong"}).status_code == 403
    if path != "/api/risk/limits":  # GET /limits is the read route
        assert client.get(path).status_code in (404, 405)


def test_posts_with_the_token_save_and_bad_values_are_400():
    r = client.post("/api/risk/limits", json={"key": "stress", "value": 8}, headers=TOKEN)
    assert r.status_code == 200 and r.json()["config"]["values"]["stress"] == 8
    assert client.post("/api/risk/limits", json={"key": "stress", "value": 500}, headers=TOKEN).status_code == 400
    r = client.post("/api/risk/plans/MGN%23101", json={"target_pct": 5, "notes": "n"}, headers=TOKEN)
    assert r.status_code == 200 and r.json()["saved"]["target_pct"] == 5
    assert client.post("/api/risk/plans/MGN%23101", json={"stop_pct": 5}, headers=TOKEN).status_code == 400
    assert client.post("/api/risk/plans/MGN%23101/delete", headers=TOKEN).json()["deleted"] is True


def test_demo_inputs_are_read_from_settings_and_labelled(hub_root):
    (hub_root / "demo.json").write_text(json.dumps(BOOK))
    (hub_root / "settings.local.yaml").write_text("tws:\n  autoconnect: false\nrisk:\n  demo_inputs: demo.json\n")
    state.reset()
    r = client.get("/api/risk/book").json()
    assert r["status"] == "ok" and r["demo"] is True and r["source"] == "demo: demo.json"
    # Grok's 6 Dec audit: synthetic marks are never called live
    trades = client.get("/api/risk/trades").json()["trades"]
    assert trades and all(x["trade"]["basis"] != "live" for x in trades)


def test_migration_risk_trades_1_is_applied():
    keys = {r[0] for r in state.get().con.execute("SELECT key FROM schema_migrations")}
    assert "risk_trades:1" in keys


def test_a_demo_snapshot_is_priced_at_its_own_as_of_not_the_clock(hub_root):
    # the demo legs expire in Oct 2026: priced at the clock they would all read as expired (flat, zero theta)
    fx = json.loads((Path(__file__).parent / "fixtures" / "c3_book.json").read_text(encoding="utf-8"))
    (hub_root / "demo.json").write_text(json.dumps(fx))
    (hub_root / "settings.local.yaml").write_text("tws:\n  autoconnect: false\nrisk:\n  demo_inputs: demo.json\n")
    state.reset()
    t = client.get("/api/risk/trades").json()["trades"]
    assert any(x["status"] == "ok" and x["greeks"]["theta"] != 0 for x in t)
    assert client.get("/api/risk/book").json()["theta"] != 0


def test_every_trade_row_carries_its_us_entry_date_and_days_in_trade():
    t = BOOK["trades"][0]
    row = plans.plans([t], NOW)[0]
    assert (row["entered"], row["dit"]) == ("2026-09-11", 24)
    # 23:30 New York is already the 12th in UTC: the entry date stays the US one
    late = plans.plans([{**t, "opened": "2026-09-11T23:30:00-04:00"}], NOW)[0]
    assert late["entered"] == "2026-09-11"
    gone = plans.unpriced([{**t, "spot": None}], NOW)[0]
    assert (gone["entered"], gone["dit"]) == ("2026-09-11", 24)
    assert graph.trade_graph(t, NOW, 0, 0, 0.1)["trade"]["entered"] == "2026-09-11"
    none = plans.plans([{**t, "opened": None}], NOW)[0]
    assert none["entered"] is None and none["dit"] is None
