"""Hold, roll or close a held stock trade (G20): the strikes read, what each does to the trade, and the page's own routes."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.risk import inputs
from trading_hub.stocks import roll, roll_chain, trade_stand as TS

NOW = datetime(2026, 12, 1, 15, 5, tzinfo=clock.ET)
TODAY = NOW.date()
S = {"options": {}}
NONE = {"earnings": None, "dividend": {"status": "none"}}
client = TestClient(app, base_url="http://localhost:8800")
TOKEN = {"X-Hub-Token": security.TOKEN}


def leg(qty, strike, right, expiry, opened, mid, iv=0.35):
    return {"qty": qty, "strike": strike, "right": right, "expiry": expiry, "root": "XYZ", "open_price": opened,
            "mark": {"mid": mid, "iv": iv, "quote": "live", "src": "bid/ask mid"}}


def trade(*legs, spot=100.0, one_pnl=0.0, tid="SMSF#1", **kw):
    t = {"id": tid, "name": "XYZ trade", "account": "SMSF", "underlying": "XYZ", "strategy": None, "spot": spot, "margin": 1000.0, "one_pnl": one_pnl, "legs": list(legs), **kw}
    return inputs.validate({"trades": [t]})["trades"][0]


DIAGONAL = lambda **kw: trade(leg(2, 85, "C", "2027-06-18", 20.0, 19.0), leg(-2, 102, "C", "2026-12-04", 2.0, 0.6), **kw)  # noqa: E731
SHORT_PUT = lambda **kw: trade(leg(-1, 97.5, "P", "2026-12-18", 2.0, 1.6), **kw)  # noqa: E731


def chain(t, spot=None, iv=0.35):
    return roll_chain.demo("XYZ", roll.kind_of(t), t["legs"], spot or t["spot"], iv, S, NOW)


def stand(t, close=None):
    return TS.stand(t, {"close": close or t["spot"], "date": "2026-11-30", "kind": "close"}, NOW, NOW)


def board(t, status="hold", events=NONE, ch=None):
    return roll.board(t, ch or chain(t), stand(t), status, events, NOW)


def find(b, k, e):
    return next(c for c in b["cells"] if (c["strike"], c["expiry"]) == (k, e))


# ------------------------------------------------------------------ which strikes and expiries are read
def test_the_strike_he_is_short_is_always_read_bug_72():
    t = trade(leg(1, 85, "C", "2027-06-18", 20.0, 19.0), leg(-1, 139.5, "C", "2026-12-04", 2.0, 0.6))
    ch = chain(t)
    assert 139.5 in ch["strikes"]                                                  # far from every delta, and not a round strike
    assert all(roll_chain.key(x["expiry"], x["strike"], x["right"]) in ch["quotes"] for x in t["legs"])
    b = board(t, ch=ch)
    assert b["cells"] and b["hold"]["why"] is None


def test_expiries_are_later_than_the_short_and_end_before_the_long():
    fridays = [(TODAY + timedelta(days=i)).isoformat() for i in range(1, 150) if (TODAY + timedelta(days=i)).weekday() == 4]
    got = roll_chain.pick_expiries(fridays, "diagonal", "2026-12-04", "2027-01-08", TODAY)
    assert got == ["2026-12-11", "2026-12-18", "2026-12-25", "2027-01-01"]          # the long call must outlive it by a week
    many = roll_chain.pick_expiries(fridays, "zebra", "2026-12-18", None, TODAY)
    assert len(many) <= roll_chain.MAX_EXPIRIES and "2027-01-15" in many and "2027-02-19" in many     # the monthlies stay in
    assert roll_chain.pick_expiries(["20261211"], "diagonal", "2026-12-04", None, TODAY) == ["2026-12-11"]


def test_a_spread_reads_the_strike_its_other_leg_needs():
    ks = roll_chain.pick_strikes([float(k) for k in range(60, 141)], "put_spread", 100.0, .35, 35, [95.0], 7.0)
    assert 95.0 in ks and sum(k - 7 in ks for k in ks) >= 4


def test_a_quote_with_one_side_is_missing_not_guessed():
    q = roll_chain._quote(None, 1.2, 1.1, .3, None, "C", 100, 100, 30, False, S)
    assert (q["bid"], q["ask"], q["mid"]) == (None, None, None)


# ------------------------------------------------------------------ what a roll does
def test_a_roll_keeps_the_old_shorts_result_and_counts_the_whole_position():
    t = DIAGONAL(one_pnl=-100.0)
    ch = chain(t)
    b = board(t, ch=ch)
    c = next(x for x in b["cells"] if x["ok"] and x["strike"] == 105)
    old, new = ch["quotes"][("2026-12-04", 102.0, "C")], ch["quotes"][(c["expiry"], 105.0, "C")]
    assert c["net"] == pytest.approx(new["mid"] - old["mid"], abs=.011)
    assert c["natural"] == pytest.approx(new["bid"] - old["ask"], abs=.011) and c["natural"] < c["net"]
    assert c["cash"] == pytest.approx(200 * (new["mid"] - old["mid"]), abs=1.01)      # two lots
    assert c["order"] == {"lots": 2, "legs": [{"qty": 1, "strike": 102.0, "right": "C", "expiry": "2026-12-04"}, {"qty": -1, "strike": 105.0, "right": "C", "expiry": c["expiry"]}]}
    p = roll.M.prep(roll.reprice(t, ch), NOW)
    s = next(x for x in p["legs"] if x["qty"] < 0)
    after = roll.after({**t, "legs": p["legs"]}, [s], [(-2, 105.0, "C", c["expiry"])], ch)
    assert after["one_pnl"] == pytest.approx(-100 - 200 * (old["mid"] - 2.0))         # closed short's P&L is kept with the past rolls


def test_the_picks_follow_the_stocks_exit_line_and_pass_every_rule():
    t = DIAGONAL()
    up, down = board(t, "hold"), board(t, "review")
    a, b = (find(x, x["picks"][0]["strike"], x["picks"][0]["expiry"]) for x in (up, down))
    assert .20 <= a["delta"] <= .40 and .55 <= b["delta"] <= .72 and a["strike"] > b["strike"]
    for x in (up, down):
        assert 1 <= len(x["picks"]) <= 3 and all(not n["bad"] for p in x["picks"] for n in find(x, p["strike"], p["expiry"])["notes"])
    assert up["advice"]["action"] == "roll" and up["advice"]["tag"] == "judgement, not tested"


def test_earnings_or_a_dividend_before_expiry_takes_a_strike_out_of_the_picks():
    t = DIAGONAL()
    e = board(t, events={"earnings": "2026-12-10", "dividend": {"status": "none"}})
    assert e["picks"] == [] and all(any(n["id"] == "earnings" for n in c["notes"]) for c in e["cells"] if c["ok"])
    assert e["advice"]["action"] == "look" and "No roll passes" in e["advice"]["title"]
    z = trade(leg(2, 95, "C", "2026-12-18", 9, 7.5), leg(-1, 101, "C", "2026-12-18", 4, 3))
    kept = board(z, events={"earnings": "2026-12-20", "dividend": {"status": "none"}})
    assert kept["kind"] == "zebra" and kept["picks"]                                  # a bought shape says it and keeps the choice


def test_a_put_is_never_rolled_for_a_debit():
    b = board(SHORT_PUT(spot=96.0))
    paid = [c for c in b["cells"] if c["ok"] and c["net"] < 0]
    assert paid and all(any(n["id"] == "debit" and n["bad"] for n in c["notes"]) for c in paid)
    assert all(find(b, p["strike"], p["expiry"])["net"] > 0 and find(b, p["strike"], p["expiry"])["pays"] for p in b["picks"])


def test_a_spread_keeps_its_width_and_a_zebra_its_shape():
    s = trade(leg(1, 90, "P", "2026-12-18", 1.0, .9), leg(-1, 97, "P", "2026-12-18", 2.5, 2.2))
    for c in (c for c in board(s)["cells"] if c["ok"]):
        opens = [x for x in c["order"]["legs"] if x["expiry"] == c["expiry"]]
        assert [x["qty"] for x in opens] == [-1, 1] and 3.5 <= opens[0]["strike"] - opens[1]["strike"] <= 10.5
    z = trade(leg(2, 95, "C", "2026-12-18", 9, 7.5), leg(-1, 101, "C", "2026-12-18", 4, 3))
    c = next(c for c in board(z)["cells"] if c["ok"])
    assert [x["qty"] for x in c["order"]["legs"]] == [-2, 1, 2, -1] and c["short_strike"] > c["strike"]


def test_an_unpriced_leg_makes_a_cell_missing():
    t = DIAGONAL()
    ch = chain(t)
    ch["quotes"][("2026-12-04", 102.0, "C")].update(bid=None, ask=None, mid=None)
    b = board(t, ch=ch)
    assert b["cells"] == [] and b["picks"] == []
    t["legs"][0]["open_price"] = None
    assert board(t)["cells"] == []                                                    # no entry price: no breakeven, so no table


def test_a_fired_profit_rule_beats_a_roll_and_the_legs_split_into_time_and_intrinsic():
    t = trade(leg(-1, 97.5, "P", "2026-12-18", 3.0, .4), spot=108.0)
    b = board(t, ch=chain(t))
    assert b["advice"]["action"] == "close" and b["close"]["pnl"] > 0 and b["close"]["cash"] < 0
    long = next(x for x in roll.legs_view(roll.reprice(DIAGONAL(), chain(DIAGONAL())), NOW) if x["qty"] > 0)
    assert long["intrinsic"] == pytest.approx(15) and long["extrinsic"] == pytest.approx(long["mid"] - 15, abs=.01)


def test_the_graph_draws_both_over_the_same_prices():
    t = DIAGONAL()
    ch = chain(t)
    e = ch["expiries"][1]
    g = roll.graphs(t, ch, 105.0, e, NOW)
    assert g["before"]["status"] == g["after"]["status"] == "ok" and g["before"]["levels"] == g["after"]["levels"] and len(g["after"]["steps"]) == 5
    assert roll.graphs(t, ch, None, None, NOW)["after"] is None


def test_an_index_trade_is_never_rolled_by_the_stock_rules():
    t = {**SHORT_PUT(), "underlying": "SPX"}
    assert roll.kind_of(t) == "other" and roll.board(t, None, stand(SHORT_PUT()), None, NONE, NOW)["rollable"] is False


# ------------------------------------------------------------------ the two sources
class Yahoo:
    def __init__(self, _):
        self.fast_info, self.options = {"last_price": 100.0}, ("2026-12-04", "2026-12-18", "2027-01-15", "2027-06-18")

    def option_chain(self, e):
        rows = [{"strike": float(k), "bid": 1.0, "ask": 1.1, "lastPrice": 1.0, "impliedVolatility": .3} for k in range(80, 121)]
        frame = SimpleNamespace(to_dict=lambda _: rows)
        return SimpleNamespace(calls=frame, puts=frame)


def test_yahoo_is_called_delayed_and_holds_his_own_legs():
    t = DIAGONAL()
    ch = roll_chain.read_yahoo("XYZ", "diagonal", t["legs"], .35, S, NOW, SimpleNamespace(Ticker=Yahoo))
    assert ch["source"] == "yahoo" and ch["expiries"] == ["2026-12-18", "2027-01-15"] and not any(q["live"] for q in ch["quotes"].values())
    assert {("2026-12-04", 102.0, "C"), ("2027-06-18", 85.0, "C")} <= set(ch["quotes"])


# ------------------------------------------------------------------ the routes
@pytest.fixture
def held(monkeypatch):
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or NOW))
    data = {**inputs.validate({"trades": [DIAGONAL(), {**SHORT_PUT(), "id": "MGN#2", "account": "MGN", "name": "put"}]}), "as_of": NOW.isoformat(), "demo": True}
    monkeypatch.setattr(inputs, "current", lambda st: data)
    return data


def test_the_list_and_one_trade_need_no_token_and_a_read_does(held):
    r = client.get("/api/manage").json()
    assert r["status"] == "ok" and {t["id"] for t in r["trades"]} == {"SMSF#1", "MGN#2"} and all(t["do"]["why"] for t in r["trades"])
    first = client.get("/api/manage/SMSF%231").json()
    assert first["read_due"] and first["cells"] == [] and first["rollable"]
    assert client.post("/api/manage/SMSF%231/read").status_code == 403
    got = client.post("/api/manage/SMSF%231/read", headers=TOKEN).json()
    assert got["chain"]["source"] == "demo" and got["picks"] and not got["read_due"]
    p = got["picks"][0]
    g = client.get(f"/api/manage/SMSF%231/graph?strike={p['strike']}&expiry={p['expiry']}").json()
    assert g["after"]["status"] == "ok"
    assert client.get("/api/manage/GONE").status_code == 404


def test_a_reading_for_other_legs_is_not_used(held):
    client.post("/api/manage/SMSF%231/read", headers=TOKEN)
    held["trades"][0]["legs"][1]["strike"] = 111.25                                   # he rolled, and exported ONE again
    again = client.get("/api/manage/SMSF%231").json()
    assert again["read_due"] and again["cells"] == [] and again["chain"] is None


def test_when_neither_source_answers_it_says_so(held, monkeypatch):
    held["demo"] = False
    monkeypatch.setattr(roll_chain, "read_yahoo", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    from trading_hub.api import manage

    async def none(*_):
        return None
    monkeypatch.setattr(manage, "_read_events", none)
    r = client.post("/api/manage/SMSF%231/read", headers=TOKEN)
    assert r.status_code == 502 and "TWS is not connected" in r.json()["detail"] and "Yahoo" in r.json()["detail"]


def test_with_nothing_read_yet_the_list_is_missing_not_empty(monkeypatch):
    monkeypatch.setattr(inputs, "current", lambda st: None)
    assert client.get("/api/manage").json()["status"] == "missing"


def test_the_market_turned_list_takes_a_put_under_its_strike_and_never_ticks_what_it_could_not_check_bug_236(held, monkeypatch):
    from trading_hub.api import manage
    bare = leg(-1, 90, "P", "2026-12-18", 2.0, 1.6)
    bare["mark"] = None
    held["trades"] = [{**SHORT_PUT(spot=96.0), "id": "low", "name": "low"}, {**trade(bare), "id": "bare", "name": "bare"},
                      {**DIAGONAL(), "id": "SMSF#1", "name": "roll soon"}, {**SHORT_PUT(), "id": "tent", "name": "tent", "underlying": "SPX", "strategy": "A14"}]
    held["trades"][3]["legs"][0]["mark"] = {"mid": None, "iv": None, "src": None}
    stands = [TS.stand(t, {"close": 96.0 if t["id"] == "low" else 100.0, "date": "2026-11-30", "kind": "close"}, NOW, NOW) for t in held["trades"][:3]]
    monkeypatch.setattr(manage, "_held", lambda st, data: {"XYZ": {"ticker": "XYZ", "status": "hold", "trades": stands}})
    rows = {r["id"]: r for r in client.get("/api/manage").json()["trades"]}
    assert rows["low"]["do"]["label"] == "Roll" and rows["low"]["due"] and rows["bare"]["gap"] and rows["tent"]["gap"]
    b = client.get("/api/risk/switch").json()["book"]
    assert [[r["id"] for r in g["rows"]] for g in b["groups"]] == [[], ["low"], []]
    assert {r["id"]: r["group"] for r in b["unread"]} == {"bare": "puts", "tent": "index"} and all(r["why"] for r in b["unread"])
    assert not {"bare", "tent", "low"} & {r["id"] for r in b["leave"]}
