"""The Modeler (G22): what is read from TWS or Yahoo, the ready-made structures, the figures, and its tickets' prices."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from trading_hub import state, ticket_prices
from trading_hub.api import modeler as api
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.market import chain as MC
from trading_hub.modeler import chain as C
from trading_hub.modeler import figures as F
from trading_hub.modeler import shapes as S
from trading_hub.risk import inputs

NOW = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)
SET = {"options": {}}
H = {"X-Hub-Token": security.TOKEN}
client = TestClient(app, base_url="http://localhost:8800")


def demo(ticker="XYZ", spot=100.0, iv=.30, days=(35, 70)):
    ch = C.open_demo(ticker, spot, iv, NOW)
    for d in days:
        e = C.near(ch["listed"], d, NOW.date())
        C.add_demo(ch, C.wants_of(ch, e, NOW), SET, NOW)
        ch["strips"][e] = sorted({w[1] for w in C.wants_of(ch, e, NOW)})
    return ch


def legs(*x):
    return [{"qty": q, "strike": k, "right": r, "expiry": e} for q, k, r, e in x]


# ------------------------------------------------------------------ TWS and Yahoo
class Tws:
    """Stands in for market.chain.TwsChain: one price, a plain and an adjusted class, and quotes for what is listed."""
    asked: list = []
    spot = 100.0

    def __init__(self, tws):
        self.live = {"XYZ": True, "SPX": True}

    async def index_spot_and_params(self, sym, exchange):
        exps = ["20261218", "20270115", "20270219"]
        return self.spot, [{"trading_class": "XYZ", "expirations": exps, "strikes": [float(k) for k in range(20, 300)]},
                           {"trading_class": "2XYZ", "expirations": ["20261218"], "strikes": [33.0]}]

    async def option_params_for(self, sym):
        ks = [float(k) for k in range(3000, 9000, 25)]
        return 6000.0, {"20270115": ("SPX", ks, "20270114"), "20270122": ("SPXW", ks, "20270122")}

    async def level(self, sym):
        return self.spot

    async def quotes(self, sym, grid):
        type(self).asked.append(list(grid))
        return [{"expiry": e, "strike": k, "right": r, "bid": 2.0, "ask": 2.2, "mid": 2.1, "ib_iv": .30, "delta": .4, "trading_class": cls, "mdt": 1} for e, k, r, cls in grid if k != 101.0]


@pytest.fixture
def tws(monkeypatch):
    Tws.asked, Tws.spot = [], 100.0
    monkeypatch.setattr(MC, "TwsChain", Tws)


def test_tws_is_asked_only_for_the_strikes_worth_looking_at(tws):
    ch = asyncio.run(C.open_tws(None, "XYZ", SET, NOW))
    assert ch["source"] == "tws" and ch["live"] and sorted(ch["listed"]) == ["2026-12-18", "2027-01-15", "2027-02-19"]
    assert ch["iv"] == .30 and [len(x) for x in Tws.asked] == [2]                       # the at-the-money pair, for the volatility
    assert all(v["cls"] == "XYZ" and 45 <= min(v["strikes"]) and max(v["strikes"]) <= 180 for v in ch["listed"].values())      # not the adjusted class
    want = C.wants_of(ch, "2027-01-15", NOW)
    assert 16 <= len(want) <= 2 * len(C.DELTAS)
    asyncio.run(C.add_tws(None, ch, want, SET, NOW))
    assert all(ch["quotes"][w]["mid"] == 2.1 for w in want if w[1] != 101.0)


def test_a_contract_tws_does_not_answer_for_is_missing_and_not_asked_forever(tws):
    ch = asyncio.run(C.open_tws(None, "XYZ", SET, NOW))
    w = [("2027-01-15", 101.0, "C"), ("2027-03-19", 100.0, "C")]                         # no quote, and an expiry that isn't listed
    asyncio.run(C.add_tws(None, ch, w, SET, NOW))
    assert [ch["quotes"][x]["mid"] for x in w] == [None, None] and C.missing(ch, w) == []


def test_the_index_monthly_is_asked_for_on_its_last_trading_day(tws):
    ch = asyncio.run(C.open_tws(None, "SPX", SET, NOW))
    assert ch["listed"]["2027-01-15"]["cls"] == "SPX" and ch["listed"]["2027-01-22"]["cls"] == "SPXW"
    asyncio.run(C.add_tws(None, ch, [("2027-01-15", 6000.0, "P")], SET, NOW))
    assert Tws.asked[-1] == [("20270114", 6000.0, "P", "SPX")] and ch["quotes"][("2027-01-15", 6000.0, "P")]["cls"] == "SPX"


def test_prices_are_read_again_when_minutes_old_in_the_session_only(tws):
    ch = asyncio.run(C.open_tws(None, "XYZ", SET, NOW))
    w = next(iter(ch["quotes"]))
    assert C.old(ch, [w], NOW + timedelta(minutes=2)) == [] and C.old(ch, [w], NOW + timedelta(minutes=4)) == [w]
    assert C.old(ch, [w], NOW + timedelta(days=1)) == [w]


class Yahoo:
    def __init__(self, _):
        self.fast_info, self.options = {"last_price": 100.0}, ("2026-12-18", "2027-01-15", "2027-02-19")

    def option_chain(self, e):
        rows = [{"strike": float(k), "bid": 1.0, "ask": 1.1, "lastPrice": 1.0, "impliedVolatility": .3} for k in (20, *range(80, 121))]
        frame = SimpleNamespace(to_dict=lambda _: rows)
        return SimpleNamespace(calls=frame, puts=frame)


def test_yahoo_sends_an_expiry_whole_and_is_never_called_live():
    ch = C.open_yahoo("XYZ", NOW, SimpleNamespace(Ticker=Yahoo))
    assert ch["source"] == "yahoo" and not ch["live"] and ch["iv"] > 0
    e = "2027-01-15"
    assert ch["listed"][e]["strikes"][0] == 80 and ch["listed"]["2027-02-19"]["strikes"] == []       # not read yet; 20 is out of reach
    assert C._class_is("SPXW261218C05000000", "SPXW") and not C._class_is("SPX261218C05000000", "SPXW")


def test_expiries_prefer_a_monthly_and_the_index_rule_wants_a_friday():
    listed = ["2027-01-06", "2027-01-08", "2027-01-13", "2027-01-15"]
    assert C.pick_expiry(listed, 24, 60, 35, NOW.date()) == "2027-01-15"
    assert C.pick_expiry(listed, 24, 60, 36, NOW.date(), friday=True) == "2027-01-08"
    assert C.pick_expiry(listed, 90, 120, 100, NOW.date()) is None


# ------------------------------------------------------------------ structures
@pytest.mark.parametrize("shape", list(S.STOCK))
def test_every_stock_structure_builds_and_keeps_its_name(shape):
    ch = demo(days=(17, 35, 75, 130, 420))
    got = S.build(ch, shape, NOW)
    assert [x["qty"] for x in got] == [x[0] for x in S.STOCK[shape][4]]
    want = {"bull_call": "call_spread", "csp": "short_put", "bull_put": "put_spread"}.get(shape, shape)
    kind = S.strategy_of("XYZ", got, shape)
    assert kind == (shape if S.STOCK[shape][2] else "custom"), want


def test_a_structure_with_no_expiry_says_so():
    ch = demo()
    ch["listed"] = {e: v for e, v in ch["listed"].items() if C.dte(e, NOW.date()) < 60}
    with pytest.raises(S.NoShape, match="needs an expiry 110 to 150 days away"):
        S.build(ch, "diagonal", NOW)


def test_a_changed_shape_stops_being_the_card():
    e = "2027-01-15"
    a14 = legs((1, 5900, "P", e), (-2, 5800, "P", e), (1, 5600, "P", e))
    assert S.strategy_of("SPX", a14, "a14") == "a14"
    assert S.strategy_of("SPX", a14[:2], "a14") == "custom" and S.strategy_of("SPX", a14, None) == "custom"


# ------------------------------------------------------------------ figures
def part(ch, *x):
    got = F.added_part(ch, legs(*x), NOW)
    assert isinstance(got, F.Part), got
    return got


def test_a_spreads_best_worst_and_breakeven_are_exact():
    ch = demo()
    e = next(iter(ch["strips"]))
    C.add_demo(ch, [(e, 100.0, "C"), (e, 110.0, "C")], SET, NOW)
    p = part(ch, (1, 100, "C", e), (-1, 110, "C", e))
    cost = ch["quotes"][(e, 100.0, "C")]["mid"] - ch["quotes"][(e, 110.0, "C")]["mid"]
    o = F.outcome([p], p.first, 100.0)
    assert o["max_loss"] == pytest.approx(-100 * cost, abs=.01) and o["max_gain"] == pytest.approx(100 * (10 - cost), abs=.01)
    assert o["breakevens"] == [pytest.approx(100 + cost, abs=.02)]
    assert p.pnl(100.0, NOW) == pytest.approx(0, abs=.01)                                # today's line starts at zero
    assert F.fill(p.legs)["mid"] == pytest.approx(cost, abs=.006) and F.fill(p.legs)["natural"] > cost


def test_a_naked_call_has_no_worst_case_and_a_long_one_no_best():
    ch = demo()
    e = next(iter(ch["strips"]))
    C.add_demo(ch, [(e, 105.0, "C")], SET, NOW)
    for q, side in ((-1, "max_loss"), (1, "max_gain")):
        p = part(ch, (q, 105, "C", e))
        assert F.outcome([p], p.first, 100.0)[side] is None
    assert F.capital(part(ch, (-1, 105, "C", e)).legs, None) == (None, "nothing caps its loss: TWS shows the margin")


def test_an_unread_or_unpriced_leg_is_said_not_guessed():
    ch = demo()
    e = next(iter(ch["strips"]))
    assert "has not been read" in F.added_part(ch, legs((1, 61, "C", e)), NOW)
    ch["quotes"][(e, 61.0, "C")] = C._stamp(C._none(), "XYZ", NOW)
    assert "no bid and ask for 61C" in F.added_part(ch, legs((1, 61, "C", e)), NOW)
    good = next(k[1] for k, q in ch["quotes"].items() if k[0] == e and k[2] == "C" and q["mid"])
    assert F.unquoted(ch, legs((1, good, "C", e), (1, 61, "C", e))) == [{"expiry": e, "strike": 61.0, "right": "C"}]     # BUG-114: the page takes it back


# ------------------------------------------------------------------ the routes
def leg(qty, strike, right, expiry, opened, mid, iv=0.35):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "root": "XYZ", "open_price": opened, "mark": {"mid": mid, "iv": iv, "quote": "live", "src": "bid/ask mid"}}


@pytest.fixture
def book(monkeypatch):
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or NOW))
    t = {"id": "MGN#1", "name": "XYZ diagonal", "account": "MGN", "underlying": "XYZ", "strategy": None, "spot": 100.0, "margin": 1000.0, "one_pnl": 0.0,
         "legs": [leg(1, 85, "C", "2027-06-18", 20.0, 19.0), leg(-1, 105, "C", "2026-12-18", 2.0, .9)]}
    data = {**inputs.validate({"trades": [t]}), "as_of": NOW.isoformat(), "demo": True}
    monkeypatch.setattr(inputs, "current", lambda st: data)
    box = state.get().extras.setdefault("stocks", {})
    box.pop("models", None)
    yield data
    box.pop("models", None)


def post(path, body, code=200):
    r = client.post(f"/api/modeler/{path}", json=body, headers=H)
    assert r.status_code == code, r.text
    return r.json()


def test_a_ticker_opens_with_its_structures_and_held_trades(book):
    assert client.post("/api/modeler/open", json={"ticker": "XYZ"}).status_code == 403
    r = post("open", {"ticker": " xyz "})
    assert r["head"]["ticker"] == "XYZ" and r["head"]["source"] == "demo" and [h["id"] for h in r["held"]] == ["MGN#1"]
    assert {m["key"] for m in r["menu"]} == set(S.STOCK)
    for bad in ("", "a b c", "123", "../x"):
        post("open", {"ticker": bad}, 422)


def test_trades_side_by_side_scale_with_their_lots(book):
    b = post("build", {"ticker": "XYZ", "shape": "bull_call"})["legs"]
    f = post("figures", {"ticker": "XYZ", "account": "MGN", "scenarios": [{"id": "A", "name": "one", "shape": "bull_call", "lots": 1, "legs": b}, {"id": "B", "name": "three", "shape": "bull_call", "lots": 3, "legs": b},
                                                                       {"id": "C", "name": "empty", "legs": []}]})
    a, three, empty = f["scenarios"]
    assert three["figures"]["max_loss"] == pytest.approx(3 * a["figures"]["max_loss"], abs=1) and a["strategy"] == "bull_call"
    assert empty["status"] == "missing" and empty["why"] == "no legs yet"
    assert a["order"]["mode"] == "new" and [x["qty"] for x in three["legs"]] == [1, -1]


def test_changes_on_a_held_trade_show_existing_modeled_and_combined(book):
    roll = legs((1, 105, "C", "2026-12-18"), (-1, 110, "C", "2027-01-15"))
    f = post("figures", {"ticker": "XYZ", "account": "MGN", "base": "MGN#1", "scenarios": [{"id": "A", "name": "roll", "legs": roll}]})
    x, base = f["scenarios"][0], f["base"]
    assert base["graph"]["status"] == x["graph"]["status"] == x["combined"]["graph"]["status"] == "ok"
    assert len(x["combined"]["graph"]["trade"]["legs"]) == 2                              # the short he closes is gone from both
    i = len(base["graph"]["xs"]) // 2
    assert x["combined"]["graph"]["today"][i] == pytest.approx(base["graph"]["today"][i] + x["graph"]["today"][i], abs=.5)
    assert x["order"]["mode"] == "roll" and [len(x["order"][k]) for k in ("off", "on")] == [1, 1]


def test_closing_more_than_he_holds_is_named(book):
    f = post("figures", {"ticker": "XYZ", "base": "MGN#1", "scenarios": [{"id": "A", "name": "x", "legs": legs((2, 105, "C", "2026-12-18"))}]})
    o = f["scenarios"][0]["order"]
    assert o["mode"] == "close" and o["why"] == "you hold 1 of the 105C, not 2"
    post("figures", {"ticker": "ABC", "base": "MGN#1", "scenarios": []}, 422)


def test_too_much_or_broken_input_is_refused(book):
    one = legs((1, 100, "C", "2026-12-18"))
    post("figures", {"ticker": "XYZ", "scenarios": [{"id": str(i), "legs": one} for i in range(5)]}, 422)
    post("figures", {"ticker": "XYZ", "scenarios": [{"id": "A", "legs": legs((1, 100, "X", "2026-12-18"))}]}, 422)
    post("ladder", {"ticker": "XYZ", "expiry": "2031-01-01"}, 422)
    post("build", {"ticker": "XYZ", "shape": "nope"}, 409)


def test_when_neither_source_answers_it_says_so(book, monkeypatch):
    book["demo"] = False
    monkeypatch.setattr(C, "open_yahoo", lambda *a, **k: (_ for _ in ()).throw(LookupError("no price")))

    async def none(*_):
        return None
    monkeypatch.setattr(api.MG, "_read_events", none)
    r = client.post("/api/modeler/open", json={"ticker": "XYZ"}, headers=H)
    assert r.status_code == 502 and "TWS is not connected" in r.json()["detail"] and "no price" in r.json()["detail"]


def test_a_ticket_takes_the_modelers_prices_with_the_oldest_legs_time(book):
    st = state.get()
    b = post("build", {"ticker": "XYZ", "shape": "bull_call"})["legs"]
    ch = st.extras["stocks"]["models"]["XYZ"]
    ch["source"] = "tws"
    k = C.key(b[0]["expiry"], b[0]["strike"], b[0]["right"])
    ch["quotes"][k]["ts"] = (NOW - timedelta(minutes=6)).isoformat()
    body = {"source": "stocks", "symbol": "XYZ", "account": "MGN", "combos": [{"legs": [{**x, "expiry": x["expiry"].replace("-", ""), "tradingClass": "XYZ"} for x in b]}]}
    p = ticket_prices.look_up(st, body)
    assert p["source"] == "tws" and p["ts"] == ch["quotes"][k]["ts"] and p["legs"][0]["mid"] == ch["quotes"][k]["mid"]
    ch["quotes"][k]["mid"] = None                                                       # one leg without a price: the reading doesn't count
    assert ticket_prices.look_up(st, body)["source"] != "tws"
