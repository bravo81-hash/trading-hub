"""Ideas > Strategies (G24), the Modeler's chart (G25) and the ideas for a held trade (G26)."""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import clock
from trading_hub.desk import playbooks
from trading_hub.modeler import chain as C
from trading_hub.modeler import figures as F
from trading_hub.modeler import look as L
from trading_hub.modeler import repairs as R
from trading_hub.modeler import shapes as S
from trading_hub.stocks import options_structures as OB
from trading_hub.strategies import library
from trading_hub.tradeplan import rules

NOW = datetime(2026, 12, 1, 15, 30, tzinfo=clock.ET)
SET = {"options": {}}


# ------------------------------------------------------------------ the library
@pytest.fixture(scope="module")
def lib():
    return library.build(NOW)


def test_every_strategy_is_complete_and_its_example_really_builds(lib):
    ids = [r["id"] for r in lib["rows"]]
    assert len(ids) == len(set(ids)) >= 12
    for r in lib["rows"]:
        ex = r["example"]
        assert r["say"] and r["good"] and r["bad"] and r["wrong"] and r["fix"] and r["wants"] and set(r["wants"]) <= {"up", "flat", "down"}, r["id"]
        assert ex["legs"] and len({(x["strike"], x["right"], x["expiry"]) for x in ex["legs"]}) == len(ex["legs"]), f"{r['id']}: two legs on one strike"
        assert ex["graph"]["status"] == "ok" and len(ex["graph"]["expiry"]) == len(ex["graph"]["levels"]) > 50
        assert ex["figures"]["max_loss"] is not None and ex["figures"]["max_loss"] < 0, r["id"]
        assert ex["plan"]["exits"], r["id"]


def test_every_strategy_the_hub_offers_is_explained_and_nothing_rejected_is_offered(lib):
    starts = {r["start"] for r in lib["rows"]}
    offered = {k for state in ("Fresh Breakout", "Jumped / Extended Today", "Pullback to Support", "Range / Chop") for iv in ("Cheap", "Normal", "Rich") for k in OB.plan(state, iv, "Mega-Cap Liquid")}
    assert offered <= starts and set(S.BOARD) <= starts
    names = {r["name"] for r in lib["rows"]}
    assert not names & {x["name"] for x in lib["not_used"]}
    assert all(x["why"] and x["number"] and x["result"] in library.RESULT for x in lib["not_used"])


def test_a_tested_number_carries_its_test_and_an_untested_one_says_so(lib):
    for r in lib["rows"]:
        e = r["edge"]
        assert e["label"] and e["how"], r["id"]
        if e["value"] is None:
            assert "test" in f"{e['label']} {e['how']}".lower(), r["id"]
        if e.get("lo") is not None:
            assert e["lo"] <= e["value"] <= e["hi"], r["id"]


def test_the_playbooks_are_all_reachable_and_a_paused_family_says_paused():
    used = {r["playbook"]["id"] for r in library.text() if r["playbook"]}
    assert used <= {p["id"] for p in playbooks.load()}
    cal = next(r for r in library.text(("cal",)) if r.get("family") == "cal")
    assert cal["status_label"] == "Paused"
    assert next(r for r in library.text(()) if r.get("family") == "cal")["status_label"] != "Paused"


def test_the_route_answers():
    r = TestClient(app, base_url="http://localhost:8800").get("/api/strategies")
    assert r.status_code == 200 and r.json()["status"] == "ok" and len(r.json()["rows"]) >= 12


# ------------------------------------------------------------------ the plan's price line (BUG-75)
@pytest.mark.parametrize(("mid", "natural", "want", "never"), [
    (2.0, 2.2, "Never more than 2.20", "less"), (-1.0, -0.8, "Never less than 0.80", "more"),
    (-0.3, 3.1, "or leave it. Filled at once it would cost 3.10", "Never"), (1.0, None, "at the mid.", "Never")])
def test_a_wide_market_never_turns_a_cost_into_the_least_credit(mid, natural, want, never):
    text = next(e["text"] for e in rules._enter({}, "x", [], {"mid": mid, "natural": natural}, NOW, False) if e["id"] == "price")
    assert want in text and never not in text


