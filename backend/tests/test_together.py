"""C29: open trades on one ticker as one risk graph. At every price and date it is the sum of the trades in it."""
import copy
import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import security
from trading_hub.phone import payload
from trading_hub.risk import graph, inputs, model

BOOK = json.loads((Path(__file__).parent / "fixtures" / "c3_book.json").read_text(encoding="utf-8"))
NOW = datetime.fromisoformat(BOOK["as_of"])
SPX = [t for t in BOOK["trades"] if t["underlying"] == "SPX"]
client = TestClient(app, base_url="http://localhost:8800")


def at(g, key, level):
    """A curve's figure at a price, between its points."""
    lv, ys = g["levels"], g[key]
    i = next(i for i, x in enumerate(lv) if x >= level)
    return ys[i] if i == 0 else ys[i - 1] + (ys[i] - ys[i - 1]) * (level - lv[i - 1]) / (lv[i] - lv[i - 1])


@pytest.fixture()
def book(hub_root):
    st = state.get()
    inputs.set_inputs(st, copy.deepcopy(BOOK))
    return st


@pytest.mark.parametrize("dv", [0, .05, -.03])
@pytest.mark.parametrize("follow", [True, False])
def test_the_graph_is_the_sum_of_its_trades(dv, follow):
    g = graph.together(SPX, NOW, 3, dv, follow)
    end = datetime.fromisoformat(g["trade"]["first_exp"])
    for k in ("today", "expiry"):
        assert g[k] == pytest.approx([sum(p[k][i] for p in g["parts"]) for i in range(len(g["levels"]))], abs=.05)
    # and of the same trades priced one by one, by the model itself
    for i in range(0, len(g["levels"]), 13):
        x, want = g["levels"][i], {"today": 0, "dated": 0, "expiry": 0}
        for raw in SPX:
            t = model.prep(raw, NOW)
            legs = model.shifted(model.follow(t["legs"], "SPX", t["spot"]) if follow else t["legs"], dv, NOW)
            for k, when in (("today", NOW), ("dated", NOW + 3 * model.DAY), ("expiry", end)):
                want[k] += model.pnl_at({**t, "legs": legs}, x, when)
        for k, v in want.items():
            assert g[k][i] == pytest.approx(v, abs=.1), (k, x)


def test_figures_add_up_and_greeks_too():
    g = graph.together(SPX, NOW)
    one = [graph.trade_graph(t, NOW, rng=None, term=True) for t in SPX]
    assert g["trade"]["pnl_now"] == pytest.approx(sum(x["trade"]["pnl_now"] for x in one))
    assert g["trade"]["margin"] == pytest.approx(sum(x["trade"]["margin"] for x in one))
    for k in ("delta", "gamma", "theta", "vega", "wvega", "vanna", "charm", "vomma", "dollar_delta_1pct"):
        assert g["greeks"][k] == pytest.approx(sum(x["greeks"][k] for x in one), abs=1e-6), k
    assert g["trade"]["account"] == "MGN + SMSF" and g["trade"]["name"] == "4 SPX trades"


def test_one_trade_alone_is_its_own_graph():
    a, b = graph.together(SPX[:1], NOW, follow=True), graph.trade_graph(SPX[0], NOW, rng=None, term=True, follow=True)
    assert a["levels"] == b["levels"] and a["expiry"] == pytest.approx(b["expiry"], abs=.02) and a["view"] == b["view"]


def test_it_ends_at_the_first_expiry_among_them():
    g = graph.together(SPX, NOW)
    assert g["trade"]["first_exp"] == min(model.prep(t, NOW)["first_exp"] for t in SPX).isoformat()
    assert g["steps"][-1]["label"] == "Expiry"


def test_a_trade_without_a_price_is_named_and_not_counted():
    bad = {**copy.deepcopy(SPX[1]), "spot": None}
    g, without = graph.together([SPX[0], bad, SPX[2]], NOW), graph.together([SPX[0], SPX[2]], NOW)
    assert [x["id"] for x in g["left_out"]] == [bad["id"]] and g["left_out"][0]["why"] == "no underlying price"
    assert g["expiry"] == without["expiry"] and g["ids"] == [SPX[0]["id"], SPX[2]["id"]]
    none = graph.together([bad], NOW)
    assert none["status"] == "missing" and none["left_out"]


def test_what_one_trade_lacks_the_sum_does_not_have():
    g = graph.together([SPX[0], {**copy.deepcopy(SPX[1]), "margin": None}], NOW)
    assert g["trade"]["margin"] is None and g["trade"]["total_pct"] is None and g["trade"]["pnl_now"] is not None


def test_the_same_option_in_two_trades_is_one_line_and_one_that_cancels_is_gone():
    twice = graph.together([SPX[0], {**copy.deepcopy(SPX[0]), "id": "b"}], NOW)
    assert len(twice["trade"]["legs"]) == len(SPX[0]["legs"]) and sorted(x["qty"] for x in twice["trade"]["legs"]) == sorted(2 * x["qty"] for x in SPX[0]["legs"])
    other = copy.deepcopy(SPX[0])
    other["id"] = "c"
    other["legs"][0]["qty"] *= -1
    assert len(graph.together([SPX[0], other], NOW)["trade"]["legs"]) == len(SPX[0]["legs"]) - 1


