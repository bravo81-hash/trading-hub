"""Is the cash behind a short put there? (23 Dec 2026, second review, brief 6; third review, brief 1.) All balances here are made up."""
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from test_stage import FLAT, NOW as SNOW, ON, con, fixed_clock  # noqa: F401  the fixtures
from trading_hub import state, ticket_claims, tickets
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.risk import inputs
from trading_hub.stocks import cash

client = TestClient(app, base_url="http://localhost:8800")
H = {"X-Hub-Token": security.TOKEN}
NOW = datetime(2026, 12, 14, 15, 5, tzinfo=clock.ET)


def book(smsf=None, mgn=None, cur="AUD", rate=1.5, **kw):
    m = lambda x: {"available": x, "currency": cur, "rate": rate}  # noqa: E731
    return {"margins": {"SMSF": m(smsf), "MGN": m(mgn)}, "as_of": "2026-12-14T15:00:00-05:00", **kw}


def leg(qty=-1, strike=100.0, right="P", expiry="20270115", **kw):
    return {"qty": qty, "right": right, "strike": strike, "expiry": expiry, **kw}


def behind(b, account="SMSF", legs=None, lots=1, **kw):
    return cash.behind(b, account, legs or [leg()], lots, now=NOW, **kw)


def test_available_funds_are_compared_in_us_dollars():
    ok = behind(book(smsf=15_000))              # A$15,000 at 1.5 = US$10,000: exactly enough
    assert ok["level"] == "ok" and "$10,000 buys the shares" in ok["text"] and "margin" not in ok["text"]
    assert behind(book(smsf=14_999))["level"] == "short"
    assert behind(book(smsf=15_000), lots=2)["level"] == "short"
    assert re.match(r"\$[\d,]+ buys .* \$[\d,]+ free ", behind(book(smsf=9_000))["text"])      # howBad in tabs/index/stage.ts reads this wording
    assert behind(book(smsf=10_000, cur="USD", rate=None))["level"] == "ok"
    for name in (" SMSF ", "smsf", "Smsf\t"):
        assert behind(book(smsf=15_000), name) == ok


@pytest.mark.parametrize("legs,usd,n", [
    ([leg(-10)], 100_000, 10),                                             # ten puts in one leg are ten puts
    ([leg(), leg(strike=50.0)], 15_000, 2),                                # each leg counts, whatever combo it is in
    ([leg(), leg(1, 90.0)], 0, 0),                                         # a spread: its loss is capped
    ([leg(-2), leg(1, 90.0)], 10_000, 1),                                  # one of the two is bare
    ([leg(), leg(1, 90.0, expiry="20270219")], 0, 0),                      # the long lasts longer: still covered
    ([leg(expiry="20270219"), leg(1, 90.0)], 10_000, 1),                   # the long is gone first: not covered
    ([leg(right="C"), leg(1, 90.0)], 0, 0),
])
def test_every_short_put_no_long_put_covers_is_counted(legs, usd, n):
    assert cash.need(legs) == (usd, n) and cash.need(legs, 3) == (3 * usd, 3 * n)
    assert (behind(book(smsf=1e9), legs=legs) is None) == (usd == 0)


@pytest.mark.parametrize("b,why", [(None, "no Available Funds"), (book(), "no Available Funds"), (book(smsf=1e6, rate=None), "no AUD rate"),
                                   (book(smsf=1e6, demo=True), "demo book"), ({**book(smsf=1e6), "as_of": "2026-12-14T14:50:00-05:00"}, "15 minutes old"),
                                   ({**book(smsf=1e6), "as_of": None}, "no time on it")])
def test_a_missing_or_old_figure_is_not_checked_never_enough(b, why):
    out = behind(b)
    assert out["level"] == "unknown" and "Cash not checked" in out["text"] and why in out["text"]
    assert why in cash.problem(" smsf ", out) and cash.problem("MGN", out) is None


def test_out_of_hours_the_last_close_is_recent_enough():
    late, before = datetime(2026, 12, 14, 20, 0, tzinfo=clock.ET), "2026-12-14T15:55:00-05:00"
    assert cash.behind({**book(smsf=1e6), "as_of": before}, "SMSF", [leg()], now=late)["level"] == "unknown"
    assert cash.behind({**book(smsf=1e6), "as_of": "2026-12-14T16:04:00-05:00"}, "SMSF", [leg()], now=late)["level"] == "ok"


def test_mgn_is_told_it_is_on_margin_checked_or_not():
    for b in (book(mgn=1e6), book()):
        assert "sold on margin, not secured by cash" in behind(b, "MGN")["text"]


def test_the_card_shows_both_accounts_and_the_smsf_verdict():
    def card():
        return {"key": "csp", "smsf": "Check", "legs": [leg()]}
    a, b, c, other = card(), card(), card(), {"key": "bull_put", "smsf": "Allowed", "legs": [{"strike": 1}]}
    cash.on_cards(book(smsf=15_000, mgn=1), [a, other, None], NOW)
    cash.on_cards(book(smsf=1), [b], NOW)
    cash.on_cards(None, [c], NOW)
    assert [x["smsf"] for x in (a, b, c)] == ["Allowed", "Blocked", "Check"] and a["cash"]["MGN"]["level"] == "short"
    assert "cash" not in other and other["smsf"] == "Allowed"