# ------------------------------------------------------------------ the chart
def bars(n=300, drift=0.001):
    c = 100 * np.exp(np.cumsum(np.full(n, drift)))
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * .99, "Close": c, "Volume": 1e6}, index=pd.bdate_range(end="2026-12-01", periods=n))


def test_the_chart_draws_the_last_sessions_with_averages_worked_out_on_all_of_them():
    v = L.bars_view(bars())
    assert len(v["bars"]) == L.SHOW and v["bars"][-1][0] == "2026-12-01"
    assert v["ma"]["200"][0] is None or v["ma"]["200"][0] > 0
    assert v["ma"]["50"][-1] == pytest.approx(bars()["Close"].iloc[-50:].mean(), abs=.01)
    short = L.bars_view(bars(60))
    assert len(short["bars"]) == 60 and set(short["ma"]["200"]) == {None}      # not enough days: no line, not a wrong one


def test_what_fits_is_the_structurers_own_list_in_its_order():
    d = L.demo_bars("XYZ", 100.0, .3, NOW)
    assert abs(d["Close"].iloc[-1] - 100) < 1e-6 and d.equals(L.demo_bars("XYZ", 100.0, .3, NOW))
    out = L.stock("XYZ", d, .30, "demo", SET, NOW)
    regime = {"cheap": "Cheap", "dear": "Rich"}.get(next(f["value"] for f in out["facts"] if f["id"] == "iv"), "Normal")
    assert sorted(out["fits"], key=out["fits"].get) == [k for k in OB.plan(out["state"], regime, "Mega-Cap Liquid") if k in S.STOCK]


def test_no_volatility_no_fit_and_the_verdict_takes_a_fit_away():
    out = L.stock("XYZ", bars(), None, "demo", SET, NOW)
    assert out["fits"] == {} and "isn't known" in out["basis"]
    fam = [{"family": "a14", "state": "fit", "short": "fits now", "why": ""}, {"family": "f49", "state": "fit", "short": "fits now", "why": ""}, {"family": "put_cal", "state": "fit", "short": "", "why": ""}]
    got = L.index("SPX", bars(), fam)
    assert got["fits"] == {"a14": 1, "f49": 2}
    left = L.without(got, {"a14": "Manage only"})
    assert left["fits"] == {"f49": 1} and left["marks"]["a14"]["state"] == "aside"
    assert "stand aside" in L.without(got, {"a14": "x", "f49": "y"})["basis"]


# ------------------------------------------------------------------ ideas for a held trade
E1, E2, E3, YEAR = "2026-12-18", "2027-01-15", "2027-02-19", "2027-11-19"


def ideas(*held, spot=100.0):
    legs = [{"qty": q, "strike": k, "right": r, "expiry": e} for q, k, r, e in held]
    ch = C.open_demo("XYZ", spot, .30, NOW)
    from trading_hub.stocks import trade_stand as TS
    at = R.slots(ch, TS.shape_of(legs)[0], NOW, legs)
    for e in {*at.values(), *(x["expiry"] for x in legs)}:
        C.add_demo(ch, C.wants_of(ch, e, NOW), SET, NOW)
    C.add_demo(ch, [C.key(x["expiry"], x["strike"], x["right"]) for x in legs] + R.same_strike(ch, TS.shape_of(legs)[0], legs, at), SET, NOW)
    return legs, {i["key"]: i for i in R.ideas(legs, ch, at, NOW)}


def after(held, idea):
    return sorted(((x["qty"], x["right"], x["expiry"]) for x in F.net([*held, *idea["legs"]])), key=str)


