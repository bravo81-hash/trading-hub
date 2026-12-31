"""C31: the whole book now, and when every order that waits has filled."""
import copy
import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trading_hub import state, tickets
from trading_hub.app import app
from trading_hub.risk import after, badday, inputs, model

BOOK = json.loads((Path(__file__).parent / "fixtures" / "c3_book.json").read_text(encoding="utf-8"))
NOW = datetime.fromisoformat(BOOK["as_of"])
SPX = next(t for t in BOOK["trades"] if t["underlying"] == "SPX")
client = TestClient(app, base_url="http://localhost:8800")


def closing(raw):
    """The ticket that closes this trade, priced at the model's own mids."""
    t = model.prep(raw, NOW)
    legs = [{"qty": -lg["qty"], "strike": lg["strike"], "right": lg["right"], "expiry": lg["expiry"], "tradingClass": lg.get("root")} for lg in t["legs"]]
    mids = [model.value(t, t["spot"], NOW, legs=[{**lg, "qty": 1}]) / 100 for lg in t["legs"]]
    return legs, mids


def wait(ticket, account="MGN", lots=1, usd=None, **k):
    return {"id": 1, "name": "x", "account": account, "lots": lots, "ticket": ticket, "usd": usd, "why": None, **k}


def test_now_is_the_limits_own_figure_and_nothing_waiting_changes_nothing():
    r = after.build(BOOK["trades"], BOOK.get("margins"), NOW, {}, BOOK.get("smiles"), 5.0, [])
    each = badday.rows(BOOK["trades"], NOW, BOOK.get("smiles"), 5.0, 28)
    whole = [sum(x["moves"]["day"][i] for x in each if x["moves"]) for i in (0, 1)]
    a = r["views"][0]
    assert a["id"] == "All" and a["now"] == a["after"] and a["now"]["day"] == pytest.approx(min(*whole, 0), abs=1)
    assert {v["id"] for v in r["views"][1:]} == {t["account"] for t in BOOK["trades"]}


def test_a_second_lot_of_a_trade_adds_it_again_and_the_opposite_legs_take_it_out():
    t = model.prep(SPX, NOW)
    alone = after.build([SPX], None, NOW, {}, {}, 5.0, [])["views"][0]["now"]
    twice = after.build([SPX], None, NOW, {}, {}, 5.0, [wait(t, SPX["account"], usd=500)])["views"][0]
    assert twice["after"]["delta"] == pytest.approx(2 * alone["delta"], abs=2) and twice["after"]["day"] == pytest.approx(2 * alone["day"], abs=2)
    shut = {**t, "legs": [{**lg, "qty": -lg["qty"]} for lg in t["legs"]], "model0": -t["model0"]}
    gone = after.build([SPX], None, NOW, {}, {}, 5.0, [wait(shut, SPX["account"])])["views"][0]
    assert abs(gone["after"]["delta"]) <= 1 and abs(gone["after"]["day"]) <= 2 and abs(gone["after"]["theta"]) < .2


def test_what_cannot_be_priced_is_named_and_money_is_only_known_when_all_of_it_is():
    m = {"MGN": {"nav": 100_000, "excess": 60_000, "rate": 1.0}}
    v = after.build([SPX], m, NOW, {}, {}, 5.0, [wait(None, "MGN", why="no price")])["views"]
    assert v[0]["out"][0]["why"] == "no price" and v[0]["tied"] is None or v[0]["tied"] == 40_000
    own = next(x for x in v if x["id"] == "MGN")
    assert own["tied"] == 40_000 and own["tied_after"] is None
    t = model.prep(SPX, NOW)
    own = next(x for x in after.build([SPX], m, NOW, {}, {}, 5.0, [wait(t, "MGN", usd=1500)])["views"] if x["id"] == "MGN")
    assert own["tied_after"] == 41_500


def test_the_route_reads_the_orders_on_their_way(hub_root, monkeypatch):
    st = state.get()
    inputs.set_inputs(st, {**copy.deepcopy(BOOK), "demo": True})
    r = client.get("/api/stage/after").json()
    assert r["status"] == "ok" and all(v["n"] == 0 for v in r["views"])
    legs, mids = closing(SPX)
    t = {"id": 7, "name": "Close it", "account": SPX["account"], "symbol": "SPX", "strategy": "A14", "closing": True, "rolling": False, "hedge": False,
         "combos": [{"name": "Close", "legs": legs}], "prices": {"legs": [{"mid": m} for m in mids]}}
    monkeypatch.setattr(tickets, "others", lambda con, s, a, read=None: [{"id": 7, "legs": [{**legs[0], "left": abs(legs[0]["qty"])}]}] if a == SPX["account"] else [])
    monkeypatch.setattr(tickets, "get", lambda con, i: t)
    v = client.get("/api/stage/after").json()["views"][0]
    alone = after.build([SPX], None, NOW, {}, BOOK.get("smiles"), 5.0, [])["views"][0]["now"]
    assert v["n"] == 1 and not v["out"] and v["after"]["delta"] == pytest.approx(v["now"]["delta"] - alone["delta"], abs=0.03 * abs(alone["delta"]) + 3)


