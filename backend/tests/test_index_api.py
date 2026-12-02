"""Index routes: missing chain / surface are 'missing', the chain fetch needs the token, candidates carry A13 + SMSF."""
import asyncio

from fastapi.testclient import TestClient
from test_index_a14 import NOW, FakeChain
from test_index_calendars import store as cal_store  # noqa: F401

from trading_hub import state
from trading_hub.app import app
from trading_hub.index import a14
from trading_hub.index import service as S
from trading_hub.market.store import Store

client = TestClient(app, base_url="http://localhost:8800")
READS = ["a14", "a14/next", "f49", "longdated", "calendars", "pick"]


def _clear():
    st = state.get()
    st.con.execute("DELETE FROM market_meta WHERE k=?", (a14.META_KEY,)) if _has(st) else None
    S.clear_cache()


def _has(st):
    return bool(st.con.execute("SELECT name FROM sqlite_master WHERE name='market_meta'").fetchone())


def test_reads_without_data_are_missing_not_errors():
    _clear()
    for r in READS:
        res = client.get(f"/api/index/{r}")
        assert res.status_code == 200, (r, res.text)
        assert res.json()["status"] in ("missing", "ok"), r
    assert client.get("/api/index/a14").json()["status"] == "missing"
    assert client.get("/api/index/a14?symbol=XYZ").status_code == 422


def test_chain_post_needs_token_and_tws():
    assert client.post("/api/index/chain").status_code == 403


def test_a14_with_a_chain_has_conflicts_and_smsf():
    st = state.get()
    store = Store(st.con, st.lock)
    a14.save_chain(store, asyncio.run(a14.fetch_chain(FakeChain(), symbols=("SPX",), now=NOW)))
    S.clear_cache()
    st.extras["positions"] = {"legs": [{"account": "SMSF", "underlying": "SPX", "tradingClass": "SPXW", "expiry": "20270122",
                                        "right": "P", "strike": 5900.0, "qty": 1.0}]}
    try:
        body = client.get("/api/index/a14?account=SMSF&top=400").json()
        assert body["status"] == "ok" and body["account"] == "SMSF" and body["positions"]["status"] == "live"
        c = body["candidates"][0]
        assert c["smsf"]["status"] == "Allowed" and c["conflict_check"] == "live" and "filters" in c
        hit = [x for x in body["candidates"] if any(lg["strike"] == 5900.0 and lg["qty"] == -2 and lg["expiry"] == "20270122" for lg in x["legs"])]
        assert hit and hit[0]["blocked"] and hit[0]["conflicts"][0]["kind"] == "opposite"
        f = client.get("/api/index/f49").json()
        assert f["status"] == "ok" and f["scan"]["SPX"]["cands"]
        cv = client.get(f"/api/index/a14/curve?symbol=SPX&expiry={c['expiry']}&upper={c['upper']}&short={c['short']}&lower={c['lower']}").json()
        assert len(cv["S"]) == 161
        p = client.get("/api/index/pick").json()
        assert p["status"] == "ok" and p["cells"]
    finally:
        st.extras.pop("positions", None)
        _clear()


def test_fly_routes_missing_then_model():
    for r in ("fly", "fly?strategy=put_cal", "fly/overview", "fly/risk?id=x"):
        res = client.get(f"/api/index/{r}")
        assert res.status_code == 200, (r, res.text)
    body = client.get("/api/index/fly").json()
    assert body["status"] in ("missing", "ok")  # missing until C4's SPX/VIX history is loaded
    if body["status"] == "missing":
        assert "history" in body["why"]
    assert client.get("/api/index/fly?strategy=bogus").status_code == 422
    assert client.post("/api/index/fly/chain").status_code == 403