def test_marks_read_at_slightly_different_prices_still_meet_todays_profit():
    late = {**copy.deepcopy(SPX[1]), "spot": SPX[1]["spot"] + 3}
    g = graph.together([SPX[0], late], NOW)
    assert g["spot"] == SPX[0]["spot"] and at(g, "today", g["spot"]) == pytest.approx(g["trade"]["pnl_now"], abs=.02)


def test_a_live_price_wins_over_an_old_one():
    old, new = copy.deepcopy(SPX[0]), {**copy.deepcopy(SPX[1]), "spot": SPX[1]["spot"] + 40}
    for t, q in ((old, "frozen"), (new, "live")):
        for lg in t["legs"]:
            lg["mark"] = {**lg["mark"], "mid": lg["mark"].get("mid") or lg["open_price"], "quote": q}
    assert graph.together([old, new], NOW)["spot"] == new["spot"] == graph.together([new, old], NOW)["spot"]


def test_the_phone_gets_every_option_and_who_has_no_price(book):
    many = [{**copy.deepcopy(SPX[0]), "id": f"m{i}", "legs": [{**lg, "strike": lg["strike"] - 5 * i} for lg in SPX[0]["legs"]]} for i in range(17)]
    inputs.set_inputs(book, {**copy.deepcopy(BOOK), "trades": [*many, {**copy.deepcopy(SPX[1]), "spot": None, "id": "x", "underlying": "NVDA"}, {**copy.deepcopy(SPX[1]), "id": "y", "underlying": "NVDA"}]})
    raw = client.get("/api/risk/together/all").json()
    nvda, spx = payload.shape({"risk/together/all": raw})["together"]
    assert len(spx["legs"]) == len(raw["groups"][1]["trade"]["legs"]) > 40
    assert nvda["ids"] == ["y"] and [x["id"] for x in nvda["left_out"]] == ["x"]


def test_prices_of_an_old_reading_are_not_verified_in_the_sum_either(book):
    from datetime import timedelta
    from trading_hub.core import clock
    old = {**copy.deepcopy(BOOK), "as_of": (clock.now_et() - timedelta(days=5)).isoformat()}
    for t in old["trades"]:
        for lg in t["legs"]:
            lg["mark"] = {**(lg.get("mark") or {}), "mid": (lg.get("mark") or {}).get("mid") or lg["open_price"], "quote": "live"}
    inputs.set_inputs(book, old)
    raw = client.get("/api/risk/together/all").json()
    t = raw["groups"][0]["trade"]
    assert t["basis"] == "snapshot" and t["quotes"] == ["last reading"] and "price of" in t["unquoted"][0]
    assert payload.shape({"risk/together/all": raw})["together"][0]["unquoted"] == len(t["unquoted"])


def test_the_route(book):
    ids = [t["id"] for t in SPX]
    r = client.get("/api/risk/together", params={"ids": ",".join(ids[:2])}).json()
    assert r["status"] == "ok" and r["ids"] == ids[:2] and len(r["parts"]) == 2 and r["model"] is True
    gone = client.get("/api/risk/together", params={"ids": f"{ids[0]},nope"}).json()
    assert gone["ids"] == ids[:1] and gone["left_out"][0]["id"] == "nope"
    rut = next(t["id"] for t in BOOK["trades"] if t["underlying"] == "RUT")
    assert client.get("/api/risk/together", params={"ids": f"{ids[0]},{rut}"}).status_code == 422
    assert client.get("/api/risk/together", params={"ids": "nope"}).status_code == 404


def test_the_greek_lines_take_a_whole_ticker(book):
    leg = {"qty": 1, "strike": 6700, "right": "P", "vol": .2, "exp_at": "2027-06-18T16:00:00-04:00"}
    ask = lambda n: client.post("/api/risk/greek-lines", json={"legs": [leg] * n, "levels": [6600, 6700], "spot": 6700, "days": [0]}, headers={"X-Hub-Token": security.TOKEN})  # noqa: E731
    assert ask(90).status_code == 200 and ask(201).status_code == 422


def test_the_phone_gets_every_ticker_with_two_trades(book):
    raw = client.get("/api/risk/together/all").json()
    assert [(g["ticker"], g["for"], len(g["ids"])) for g in raw["groups"]] == [("SPX", "ALL", 4), ("SPX", "MGN", 3)]
    out = payload.shape({"risk/together/all": raw})["together"]
    g = out[0]
    assert (g["ticker"], g["for"], g["ids"]) == ("SPX", "ALL", raw["groups"][0]["ids"])
    assert g["steps"][0]["label"] == "T+0" and len(g["steps"][0]["ys"]) == len(g["levels"]) < 70 and len(g["greek_lines"]["delta"]) == len(g["greek_lines"]["levels"])
    assert [p["name"] for p in g["parts"]] == [t["name"] for t in SPX]
    assert payload.shape({"risk/together/all": {"missing": "no TWS"}})["together"] == []
