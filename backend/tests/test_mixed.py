"""C31: open trades on different tickers as one graph over the market's move."""
import copy
import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.risk import graph, inputs, model

BOOK = json.loads((Path(__file__).parent / "fixtures" / "c3_book.json").read_text(encoding="utf-8"))
NOW = datetime.fromisoformat(BOOK["as_of"])
ALL = BOOK["trades"]
client = TestClient(app, base_url="http://localhost:8800")


@pytest.fixture()
def book(hub_root):
    st = state.get()
    inputs.set_inputs(st, copy.deepcopy(BOOK))
    return st


def test_it_is_the_sum_of_its_trades_each_at_its_own_beta():
    g = graph.mixed(ALL, NOW, 3, .02, {"RUT": 1.3}, True)
    assert g["status"] == "ok" and g["guessed"] == [] and len(g["parts"]) == len(ALL)
    assert g["steps"][0]["label"] == "T+0" and g["steps"][-1]["label"] == "Expiry"
    assert g["steps"][0]["ys"] == pytest.approx([sum(p["today"][i] for p in g["parts"]) for i in range(len(g["xs"]))], abs=.1)
    i, end = 20, datetime.fromisoformat(g["first_exp"])
    for ys, when in ((g["steps"][0]["ys"], NOW), (g["dated"], NOW + 3 * model.DAY), (g["steps"][-1]["ys"], end)):
        want = 0
        for raw in ALL:
            t = model.prep(raw, NOW)
            legs = model.shifted(model.follow(t["legs"], t["underlying"], t["spot"]), .02, NOW)
            want += model.pnl_at({**t, "legs": legs}, t["spot"] * (1 + g["xs"][i] * (1.3 if t["underlying"] == "RUT" else 1)), when)
        assert ys[i] == pytest.approx(want, abs=.2)


def test_no_move_today_is_the_pnl_now_and_the_greeks_add_up():
    g = graph.mixed(ALL, NOW)
    mid = min(range(len(g["xs"])), key=lambda i: abs(g["xs"][i]))
    assert g["xs"][mid] == 0 and g["steps"][0]["ys"][mid] == pytest.approx(g["pnl_now"], abs=.1)
    whole = graph.book_move(ALL, NOW)
    assert g["delta_1pct"] == pytest.approx(whole["delta_1pct"]) and g["theta"] == pytest.approx(whole["theta"])


def test_the_greeks_at_every_move_meet_the_figures_at_no_move():
    """BUG-242: the new layout's graph of several trades shows the Greeks under it, per 1% of the market."""
    g = graph.mixed(ALL, NOW, 3, 0, {"RUT": 1.3})
    mid, now = min(range(len(g["xs"])), key=lambda i: abs(g["xs"][i])), g["greek_lines"][0]
    assert now["days"] == 0 and 3 in [x["days"] for x in g["greek_lines"]] and all(len(now[k]) == len(g["xs"]) for k in ("delta", "gamma", "theta", "vega", "wvega", "vanna"))
    assert now["delta"][mid] == pytest.approx(g["delta_1pct"], rel=.01) and now["theta"][mid] == pytest.approx(g["theta"], rel=.01) and now["wvega"][mid] == pytest.approx(g["wvega"], rel=.01)
    step = 100 * (g["xs"][1] - g["xs"][0])      # delta and gamma are the slopes of the lines they stand under
    for lo, hi, slope, top in ((mid - 1, mid + 1, "delta", g["steps"][0]["ys"]), (mid - 1, mid + 1, "gamma", now["delta"])):
        assert now[slope][mid] == pytest.approx((top[hi] - top[lo]) / (2 * step), rel=.05)


def test_a_trade_without_a_price_is_named_and_a_ticker_without_a_beta_too():
    bad, odd = {**copy.deepcopy(ALL[0]), "id": "bad", "spot": None}, {**copy.deepcopy(ALL[0]), "id": "odd", "underlying": "NVDA"}
    g = graph.mixed([ALL[1], bad, odd], NOW)
    assert [x["id"] for x in g["left_out"]] == ["bad"] and g["guessed"] == ["NVDA"]
    none = graph.mixed([bad], NOW)
    assert none["status"] == "missing" and none["parts"] == []


def test_the_route_takes_any_tickers_and_says_what_is_gone(book):
    ids = [ALL[0]["id"], ALL[1]["id"], "nope"]
    r = client.get("/api/risk/mixed", params={"ids": ",".join(ids)}).json()
    assert r["status"] == "ok" and [p["id"] for p in r["parts"]] == ids[:2] and [x["id"] for x in r["left_out"]] == ["nope"]
    assert client.get("/api/risk/mixed", params={"ids": "nope"}).status_code == 404


def test_sh_goes_down_when_the_market_goes_up():
    """BUG-223: SH is made to move against the S&P. Without a year of prices it went one for one with it here, and was called a guess."""
    g = graph.mixed([{**copy.deepcopy(ALL[0]), "id": "sh", "underlying": "SH"}], NOW)
    assert g["parts"][0]["beta"] == -1.0 and g["guessed"] == []
    assert graph.mixed([ALL[0]], NOW)["parts"][0]["beta"] == 1.0