def test_an_open_trade_without_a_price_is_named_and_breaks_nothing(hub_root):
    """BUG-206: a trade IBKR gave no price for has no beta of its own, and the whole page answered with an error."""
    bare = {**copy.deepcopy(SPX), "id": "MGN:bare", "name": "SPX bare", "underlying": "ZZZ", "spot": None}
    bare.pop("beta", None)
    v = after.build([SPX, bare], None, NOW, {}, {}, 5.0, [])["views"][0]
    alone = after.build([SPX], None, NOW, {}, {}, 5.0, [])["views"][0]
    assert v["now"]["delta"] == alone["now"]["delta"] and v["left"] == ["SPX bare"] and not alone["left"]
    st = state.get()
    inputs.set_inputs(st, {**copy.deepcopy(BOOK), "trades": [copy.deepcopy(SPX), bare], "demo": True})
    assert client.get("/api/stage/after").status_code == 200
    r = client.get("/api/risk/mixed", params={"ids": f"{SPX['id']},MGN:bare"})
    assert r.status_code == 200 and "SPX bare" in r.text


def test_a_day_up_counts_his_shares_and_each_name_adds_up_to_the_account():
    """BUG-208: "per 1%" left his shares out, so the strip said +$19 beside IBKR's +$242."""
    acct, flat = SPX["account"], [{"id": "h", "name": "+100 KO shares", "account": SPX["account"], "underlying": "KO", "kind": "STK", "qty": 100, "px": 70.0, "usd": 7000.0},
                                  {"id": "s", "name": "+100 SH shares", "account": SPX["account"], "underlying": "SH", "kind": "STK", "qty": 100, "px": 40.0, "usd": 4000.0}]
    alone = after.build([SPX], None, NOW, {}, {}, 5.0, [])["views"][0]
    v = next(x for x in after.build([SPX], None, NOW, {"KO": 0.5}, {}, 5.0, [], flat, [{"name": "+5 ZZZ shares", "account": acct, "why": "no price", "size": True}, {"name": "+1 X bonds", "account": acct, "why": "", "size": False}])["views"] if x["id"] == acct)
    assert v["now"]["delta"] == pytest.approx(alone["now"]["delta"] + 35 - 40, abs=1) and v["now"]["day"] == alone["now"]["day"]
    assert {n["name"]: n["delta"] for n in v["names"]} == {"SPX": alone["now"]["delta"], "KO": 35, "SH": -40} and v["left"] == ["+5 ZZZ shares"]
    assert alone["now"]["vega"] == pytest.approx(model.greeks(model.prep(SPX, NOW), NOW)["wvega"], abs=1)


def test_a_close_frees_the_money_its_trade_ties_up(hub_root, monkeypatch):
    """BUG-224: one close or roll that waits left "money tied up" blank for its account and for all of them together."""
    from trading_hub.risk import impact
    t = model.prep(SPX, NOW)
    legs, mids = closing(SPX)
    body = {"account": SPX["account"], "symbol": "SPX", "strategy": "A14", "combos": [{"name": "Close", "legs": legs}]}
    shut = badday.of_ticket(body, mids, t["spot"], NOW)
    freed, why = impact.change_of(SPX, shut, 1.0, 0.0, NOW)
    assert why is None and freed < 0
    back = badday.of_ticket({**body, "combos": [{"name": "Open", "legs": [{**x, "qty": -x["qty"]} for x in legs]}]}, mids, t["spot"], NOW)
    assert -freed == pytest.approx(impact.margin_of(back, SPX["account"], "SPX", t["spot"], 0.0, "open")["usd"], rel=.05, abs=60)
    assert impact.change_of(None, shut, 1.0, 0.0, NOW) == (None, "its trade isn't in the hub's book, or two trades have its name") and impact.change_of(SPX, None, 1.0, 0.0, NOW)[1] == "a leg has no price"
    # a second lot of the same trade costs what the first one frees
    more, _ = impact.change_of(SPX, back, 1.0, 0.0, NOW)
    assert more == pytest.approx(-freed, rel=.1)      # his marks and the model's own mids are not to the cent the same
    # the route finds the trade by the ticket's name
    st = state.get()
    book = copy.deepcopy(BOOK)
    book["margins"] = {a: {"nav": 200_000, "excess": 120_000, "rate": 1.0} for a in {x["account"] for x in book["trades"]}}
    inputs.set_inputs(st, {**book, "demo": True})
    tk = {"id": 7, "name": f"Close {SPX['name']}", "account": SPX["account"], "symbol": "SPX", "strategy": "A14", "closing": True, "rolling": False, "hedge": False,
          "combos": [{"name": "Close", "legs": legs}], "prices": {"legs": [{"mid": m} for m in mids]}}
    monkeypatch.setattr(tickets, "others", lambda con, s, a, read=None: [{"id": 7, "legs": [{**legs[0], "left": abs(legs[0]["qty"])}]}] if a == SPX["account"] else [])
    monkeypatch.setattr(tickets, "get", lambda con, i: tk)
    v = client.get("/api/stage/after").json()["views"][0]
    assert v["tied"] is not None and v["tied_after"] == pytest.approx(v["tied"] + freed, abs=3) and v["tied_why"] is None
    for w in ("Close part of", "Target", "Roll"):       # BUG-229: a partial close from the Modeler has a longer name
        tk["name"] = f"{w} {SPX['name']}"
        assert client.get("/api/stage/after").json()["views"][0]["tied_after"] is not None, w
    twin = {**copy.deepcopy(SPX), "id": "twin", "trade_id": "twin"}
    assert impact.trade_of([SPX], tk["name"]) is SPX and impact.trade_of([SPX, twin], tk["name"]) is None      # which one is meant isn't known
    tk["name"] = "Close something else"
    v = client.get("/api/stage/after").json()["views"][0]
    assert v["tied_after"] is None and "isn't in the hub's book" in v["tied_why"]


