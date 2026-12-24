"""C15 / BUG-82: a risk graph opens on the whole trade and runs on past it, for zooming."""
import math
from datetime import datetime

import pytest

from trading_hub.core.clock import ET
from trading_hub.risk import graph, model

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=ET)


def trade(ticker, spot, *legs):
    return {"id": "x", "underlying": ticker, "spot": spot, "legs": [
        {"qty": q, "strike": k, "right": r, "expiry": e, "open_price": p, "mark": {"mid": p, "iv": iv, "src": "TWS"}} for q, k, r, e, p, iv in legs]}


WIDE = trade("SPX", 6700.0, (1, 5900, "P", "2027-01-22", 40.0, .25), (-2, 5600, "P", "2027-01-22", 25.0, .28), (1, 5100, "P", "2027-01-22", 12.0, .33))
RUT = trade("RUT", 2500.0, (1, 2400, "P", "2027-01-22", 40.0, .22), (-2, 2300, "P", "2027-01-22", 25.0, .25), (1, 2150, "P", "2027-01-22", 12.0, .28))
LEAP = trade("XYZ", 100.0, (1, 60, "C", "2028-01-21", 45.0, .45), (-1, 105, "C", "2027-01-15", 4.0, .40))
PUT = trade("XYZ", 100.0, (-1, 95, "P", "2027-01-15", 6.0, .60))
ALL = [WIDE, RUT, LEAP, PUT]


@pytest.mark.parametrize("t", ALL, ids=["wide", "rut", "leap", "put"])
def test_it_opens_on_every_strike_and_breakeven_and_runs_on_past_them(t):
    g = graph.trade_graph(t, NOW, rng=None)
    lv, (lo, hi) = g["levels"], g["view"]
    ks = [x["strike"] for x in t["legs"]]
    assert lo < min(ks) and max(ks) < hi and lo < t["spot"] < hi
    assert 0 < lv[0] <= t["spot"] / 2 + 1e-6 and lv[-1] >= 1.5 * t["spot"] - 1e-6 and lv == sorted(lv)
    assert all(any(abs(x - k) < 1e-3 for x in lv) for k in (*ks, t["spot"]))      # the line bends exactly where it should
    assert all(len(s["ys"]) == len(lv) for s in g["steps"]) and len(g["expiry"]) == len(lv)
    assert g["levels"][5] == pytest.approx(t["spot"] * (1 + g["xs"][5] * g["trade"]["beta"]))


def test_neither_side_is_squeezed_away():
    near = trade("XYZ", 100.0, (1, 82, "C", "2027-06-18", 20.0, .3), (-1, 101, "C", "2026-12-04", 1.0, .25))
    g = graph.trade_graph(near, NOW, rng=None)
    left, right = 100 - g["view"][0], g["view"][1] - 100
    assert left > 18 and right >= .34 * left


def test_a_short_puts_breakeven_below_its_strike_is_on_screen():
    assert graph.trade_graph(PUT, NOW, rng=None)["view"][0] < 89


def test_the_worst_column_still_looks_ten_percent_each_way():
    for t in ALL:
        a, b = graph.trade_graph(t, NOW, days=7, rng=None), graph.trade_graph(t, NOW, days=7, rng=.10, n=401)
        for k in ("today", "dated", "expiry"):
            assert a["worst"][k]["pnl"] == pytest.approx(b["worst"][k]["pnl"], rel=.02, abs=15), k
            assert abs(a["worst"][k]["move"]) <= .10 + 1e-9


def test_a_plain_range_is_drawn_as_before():
    g = graph.trade_graph(WIDE, NOW, rng=.1)
    assert len(g["xs"]) == graph.N_POINTS and "view" not in g and g["xs"][0] == -.1


def test_two_trades_in_one_frame_share_their_prices():
    a, b = model.prep(PUT, NOW), model.prep(trade("XYZ", 100.0, (-1, 70, "P", "2027-03-19", 3.0, .7)), NOW)
    over = graph.frame([a, b], NOW)
    x, y = (graph.trade_graph(t, NOW, rng=None, over=over) for t in (a, b))
    assert x["levels"] == y["levels"] and x["view"] == y["view"] and x["view"][0] < 70


