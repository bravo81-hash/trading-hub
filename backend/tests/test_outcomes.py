"""Likely results of the whole book (C22) and the hedge finder on the same cases (C23)."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

import numpy as np
import pytest
from fastapi.testclient import TestClient

from trading_hub import state
from trading_hub.app import app
from trading_hub.core import calendar, clock, pricing
from trading_hub.risk import exposure, hedgefind, inputs, outcomes

client = TestClient(app, base_url="http://localhost:8800")
NOW = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)
KS = [4000.0 + 50 * i for i in range(90)]


def smile(d: date):
    return [KS, [max(0.10, 0.16 + 0.35 * (7000 - k) / 7000) for k in KS]]


SMILES = {"SPX": {d.strftime("%Y%m%d"): smile(d) for d in (calendar.monthly_settlement(2027, m) for m in (1, 2, 3, 4, 5))}}


def leg(qty, strike, right="P", expiry="2027-01-15", **k):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "root": "X", "open_price": 3.0, "mark": {"mid": 60.0, "iv": .2, "quote": "live", "src": "bid/ask mid"}, **k}


def trade(tid, legs, und="SPX", spot=7000.0, account="MGN", **k):
    return {"id": tid, "name": tid, "account": account, "underlying": und, "strategy": None, "opened": "2026-11-02T15:45:00-05:00", "spot": spot, "margin": 1000.0, "legs": legs, **k}


def held(sym, usd, account="MGN"):
    return {"id": f"held:{account}:{sym}:STK", "name": f"{sym} shares", "account": account, "underlying": sym, "kind": "STK", "qty": 1, "px": abs(usd), "usd": usd}


def data(*trades, **k):
    return inputs.validate({"trades": list(trades), "spx": 7000.0, "vix": 16.0, "smiles": SMILES,
                            "margins": {"MGN": {"nav": 150_000.0, "rate": 1.5, "excess": 75_000.0}, "SMSF": {"nav": 90_000.0, "rate": 1.5, "excess": 30_000.0}}, **k})


@pytest.fixture(scope="module")
def past():
    """1,600 days of made-up closes: a calm half and a wild half, the VIX up when the index is down."""
    rng, day = np.random.default_rng(4), date(2020, 1, 2)
    spx, vix, rut, s, r, xs = {}, {}, {}, 3000.0, 1500.0, []
    for i in range(1600):
        level = 12.0 if i < 800 else 32.0
        x = rng.normal(0.0002, level / 1600)
        xs.append(x)
        s, r, d = s * (1 + x), r * (1 + 1.2 * x), (day + timedelta(days=i)).isoformat()
        spx[d], vix[d], rut[d] = s, level - 150 * sum(xs[-5:]), r
    return spx, vix, rut


# ------------------------------------------------------------------ the cases
def test_a_past_move_is_sized_to_todays_vix(past):
    spx, vix, _ = past
    c, why = outcomes.cases(spx, vix, None, 16.0, "day")
    ds = sorted(spx)
    assert why is None and len(c.move) == 1599 and c.dates[0] == ds[1]
    assert c.move[900] == pytest.approx((spx[ds[901]] / spx[ds[900]] - 1) * 16 / vix[ds[900]])
    assert c.dvix[900] == pytest.approx((vix[ds[901]] - vix[ds[900]]) / 100 * 16 / vix[ds[900]])
    assert np.std(c.move[:790]) == pytest.approx(np.std(c.move[810:]), rel=.12)          # calm and wild days count alike once sized
    twice, _ = outcomes.cases(spx, vix, None, 32.0, "day")
    assert twice.move == pytest.approx(2 * c.move) and np.isnan(c.rut).all()


@pytest.mark.parametrize("vix_now", [None, 0, float("nan")])
def test_without_a_vix_or_enough_days_it_says_so_and_shows_no_number(past, vix_now):
    spx, vix, rut = past
    r = outcomes.build(data(trade("p", [leg(-1, 6600)]), vix=vix_now), NOW, spx, vix, rut)
    assert r["status"] == "missing" and "VIX" in r["why"] and "views" not in r
    few = dict(list(spx.items())[:500])
    assert "1000 days" in outcomes.build(data(trade("p", [leg(-1, 6600)])), NOW, few, vix, rut)["why"]


# ------------------------------------------------------------------ the page's answer
def test_the_bad_end_is_the_worst_twentieth_and_the_trades_add_up_to_it(past):
    d = data(trade("puts", [leg(-2, 6600)]), trade("hedge", [leg(1, 6500)]), trade("super", [leg(-1, 6500)], account="SMSF"), held=[held("SPY", 20_000.0)])
    r = outcomes.build(d, NOW, *past)
    v = r["views"]["All"]
    assert set(r["views"]) == {"All", "MGN", "SMSF"} and set(r["views"]["SMSF"]["by"]) == {"super"}
    assert v["bad"] < v["in20"] < v["low"] < v["mid"] < v["high"] <= v["top"]
    assert sum(x[0] for x in v["by"].values()) == pytest.approx(v["bad"], abs=4) and v["by"]["hedge"][0] > 0 > v["by"]["puts"][0]
    assert sum(v["parts"].values()) == pytest.approx(v["bad"]) and v["parts"]["price"] < 0 and v["parts"]["vol"] < 0 < v["parts"]["time"]
    assert sum(v["hist"]["count"]) == r["n"] == 1595 and v["market"]["move"] < 0 and v["market"]["down"] == 1
    c, _ = outcomes.cases(*past, 16.0, "week")
    b, _ = outcomes.book_of(d, NOW)
    tot = c.run(b).sum(axis=1)
    assert v["bad"] == pytest.approx(np.sort(tot)[:round(.05 * len(tot))].mean()) and v["won"] == pytest.approx((tot > 0).mean())


def test_a_longer_span_is_wider(past):
    d = data(held=[held("SPY", 100_000.0)])
    bad = [outcomes.build(d, NOW, *past, span=s)["views"]["All"]["bad"] for s in outcomes.SPANS]
    assert bad[2] < bad[1] < bad[0] < 0


def test_a_trade_without_a_price_is_named_never_counted_as_nothing(past):
    d = data(trade("puts", [leg(-1, 6600)]), trade("blind", [leg(-1, 100)], "XYZ", None))
    r = outcomes.build(d, NOW, *past)
    assert [s["name"] for s in r["skipped"]] == ["blind"] and set(r["views"]["All"]["by"]) == {"puts"}
    only = outcomes.build(data(trade("blind", [leg(-1, 100)], "XYZ", None)), NOW, *past)
    assert only["status"] == "missing" and "price" in only["why"]


# ------------------------------------------------------------------ hedges
@pytest.fixture(scope="module")
def found(past):
    d = data(trade("puts", [leg(-3, 6500)]), trade("super", [leg(-1, 6500)], account="SMSF"), held=[held("SPY", 60_000.0)])
    return hedgefind.build(d, NOW, *past, iv_day="2026-11-30")


def test_each_size_helps_more_than_the_one_before_and_costs_in_a_usual_month(found):
    a, idle = found["accounts"]["MGN"], {t["id"]: t["idle"] for t in found["tools"] if "idle" in t}
    assert {"put", "far", "spread", "mes"} <= set(a["sizes"]) and a["down"] == 1
    for t, rows in a["sizes"].items():
        bads = [r[1] for r in rows]
        assert bads == sorted(bads) and all(b > a["bad"] for b in bads), t
    assert idle["put"] > idle["far"] > 0 and idle["put"] > idle["spread"] and idle["mes"] == 0
    assert a["sizes"]["put"][0][2] < a["mid"]
    assert a["sizes"]["call"] == a["sizes"]["callspread"] == a["sizes"]["meslong"] == []         # it fears a fall: nothing for a rise


def test_one_unit_is_a_tenth_of_an_spx_option_that_all_three_list(found):
    put, spread, crash = (next(t for t in found["tools"] if t["id"] == i) for i in ("put", "spread", "crash"))
    assert put["price"] == pytest.approx(10 * put["legs"][0]["price"]) and put["legs"][0]["strike"] == 6650
    assert spread["price"] == pytest.approx(10 * (spread["legs"][0]["price"] - spread["legs"][1]["price"])) and [x["qty"] for x in spread["legs"]] == [1, -1]
    for t in (put, spread, crash):
        e = date.fromisoformat(t["legs"][0]["expiry"])
        assert e == calendar.monthly_settlement(e.year, e.month) and all(x["strike"] % 50 == 0 for x in t["legs"])
    assert 45 <= (date.fromisoformat(put["legs"][0]["expiry"]) - NOW.date()).days <= 100 < (date.fromisoformat(crash["legs"][0]["expiry"]) - NOW.date()).days


def test_no_size_needs_more_than_the_account_has_spare(past, found):
    need = {t["id"]: t["need"] for t in found["tools"] if "need" in t}
    for a in ("MGN", "SMSF"):
        for t, rows in found["accounts"][a]["sizes"].items():
            assert all(r[0] * need[t] <= found["accounts"][a]["excess"] for r in rows), (a, t)
    poor = {"MGN": {"nav": 150_000.0, "rate": 1.5, "excess": 1500.0}}
    a = hedgefind.build(data(trade("puts", [leg(-3, 6500)]), margins=poor), NOW, *past, iv_day="2026-11-30")["accounts"]["MGN"]
    assert a["excess"] == 1000 and a["sizes"]["mes"] == [] and "mes" in a["tight"]
    unknown = hedgefind.build(data(trade("puts", [leg(-3, 6500)]), margins={}), NOW, *past, iv_day="2026-11-30")["accounts"]["MGN"]
    capped = hedgefind.build(data(trade("puts", [leg(-3, 6500)]), margins={"MGN": {"nav": 1500.0, "rate": 1.5}}), NOW, *past, iv_day="2026-11-30")["accounts"]["MGN"]
    assert capped["excess"] is None and capped["sizes"]["mes"] == [] and "mes" in capped["tight"]       # its whole net value is the outer limit
    # nothing can be cut without that either: the page and the phone say so beside the size (hedgeFind.unsure)
    assert unknown["excess"] is None and unknown["sizes"]["mes"] and unknown["tight"] == []


def test_a_hedge_with_a_sold_leg_needs_all_it_can_lose():
    L = lambda qty, k, r="P": {"qty": qty, "strike": k, "right": r}  # noqa: E731
    assert hedgefind._most([L(1, 6650)], 900.0) == 900                                    # a bought put: its price
    assert hedgefind._most([L(1, 6650), L(-1, 5950)], 600.0) == 600                       # a spread: its price
    assert hedgefind._most([L(-1, 6700), L(2, 6000)], -500.0) == 10 * 700 - 500           # money coming in, and still 6,500 to lose
    assert hedgefind._most([L(-2, 7200, "C"), L(1, 7000, "C")], 100.0) == float("inf")    # more calls sold than bought


def test_a_size_that_makes_the_other_reading_worse_is_not_offered():
    tot, tool = np.linspace(-1000.0, 1000.0, 100), {"lots": range(1, 9), "need": 0.0, "case": np.linspace(50.0, 0.0, 100)}
    assert len(hedgefind.sizes(tot, tool, tot)) == 8
    assert hedgefind.sizes(tot, {**tool, "full": -tool["case"]}, tot) == []


def test_the_finder_names_what_ends_inside_the_month_for_each_account(past):
    d = data(trade("soon", [leg(-1, 6500, expiry="2026-12-18")]), trade("late", [leg(-1, 6500)], account="SMSF"))
    got = {a: v["ends"] for a, v in hedgefind.build(d, NOW, *past, iv_day="2026-11-30")["accounts"].items()}
    assert got == {"All": ["soon"], "MGN": ["soon"], "SMSF": []}
    assert "still to come" in next(t for t in hedgefind.build(d, NOW, *past, iv_day="2026-12-02")["tools"] if t["id"] == "put")["why"]


def test_the_phone_marks_what_ends_inside_the_month_not_only_the_week(past):
    from trading_hub.phone import payload
    d = data(trade("puts", [leg(-1, 6600, expiry="2026-12-18")]))
    o = payload._outcomes({"risk/outcomes": outcomes.build(d, NOW, *past), "risk/outcomes?span=month": outcomes.build(d, NOW, *past, span="month")})
    assert o["week"]["ends"] == [] and o["month"]["ends"] == ["puts"]


def test_the_whole_vix_change_stands_beside_the_measured_one(found):
    a = found["accounts"]["MGN"]
    assert a["full"] < a["bad"] and all(len(r) == 4 and r[3] > a["full"] for r in a["sizes"]["put"])


def test_an_option_that_ends_inside_the_span_is_marked(past):
    d = data(trade("soon", [leg(-1, 6600, expiry="2026-12-04")]), trade("later", [leg(-1, 6600)]))
    ends = lambda span: {i["id"]: i["ends"] for i in outcomes.build(d, NOW, *past, span=span)["items"]}  # noqa: E731
    assert ends("week") == {"soon": True, "later": False} and ends("day")["soon"] is False


def test_the_smsf_is_offered_nothing_that_is_sold(found):
    s, both = found["accounts"]["SMSF"], found["accounts"]["All"]
    assert s["smsf"] and set(s["sizes"]) == {"put", "far", "crash", "call", "sh"}
    assert both["place"] == "MGN" and "sh" not in both["sizes"] and "mes" in both["sizes"]


def test_the_starting_budget_is_a_quarter_of_what_time_earns_but_at_most_a_twentieth_of_net_value_a_year(past):
    small = hedgefind.build(data(trade("a", [leg(-1, 6000)])), NOW, *past)["accounts"]["MGN"]
    big = hedgefind.build(data(trade("a", [leg(-20, 6500)])), NOW, *past)["accounts"]["MGN"]
    assert small["budget"] == pytest.approx(.25 * small["theta"]) and big["budget"] == pytest.approx(.05 * 100_000 / 365) and big["budget"] < .25 * big["theta"]
    long = hedgefind.build(data(trade("a", [leg(1, 7000)]), margins={}), NOW, *past)["accounts"]["MGN"]
    assert long["theta"] < 0 and long["budget"] is None and long["nav"] is None


def test_a_book_that_fears_a_rise_gets_calls(past):
    a = hedgefind.build(data(trade("calls", [leg(-2, 7300, "C")])), NOW, *past, iv_day="2026-11-30")["accounts"]["MGN"]
    assert a["sizes"]["call"] and a["sizes"]["meslong"] and not a["sizes"]["put"] and not a["sizes"]["mes"] and a["down"] == 0


@pytest.mark.parametrize("change,iv_day,say", [({"smiles": {}}, "2026-11-30", "no recorded SPX option prices"), ({}, None, "no recorded SPX option prices"), ({}, "2026-10-01", "refresh them first"), ({"spx": None}, None, "no SPX price")])
def test_an_option_without_a_fresh_price_is_named_with_the_reason(past, change, iv_day, say):
    r = hedgefind.build(data(trade("nvda", [leg(-1, 180)], "NVDA", 200.0), **change), NOW, *past, iv_day=iv_day)
    put = next(t for t in r["tools"] if t["id"] == "put")
    assert say in put["why"] and "price" not in put and "put" not in r["accounts"]["MGN"]["sizes"]


def test_the_routes_answer_and_refuse_a_span_they_do_not_know():
    for p in ("outcomes", "hedges"):
        assert client.get(f"/api/risk/{p}?span=year").status_code == 422
        r = client.get(f"/api/risk/{p}").json()
        assert r["status"] in ("ok", "missing") and (r["status"] == "ok" or r.get("why") or r.get("message"))
    assert state.get() is not None


def test_the_phone_gets_the_same_numbers_or_the_reason_there_are_none(past, found):
    from trading_hub.phone import payload
    week = outcomes.build(data(trade("puts", [leg(-1, 6600)])), NOW, *past)
    raw = {"risk/outcomes": week, "risk/outcomes?span=month": {"status": "missing", "why": "no VIX"}, "risk/hedges": found}
    o, h = payload._outcomes(raw), payload._hedges(raw)
    assert o["week"]["views"]["All"]["bad"] == pytest.approx(week["views"]["All"]["bad"], abs=1) and o["month"] == {"status": "missing", "why": "no VIX"} and o["items"][0]["id"] == "puts"
    assert h["accounts"]["MGN"]["sizes"] == found["accounts"]["MGN"]["sizes"] and [t["id"] for t in h["tools"]] == [t["id"] for t in found["tools"]]
    assert payload._hedges({})["status"] == "missing" and payload._outcomes({})["week"]["status"] == "missing"
    c = payload._closing({"story/closing": {"status": "ok", "trades": [{"key": str(i), "kept": None} for i in range(200)]}})
    assert c["n"] == 200 and len(c["trades"]) == 150


def test_the_risk_graph_starts_from_the_stress_book_and_a_future_is_a_straight_line(found):
    r = found
    assert r["risk_moves"] == list(exposure.STEPS) and r["risk_days"][0] == 0 and 30 in r["risk_days"]
    j, a = r["risk_moves"].index(0), r["accounts"]["MGN"]
    assert len(a["risk"]) == len(r["risk_days"]) and a["risk"][0][j] == 0 and a["risk"][2][j] > 0          # sold puts: nothing today, time in a month
    tools = {t["id"]: t for t in r["tools"] if t.get("price") is not None}
    put, mes = tools["put"]["risk"], tools["mes"]["risk"]
    assert put[0][0] > 0 and put[0][j] == 0 and put[2][j] < 0 and put[2][-1] >= -tools["put"]["price"] - 1          # a bought put never loses more than its price
    assert mes[0] == mes[-1] and mes[0][j] == 0 and mes[0][j + 5] == -mes[0][j - 5] < 0


def test_the_phone_has_the_risk_graph_of_today_and_in_a_month(found):
    from trading_hub.phone import payload
    x = payload.shape({"risk/hedges": found})["hedges"]
    k = found["risk_days"].index(30)
    assert x["risk_days"] == [0, 30] and x["accounts"]["MGN"]["risk"] == [found["accounts"]["MGN"]["risk"][i] for i in (0, k)]
    assert next(t for t in x["tools"] if t["id"] == "mes")["risk"][1] == next(t for t in found["tools"] if t["id"] == "mes")["risk"][k]


def test_a_hedge_is_priced_from_the_forward_its_volatility_belongs_to():
    """BUG-170, seen on the real book: from the index alone the puts came out 12 to 18% too dear and the calls 16 to 25% too cheap."""
    carry = {e: 0.035 for e in SMILES["SPX"]}
    d = data(trade("puts", [leg(-2, 6600)]), carry=carry)
    c = NS(run=lambda b, full=False: np.zeros((1, len(b.trades))), move=np.zeros(1))
    got, plain = ({t["id"]: t for t in hedgefind._tools(x, NOW, c, "2026-11-30")} for x in (d, {**d, "carry": {}}))
    for tid in ("put", "far", "call", "crash"):
        lg = got[tid]["legs"][0]
        years = (calendar.expiry_datetime(date.fromisoformat(lg["expiry"]), am_settled=False) - NOW).total_seconds() / (365 * 86400)
        want = pricing.bs_price(7000 * math.exp(0.035 * years), lg["strike"], years, 0, 0, lg["iv"], lg["right"])
        assert lg["price"] == pytest.approx(want, abs=0.01), tid
        assert (lg["price"] < plain[tid]["legs"][0]["price"]) == (lg["right"] == "P") and lg["iv"] == plain[tid]["legs"][0]["iv"]
    a, b = exposure._put(d, 7000.0, NOW, "2026-11-30")[0], exposure._put({**d, "carry": {}}, 7000.0, NOW, "2026-11-30")[0]
    assert a["cost"] < b["cost"] and a["iv"] == b["iv"]