def test_a_roll_of_one_leg_keeps_the_rest_of_the_trade():
    from trading_hub.risk import impact
    exp = max(lg["expiry"] for lg in SPX["legs"])
    leg = lambda k, q, px: {"qty": q, "strike": k, "right": "P", "expiry": exp, "open_price": px, "mark": {"mid": px, "iv": .2, "src": "bid/ask mid"}}  # noqa: E731
    s = SPX["spot"]
    raw = {**copy.deepcopy(SPX), "name": "PCS", "legs": [leg(round(s * .95), -1, 40.0), leg(round(s * .95) - 50, 1, 34.0)]}
    move = [{"qty": 1, "strike": round(s * .95), "right": "P", "expiry": exp}, {"qty": -1, "strike": round(s * .95) + 20, "right": "P", "expiry": exp}]
    t = badday.of_ticket({"account": SPX["account"], "symbol": "SPX", "combos": [{"name": "Roll", "legs": move}]}, [40.0, 45.0], s, NOW)
    usd, why = impact.change_of(raw, t, 1.0, 0.0, NOW)
    assert why is None and usd == pytest.approx(2000 - 500, abs=1)        # 20 points wider, 5 more taken in


def test_the_same_shares_cover_one_call_only(hub_root, monkeypatch):
    """BUG-229: two covered calls on 100 shares: closing one freed nothing, because both leaned on the same shares."""
    from trading_hub.risk import impact
    st, seen = state.get(), []
    exp = SPX["legs"][0]["expiry"]
    call = lambda i: {**copy.deepcopy(SPX), "id": f"cc{i}", "trade_id": f"cc{i}", "name": f"KO CC {i}", "account": "MGN", "underlying": "KO", "spot": 80.0,  # noqa: E731
                      "legs": [{"qty": -1, "strike": 85.0 + i, "right": "C", "expiry": exp, "open_price": 1.0, "mark": {"mid": 1.0, "iv": .2, "src": "bid/ask mid"}}]}
    share = {"id": "s", "name": "KO shares", "account": "MGN", "underlying": "KO", "kind": "STK", "qty": 100, "px": 80.0, "usd": 8000.0}
    monkeypatch.setattr(impact, "change_of", lambda raw, ticket, lots, shares, now: (seen.append((raw and raw["id"], shares)), (0.0, None))[1])
    monkeypatch.setattr(tickets, "others", lambda con, s, a, read=None: [{"id": 7, "legs": [{"left": 1}]}] if a == "MGN" else [])
    monkeypatch.setattr(tickets, "get", lambda con, i: {"id": 7, "name": "Close KO CC 1", "account": "MGN", "symbol": "KO", "strategy": "cc", "closing": True, "rolling": False, "hedge": False,
                                                        "combos": [{"name": "Close", "legs": [{"qty": 1, "strike": 86.0, "right": "C", "expiry": exp}]}], "prices": {"legs": [{"mid": 1.0}]}})
    for calls, left in (([call(1), call(2)], 0.0), ([call(1)], 100.0)):
        inputs.set_inputs(st, {**copy.deepcopy(BOOK), "trades": calls, "held": [share], "margins": {"MGN": {"nav": 200_000, "excess": 120_000, "rate": 1.0}}, "demo": True})
        assert client.get("/api/stage/after").status_code == 200
        assert seen.pop() == ("cc1", left)