def test_a_zebra_becomes_a_diagonal_with_one_long_call_and_one_short():
    held, got = ideas((2, 95, "C", E1), (-1, 100, "C", E1))
    assert list(got) == ["diagonal", "later", "cap", "free"]
    a = after(held, got["diagonal"])
    assert [q for q, *_ in a] == [-1, 1] and a[1][2] > a[0][2]
    assert (datetime.fromisoformat(a[1][2]) - datetime(2026, 12, 1)).days > 270
    assert after(held, got["cap"])[-1][0] == 2 and sum(q for q, *_ in after(held, got["cap"])) == 0
    assert after(held, got["free"]) == [(2, "C", E1)] and got["free"]["net"] < 0
    assert got["cap"]["net"] > 0


def test_no_idea_ever_leaves_a_short_call_uncovered_or_more_puts_than_before():
    cases = [((2, 95, "C", E1), (-1, 100, "C", E1)), ((4, 95, "C", E1), (-2, 100, "C", E1)), ((3, 95, "C", E2), (-3, 105, "C", E2)), ((2, 85, "C", YEAR), (-2, 103, "C", E1)),
             ((-1, 100, "P", E1),), ((-2, 100, "P", E1), (2, 90, "P", E1))]
    for case in cases:
        held, got = ideas(*case)
        assert got, case
        for i in got.values():
            now = F.net([*held, *i["legs"]])
            calls = [x for x in now if x["right"] == "C"]
            assert sum(x["qty"] for x in calls) >= 0, (case, i["key"])
            for s in (x for x in calls if x["qty"] < 0):      # and the cover lasts at least as long
                assert sum(x["qty"] for x in calls if x["qty"] > 0 and x["expiry"] >= s["expiry"]) >= -s["qty"], (case, i["key"])
            assert -sum(x["qty"] for x in now if x["right"] == "P" and x["qty"] < 0) <= -sum(x["qty"] for x in held if x["right"] == "P" and x["qty"] < 0)
            assert i["when"] and i["say"] and all(isinstance(x["qty"], int) and x["qty"] for x in i["legs"])


def test_a_put_goes_down_and_out_only_for_a_credit_and_its_spread_keeps_its_width():
    held, got = ideas((-1, 100, "P", E1), spot=97)
    down = next(x for x in got["down"]["legs"] if x["qty"] < 0)
    assert down["strike"] < 100 and down["expiry"] > E1 and got["down"]["net"] > 0 and got["later"]["net"] > 0
    held, got = ideas((-1, 100, "P", E1), (1, 90, "P", E1), spot=97)
    k = sorted((x["qty"], x["strike"]) for x in F.net([*held, *got["down"]["legs"]]))
    assert 5 <= k[0][1] - k[1][1] <= 15
    _, deep = ideas((-1, 160, "P", E1), spot=97)       # nothing below pays: it is not offered, and never at a cost
    assert "down" not in deep or deep["down"]["net"] > 0


@pytest.mark.parametrize("days", [20, 45, 176, 359])
def test_a_short_put_has_ideas_however_long_it_still_runs(days):
    """24 Dec: his two puts had 176 and 359 days left, and only expiries up to 100 days out were looked at."""
    e = C.near(C.open_demo("XYZ", 97, .30, NOW)["listed"], days, NOW.date())
    held, got = ideas((-1, 100, "P", e), spot=97)
    assert {"later", "cap"} <= set(got)
    new = next(x for x in got["later"]["legs"] if x["qty"] < 0)
    assert new["expiry"] > e and got["later"]["net"] > 0
    assert (datetime.fromisoformat(new["expiry"]) - datetime.fromisoformat(e)).days <= 100
    a = after(held, got["cap"])
    assert sorted(q for q, *_ in a) == [-1, 1] and {x[2] for x in a} == {e} and got["cap"]["net"] < 0
    assert got["cap"]["legs"][0]["strike"] < 100


def test_half_off_needs_two_lots_and_takes_whole_ones():
    assert "half" not in ideas((1, 95, "C", E2), (-1, 105, "C", E2))[1]
    held, got = ideas((6, 95, "C", E1), (-3, 100, "C", E1))
    assert after(held, got["half"]) == [(-2, "C", E1), (4, "C", E1)]


def test_a_shape_without_ideas_gets_none():
    assert ideas((1, 95, "P", E1), (1, 105, "C", E1))[1] == {}
