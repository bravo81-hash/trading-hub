"""C15 / BUG-82: a risk graph opens on the whole trade and runs on past it, for zooming."""
import math
from datetime import datetime

import numpy as np
import pytest

from trading_hub.core.clock import ET
from trading_hub.risk import graph, greeklines, model, stress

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
    assert near["pts"] == pytest.approx(10 * (30 / 17) ** (1 / 3), abs=0.05) and  far["pts"] == pytest.approx(10 * math.sqrt(30 / 353), abs=0.05)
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


# ------------------------------------------------------------------ second degree Greeks and weighted vega (C20)
def _two(front=30, back=120):
    from datetime import timedelta
    return [{"qty": -1, "strike": 100.0, "right": "P", "vol": .25, "exp_at": NOW + timedelta(days=front)}, {"qty": 1, "strike": 100.0, "right": "P", "vol": .25, "exp_at": NOW + timedelta(days=back)}]


def test_vega_is_weighted_by_the_square_root_of_thirty_over_the_days_left():
    from datetime import timedelta

    from trading_hub.risk import greeklines
    g = greeklines.at_spot(_two(), 100.0, NOW)
    near, far = g["by_expiry"]
    assert near["weight"] == 1 and far["weight"] == pytest.approx(.5, abs=1e-3)                    # his own example: 30 over 120
    assert near["wvega"] == pytest.approx(near["vega"]) and far["wvega"] == pytest.approx(far["vega"] / 2, rel=1e-3)
    assert g["wvega"] == pytest.approx(near["wvega"] + far["wvega"])
    raw = near["vega"] + far["vega"]
    assert raw > 9 and abs(g["wvega"]) < .1 * raw                         # a calendar that looks long vega is close to none
    w = lambda d: model.weight(NOW + timedelta(days=d), NOW)  # noqa: E731
    assert [round(w(d), 1) for d in (7, 14, 30)] == [1.6, 1.3, 1.0]                               # what the hub's recorded days showed
    assert w(1 / 12) == pytest.approx(30 ** (1 / 3))                                              # never nearer than a day


def test_second_degree_greeks_are_what_the_first_ones_change_by():
    from datetime import timedelta

    from trading_hub.risk import greeklines
    legs = [{"qty": 2, "strike": 95.0, "right": "P", "vol": .3, "exp_at": NOW + timedelta(days=45)}, {"qty": -1, "strike": 108.0, "right": "C", "vol": .22, "exp_at": NOW + timedelta(days=20)}]
    at = lambda dv=0.0, days=0: model.greeks({"legs": [{**x, "vol": x["vol"] + dv} for x in legs], "spot": 101.0}, NOW + timedelta(days=days))  # noqa: E731
    g = at()
    assert g["vanna"] == pytest.approx((at(.001)["delta"] - at(-.001)["delta"]) / .2, rel=1e-3)
    assert g["vomma"] == pytest.approx((at(.001)["vega"] - at(-.001)["vega"]) / .2, rel=.03)
    assert g["charm"] == pytest.approx(at(days=1)["delta"] - g["delta"], abs=1e-3)
    one = greeklines.lines(legs, [80.0, 101.0], 101.0, [0], NOW)[0]
    assert all(one[k][1] == pytest.approx(g[k], rel=1e-3) for k in greeklines.SECOND)


def test_an_expired_option_has_no_second_degree_greeks():
    from trading_hub.risk import greeklines
    legs = [{**x, "exp_at": NOW} for x in _two()]
    g = greeklines.at_spot(legs, 104.0, NOW)
    assert all(g[k] == 0 for k in greeklines.SECOND)


def test_the_graph_and_the_book_carry_them():
    g = graph.trade_graph(WIDE, NOW, rng=None)
    assert 0 < g["sd"] < 6700 and g["greeks"]["by_expiry"][0]["expiry"] == "2027-01-22"
    book = graph.book_move([WIDE, RUT, LEAP], NOW)
    assert book["wvega"] == pytest.approx(sum(graph.trade_graph(t, NOW)["greeks"]["wvega"] for t in (WIDE, RUT, LEAP)))
    assert book["wvega"] == pytest.approx(sum(x["wvega"] for x in book["vega_by_expiry"])) and [x["expiry"] for x in book["vega_by_expiry"]] == ["2027-01-15", "2027-01-22", "2028-01-21"]


def test_an_index_trades_volatility_moves_with_the_price_and_its_greeks_stay_as_tws_has_them():
    put = trade("SPX", 6000.0, (-1, 5700, "P", "2027-01-15", 40.0, .18))
    still, moves = (graph.trade_graph(put, NOW, rng=0.1, follow=x) for x in (False, True))
    i = min(range(len(still["xs"])), key=lambda k: abs(still["xs"][k] + 0.05))
    mid = len(still["xs"]) // 2
    assert moves["follow"] and not still["follow"] and moves["today"][mid] == pytest.approx(still["today"][mid]) and moves["today"][i] < still["today"][i] < 0
    assert moves["expiry"] == pytest.approx(still["expiry"])                                      # at expiry only the strike counts
    assert moves["greeks"]["delta"] == pytest.approx(still["greeks"]["delta"]) and moves["greeks"]["gamma"] == pytest.approx(still["greeks"]["gamma"])
    whole = [stress.Book([put], NOW).usual(np.array([still["xs"][i]]))[0, 0], moves["today"][i] - moves["today"][mid]]
    assert whole[0] == pytest.approx(whole[1], abs=1)                                             # the same loss as on the Stress test
    stock = trade("XYZ", 100.0, (-1, 95, "P", "2027-01-15", 2.0, .30))
    assert not graph.trade_graph(stock, NOW, follow=True)["follow"]                               # a stock's volatility was never measured


def test_greek_lines_hold_volatility_still_at_the_level_it_has_at_each_price():
    t = model.prep(trade("SPX", 6000.0, (-1, 5700, "P", "2027-01-15", 40.0, .18)), NOW)
    tied = model.follow(t["legs"], "SPX", 6000.0)
    a, b = (greeklines.lines(x, [5700.0, 6000.0], 6000.0, [0], NOW)[0] for x in (t["legs"], tied))
    assert b["delta"][1] == pytest.approx(a["delta"][1]) and b["gamma"][0] != pytest.approx(a["gamma"][0], rel=1e-2)
    up = model.vol_at(tied[0], 5700.0, NOW)
    assert up == pytest.approx(.18 + .0065 * 5 * model.weight(tied[0]["exp_at"], NOW))
    assert b["gamma"][0] == pytest.approx(greeklines.lines([{**t["legs"][0], "vol": up}], [5700.0, 6000.0], 6000.0, [0], NOW)[0]["gamma"][0])