def test_the_phone_gets_every_strike_and_both_ends():
    g = graph.trade_graph(WIDE, NOW, rng=None)
    i = graph.thin(g["levels"], g["view"], [5900, 5600, 5100, 99999], 41)
    got = [g["levels"][k] for k in i]
    assert len(i) < 70 and i == sorted(set(i)) and got[0] == g["levels"][0] and got[-1] == g["levels"][-1]
    assert all(any(math.isclose(k, x, abs_tol=1e-3) for x in got) for k in (5900, 5600, 5100))
    assert sum(g["view"][0] - 1e-6 <= x <= g["view"][1] + 1e-6 for x in got) >= 41
    assert graph.thin([], None, [], 41) == []


def test_a_volatility_shift_reaches_later_options_less():
    cal = trade("XYZ", 100.0, (-1, 100, "C", "2026-12-18", 3.0, .30), (1, 100, "C", "2027-11-19", 12.0, .30))
    even, term = (graph.trade_graph(cal, NOW, dv=0.10, term=x) for x in (False, True))
    mid = len(even["xs"]) // 2
    assert "vol_shift" not in even and term["today"][mid] < even["today"][mid]        # the far option no longer gains all ten points
    near, far = term["vol_shift"]
    assert near == {"expiry": "2026-12-18", "pts": 10.0} and far["pts"] == pytest.approx(10 * math.sqrt(30 / 353), abs=0.05)
    still = [graph.trade_graph(cal, NOW, term=x) for x in (False, True)]
    assert still[0]["today"] == still[1]["today"] and "vol_shift" not in still[1]      # no shift: nothing changes
    book = graph.book_move([cal], NOW, dv=0.10, term=True)
    assert book["total"]["today"] == pytest.approx(term["today"])


# ------------------------------------------------------------------ the Greeks under the graph (C18)
def test_the_greek_lines_meet_the_figures_at_todays_price_and_go_flat_far_away():
    from datetime import datetime, timedelta

    from trading_hub.core import clock
    from trading_hub.risk import greeklines
    from trading_hub.risk import model as M  # noqa: N812
    now = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)
    legs = [{"qty": 1, "strike": 100.0, "right": "C", "vol": .3, "exp_at": now + timedelta(days=40)}, {"qty": -2, "strike": 110.0, "right": "P", "vol": .28, "exp_at": now + timedelta(days=12)}]
    one, later = greeklines.lines(legs, [20.0, 104.0, 400.0], 104.0, [0, 5], now)
    want = M.greeks({"legs": legs, "spot": 104.0}, now)
    for k in greeklines.NAMES:
        assert abs(one[k][1] - want[k]) < 1e-3 * max(1, abs(want[k])), k
    assert abs(one["gamma"][0]) < 1e-3 and abs(one["vega"][2]) < 1 and abs(one["delta"][0] - 200) < 1 and later["days"] == 5
    assert greeklines.lines(legs, [109.0, 111.0], 104.0, [400], now)[0]["days"] == 400      # past the first expiry it stops there


def test_the_greek_route_works_from_a_graph_and_refuses_nonsense():
    from fastapi.testclient import TestClient

    from trading_hub.app import app
    from trading_hub.core import security
    c, h = TestClient(app, base_url="http://localhost:8800"), {"X-Hub-Token": security.TOKEN}
    leg = {"qty": 1, "strike": 100, "right": "C", "vol": .3, "exp_at": "2027-06-18T16:00:00-04:00"}
    body = {"legs": [leg], "levels": [90, 100, 110], "spot": 100, "days": [0, 10]}
    r = c.post("/api/risk/greek-lines", json=body, headers=h)
    assert r.status_code == 200 and [len(x["vega"]) for x in r.json()["lines"]] == [3, 3]
    assert c.post("/api/risk/greek-lines", json=body).status_code == 403
    for bad in ({"legs": []}, {"levels": [1]}, {"legs": [{**leg, "vol": None}]}, {"legs": [{**leg, "exp_at": "2027-06-18"}]}, {"spot": 0}):
        assert c.post("/api/risk/greek-lines", json={**body, **bad}, headers=h).status_code == 422