def put(account="SMSF", quantity=1, name="Cash-secured put", **kw):
    return {"source": "stocks", "symbol": "NVDA", "account": account, "name": name, "strategy": "csp", "quantity": quantity,
            "combos": [{"name": name, "limit": -1.0, "legs": [{"qty": -1, "right": "P", "strike": 100.0, "expiry": "20270115"}]}], **kw}


@pytest.fixture
def quoted(monkeypatch):
    from trading_hub import ticket_prices
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or NOW))
    monkeypatch.setattr(ticket_prices, "look_up", lambda st, body: {"ok": True, "source": "tws", "ts": "2026-12-14T15:00:00-05:00", "text": "TWS", "legs": [], "weak": []})
    state.get().settings.setdefault("staging", {})["enabled"] = True


@pytest.mark.parametrize("body,blocked", [
    (put(), False), (put(quantity=2), True), (put("MGN", 2), False),
    (put(quantity=2, strategy="", name="x"), True),                    # what the request calls it doesn't matter
    (put(quantity=2, closing=True), False),
    (put(" smsf ", 2), True),                                          # a stray space is not another account
    (put(combos=[{"name": "A", "limit": -2.0, "legs": [leg(-2)]}]), True),
    (put(combos=[{"name": n, "limit": -1.0, "legs": [leg(strike=k)]} for n, k in (("A", 60.0), ("B", 50.0))]), True),   # each alone fits
    (put(combos=[{"name": "Spread", "limit": -1.0, "legs": [leg(-5), leg(5, 90.0)]}]), False),
])
def test_an_smsf_put_the_cash_cannot_cover_is_refused_here_not_at_ibkr(monkeypatch, quoted, body, blocked):
    monkeypatch.setattr(inputs, "current", lambda st: book(smsf=15_000, mgn=15_000))
    c = client.post("/api/stage/check", json=body, headers=H).json()
    r = client.post("/api/stage/tickets", json=body, headers=H)
    if blocked:
        assert r.status_code == 422 and "not enough" in r.text and "not enough" in c["block"]
    else:
        assert "not enough" not in r.text and "not enough" not in str(c["block"])
    assert (c["cash"] is None) == bool(body.get("closing") or body["combos"][0]["name"] == "Spread")


@pytest.mark.parametrize("b", [None, book(), {**book(smsf=1e6, mgn=1e6), "as_of": "2026-12-14T14:40:00-05:00"}])
def test_unknown_or_old_cash_stops_the_smsf_and_is_said_in_mgn(monkeypatch, quoted, b):
    monkeypatch.setattr(inputs, "current", lambda st: b)
    r, c = client.post("/api/stage/tickets", json=put(), headers=H), client.post("/api/stage/check", json=put(), headers=H).json()
    assert r.status_code == 422 and "Cash not checked" in r.text and "Cash not checked" in c["block"]
    line = next(x for x in client.post("/api/stage/check", json=put("MGN"), headers=H).json()["lines"] if x["id"] == "cash")
    assert line["state"] == "missing" and line["label"] == "Sold on margin" and "Cash not checked" in line["text"]
    assert client.post("/api/stage/tickets", json=put("MGN"), headers=H).status_code == 200


ON = {"staging": {"enabled": True}, "accounts": {"SMSF": "DU2222222", "MGN": "DU1234567"}}
FLAT = {"legs": [], "accounts": ["MGN", "SMSF"], "captured_at": NOW.isoformat()}


def test_a_long_put_in_another_order_covers_nothing():
    """23 Dec 2026 (Meta Muse): each combo is its own order, and the short one can fill alone."""
    one = cash.legs_of([{"legs": [leg(-1, 100.0), leg(1, 90.0)]}])
    two = cash.legs_of([{"legs": [leg(-1, 100.0)]}, {"legs": [leg(1, 90.0)]}])
    assert cash.need(one) == (0, 0) and cash.need(two) == (10_000.0, 1.0)


def test_two_tickets_cannot_count_on_the_same_cash(quoted):
    from trading_hub.core import db
    con, b = db.open_db(":memory:"), book(smsf=22_500)                      # US$15,000: one put at 100, not two
    make = lambda n: tickets.create(con, ON, put(name=n), NOW, FLAT, book=b)  # noqa: E731
    ok = lambda t, b=b: tickets.confirm(con, ON, t["id"], "NVDA", True, NOW, FLAT, book=b)  # noqa: E731
    one, two = make("one"), make("two")                                     # both can wait: neither is an order yet
    ok(one)
    with pytest.raises(tickets.TicketError, match=rf"\$10,000 of it already behind ticket #{one['id']}, not enough"):
        ok(two)
    with pytest.raises(tickets.TicketError, match="not enough"):
        make("three")
    with pytest.raises(tickets.TicketError, match="Cash not checked"):      # and the reading must be there at confirm too
        ok(two, None)
    tickets.cancel(con, one["id"])
    assert ok(two)["status"] == "confirmed"
    assert [o["id"] for o in ticket_claims.on_the_way(con, "SMSF", now=NOW)] == [two["id"]]
    con.close()


