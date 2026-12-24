"""Strategy playbooks (12 Dec 2026): the YAML keeps its shape, and a playbook that differs from the hub is never the rule."""
from fastapi.testclient import TestClient
from trading_hub.app import app
from trading_hub.desk import playbooks

INDEX_CARDS = {"a14", "pick", "f49", "fly"}
STOCK_KEYS = {"zebra", "diagonal", "itm_diag", "csp", "bounce"}
HELD_VIEWS = {"plans", "rolls"}


def test_every_entry_has_its_fields():
    rows = playbooks.load()
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    for r in rows:
        assert r["name"] and r["verdict"] in playbooks.VERDICTS
        hub = r["hub_rule"]
        assert hub["status"] in {"tested", "judgement", "own"} and hub["basis"]
        for f in ("entry", "target", "defense"):
            assert hub[f], (r["id"], f)
        assert r["playbook"]["source"]
        if r["verdict"] != "own":
            for f in playbooks.FIELDS:
                assert r["playbook"][f], (r["id"], f)
        if r["verdict"] == "differs":
            assert r["differences"] and r["verdict_label"] == "reference, not tested"
        w = r["where"]
        assert set(w.get("index", [])) <= INDEX_CARDS and set(w.get("stocks", [])) <= STOCK_KEYS and set(w.get("held", [])) <= HELD_VIEWS
        assert w, r["id"]


def test_scope_left_out_strategies():
    # Bhavik 12 Dec: only what the hub trades; 111/112, the big lizard and the weekly 8/21 EMA PMCC stay in the study
    # page. 22 Dec: the jade lizard left again, it lost after costs on 78 stocks (docs/research/STOCK_STRUCTURES.md).
    names = " ".join(r["name"].lower() for r in playbooks.load())
    assert "lizard" not in names and "111" not in names


def _ids():
    r = TestClient(app, base_url="http://localhost:8800").get("/api/desk/playbooks").json()
    assert r["status"] == "ok"
    return {x["id"] for x in r["rows"]}


def test_route_leaves_the_paused_calendars_out():
    ids = _ids()
    assert ids >= {"a14", "put_bwb", "f49", "fly_diagonal", "zebra", "pmcc", "wheel"} and "calendars" not in ids


def test_route_has_the_calendars_when_they_are_on(calendars_on):
    assert "calendars" in _ids()
