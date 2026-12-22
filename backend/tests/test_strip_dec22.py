"""22 Dec 2026 (Bhavik: "if something is just noise in the app, it can be stripped off"): the paused SPX/RUT calendars are
off every new-trade screen until they are switched back on, and a saved ideas run can't offer the removed stock structures."""
import pytest
from fastapi.testclient import TestClient

from trading_hub import snapshot, state
from trading_hub.app import app
from trading_hub.session import check as C
from trading_hub.stocks import options_structures as OB
from trading_hub.stocks import service as SV


@pytest.fixture
def client():
    with TestClient(app, base_url="http://localhost:8800") as c:
        yield c


def _screens(client):
    """The families and cards on every new-trade screen."""
    d = client.get("/api/decision").json()
    s = client.get("/api/session/check").json()
    e = client.get("/api/session/enter").json()
    fams = [f["family"] for x in (d, s, e) for f in x["families"]] + [f["family"] for f in d["gates_now"]["families"]]
    return set(fams), {c["id"] for x in (d, s, e) for c in x["cards"]}


def test_paused_calendars_are_off_every_new_trade_screen(client):
    assert client.get("/api/shell").json()["paused"] == ["cal"]
    fams, cards = _screens(client)
    assert fams == {"a14", "f49", "put_bwb", "fly"}
    assert cards == {"a14-SPX", "a14-RUT", "f49", "fly", "put_bwb"}
    # staging one anyway still warns
    w = snapshot.entry_warning(state.get(), "index", "SPX", "put_cal")
    assert w["level"] == "stand_aside" and "paused by you" in w["text"]


def test_switching_the_pause_off_brings_them_back(client, calendars_on):
    assert client.get("/api/shell").json()["paused"] == []
    fams, cards = _screens(client)
    assert "cal" in fams and "cal" in cards


CAL_ROUTES = ("calendars?symbol=SPX", "calendars/pair?symbol=SPX&front=20270115&back=20270219",
              "calendars/curve?symbol=RUT&front=20270115&back=20270219", "fly?strategy=put_cal", "fly?strategy=call_cal",
              "fly/risk?strategy=put_cal&id=x")


def test_no_old_address_brings_a_paused_calendar_back(client):
    from trading_hub.core import security
    for p in CAL_ROUTES:
        d = client.get(f"/api/index/{p}").json()
        assert d["status"] == "missing" and "paused" in d["why"], p
    r = client.post("/api/index/fly/chain?strategy=call_cal", headers={"X-Hub-Token": security.TOKEN})
    assert r.status_code == 409 and "paused" in r.json()["detail"]
    assert "paused" not in str(client.get("/api/index/fly?strategy=fly").json().get("why"))


def test_the_calendar_routes_work_again_when_they_are_on(client, calendars_on):
    assert not any("paused" in str(client.get(f"/api/index/{p}").json().get("why")) for p in CAL_ROUTES)


def test_the_pause_is_on_unless_switched_off():
    assert C.paused({}) == C.paused(None) == C.paused({"index": {}}) == ("cal",)
    assert C.paused({"index": {"pause_calendars": False}}) == ()


def test_fly_chains_are_fetched_only_for_the_live_strategies(monkeypatch):
    import asyncio

    from trading_hub.api import index
    from trading_hub.system import update as U
    got = []

    async def fly(strat, acct=None):
        got.append(strat)
    monkeypatch.setattr(index, "refresh_fly_chain", fly)
    asyncio.run(U._run_step("fly_chains"))
    assert got == ["fly", "put_bwb"]


def test_a_saved_run_loses_the_old_structures():
    """Saved ideas are reloaded at startup: a jade lizard or a narrow put spread from before the update must not be offered."""
    card = lambda k: {"key": k, "name": k}  # noqa: E731
    out = SV._drop_old_shapes({"rows": [{"ticker": "NVDA", "top": [card("bull_put"), card("bull_call"), card("jade")]},
                                        {"ticker": "KO", "top": [card("iron_condor")]}, {"ticker": "PEP"}]})
    assert [[c["key"] for c in r.get("top") or []] for r in out["rows"]] == [["bull_call"], [], []]
    assert "Find ideas" in out["rows"][1]["no_trade"] and "no_trade" not in out["rows"][0]
    new = {"shapes": OB.SHAPES, "rows": [{"ticker": "NVDA", "top": [card("bull_put")]}]}
    assert SV._drop_old_shapes(new)["rows"][0]["top"] == [card("bull_put")]      # today's own cards are kept