# ---------------------------------------------------------------- BUG-160: index tickets in the SMSF
def index_ticket(account, *legs, **kw):
    return {"source": "index", "symbol": "SPX", "name": "x", "account": account, "quantity": 1, "combos": [{"name": "x", "legs": list(legs), "limit": -5.0}], **kw}


def held(*accounts):
    return {**FLAT, "accounts": list(accounts), "captured_at": SNOW.isoformat()}


@pytest.mark.parametrize("cash_usd,ok", [(600_000, True), (599_000, False), (None, False)])
def test_a_bare_index_put_in_the_smsf_needs_its_cash(con, cash_usd, ok):  # noqa: F811
    args = (con, ON, index_ticket("SMSF", leg(strike=6000.0)), SNOW, held("SMSF"))
    b = {**book(smsf=cash_usd, cur="USD"), "as_of": SNOW.isoformat()}
    if ok:
        t = tickets.create(*args, book=b)
        with pytest.raises(tickets.TicketError, match="is the most this put can cost"):      # the cash went in between
            tickets.confirm(con, ON, t["id"], "SPX", True, SNOW, held("SMSF"), book=None)
        assert tickets.confirm(con, ON, t["id"], "SPX", True, SNOW, held("SMSF"), book=b)["status"] == "confirmed"
        with pytest.raises(tickets.TicketError, match="already behind ticket"):              # and it can't be promised twice
            tickets.create(con, ON, index_ticket("SMSF", leg(strike=5000.0)), SNOW, held("SMSF"), book=b)
    else:
        with pytest.raises(tickets.TicketError, match=r"\$600,000 is the most this put can cost"):
            tickets.create(*args, book=b)


def test_a_bare_index_call_is_stopped_in_the_smsf_only(con):  # noqa: F811
    call = leg(strike=7500.0, right="C")
    with pytest.raises(tickets.TicketError, match="the loss has no limit"):
        tickets.create(con, ON, index_ticket("SMSF", call), SNOW, held("SMSF"))
    for sold in (call, leg(strike=6000.0)):
        assert tickets.create(con, ON, index_ticket("MGN", sold), SNOW, held("MGN"))["status"] == "new"


def test_a_covered_index_trade_in_the_smsf_needs_no_cash_reading(con):  # noqa: F811
    fly = [leg(1, 6100.0), leg(-2, 6000.0), leg(1, 5800.0)]
    assert tickets.create(con, ON, index_ticket("SMSF", *fly), SNOW, held("SMSF"))["status"] == "new"
    assert cash.opens(index_ticket("MGN", leg())) == [] and cash.opens(index_ticket("SMSF", leg(), closing=True)) == []
    assert len(cash.opens(index_ticket(" smsf ", leg()))) == 1


def has(*legs, account="SMSF", shares=0):
    rows = [{"account": account, "secType": "OPT", "underlying": "SPX", "symbol": "SPX", "tradingClass": "SPXW", "multiplier": 100, **lg} for lg in legs]
    return {**held(account), "legs": rows}


@pytest.mark.parametrize("right,short,long", [("P", 6000.0, 5800.0), ("C", 6500.0, 6600.0)])
def test_a_close_cannot_sell_the_leg_behind_a_short_one_in_the_smsf(con, right, short, long):  # noqa: F811
    """BUG-161 (Gemini's review of PR 184): the ticket only had to be something he holds."""
    s, k = leg(-1, short, right), leg(1, long, right)
    pos = has(s, k)
    b = {**book(smsf=1_000, cur="USD"), "as_of": SNOW.isoformat()}
    close = lambda *legs, account="SMSF", combos=None: index_ticket(account, *[{**x, "qty": -x["qty"], "tradingClass": "SPXW"} for x in legs], closing=True, **({"combos": combos} if combos else {}))  # noqa: E731
    with pytest.raises(tickets.TicketError, match=f"leave 1 short {'put' if right == 'P' else 'call'}"):
        tickets.create(con, ON, close(k), SNOW, pos, book=b)
    split = [{"name": n, "legs": close(x)["combos"][0]["legs"], "limit": lim} for n, x, lim in (("a", k, -1.0), ("b", s, 1.0))]
    with pytest.raises(tickets.TicketError, match="would leave"):                                              # the first can fill without the second
        tickets.create(con, ON, close(combos=split), SNOW, pos, book=b)
    whole = tickets.create(con, ON, close(s, k), SNOW, pos, book=b)
    tickets.cancel(con, whole["id"])
    tickets.cancel(con, tickets.create(con, ON, {**close(combos=split[1:]), "name": "short only"}, SNOW, pos, book=b)["id"])
    assert tickets.create(con, ON, close(k, account="MGN"), SNOW, has(s, k, account="MGN"), book=b)["status"] == "new"
    if right == "P":
        rich = {**book(smsf=700_000, cur="USD"), "as_of": SNOW.isoformat()}                                    # with the cash there it is a cash-secured put
        assert tickets.create(con, ON, {**close(k), "name": "long only"}, SNOW, pos, book=rich)["status"] == "new"
