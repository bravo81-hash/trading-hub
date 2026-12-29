"""BUG-191 (29 Dec 2026): after a restart with TWS closed the hub showed none of his open trades. The last reading comes back, with its own time."""
import asyncio
import json
import shutil
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest
import test_positions_service as tp
import test_risk as tr
from fastapi.testclient import TestClient

from trading_hub import kept_readings, state
from trading_hub.api import positions, risk, risk_trades
from trading_hub.app import app
from trading_hub.core import clock
from trading_hub.phone import alerts
from trading_hub.risk import inputs
from trading_hub.system import dataline, update

LOCAL = """
tws: {{autoconnect: false}}
legacy: {{enabled: false}}
accounts: {{MGN: {acct}}}
positions: {{one_accounts: {{TESTGRP: MGN}}, one_export_dirs: ["{dir}"], one_import_dir: ""}}
"""
AT = datetime(2026, 8, 20, 18, 0, tzinfo=UTC)      # Thu 20 Aug, 14:00 in New York


class IB(tr.StubIB):
    """TWS with the spread of the made-up ONE report in it."""

    def __init__(self):
        rows = [tr.pos("U1111111", tp.contract(float(k)), q) for k, q in ((7400, -1.0), (7300, 1.0))]
        super().__init__(rows, {7400: tr.mg(-0.4, 7450.0, 60.0), 7300: tr.mg(-0.3, 7450.0, 40.0)},
                         values=[tr.av("U1111111", "NetLiquidation", 500_000), tr.av("U1111111", "ExcessLiquidity", 200_000)])

    async def reqExecutionsAsync(self):
        return []

    def fills(self):
        return []


@pytest.fixture
def root(hub_root, monkeypatch):
    (hub_root / "one").mkdir()
    shutil.copy(tp.ONE_CSV, hub_root / "one" / "2026-08-20-ONESummaryReport.csv")
    (hub_root / "settings.local.yaml").write_text(LOCAL.format(acct="U1111111", dir=(hub_root / "one").as_posix()))
    for k in ("GREEKS_WAIT_S", "PNL_WAIT_S", "UNDER_WAIT_S"):
        monkeypatch.setattr(tr.metrics, k, 0)
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or AT))
    state.reset()
    return hub_root


def read(monkeypatch):
    """One reading of everything with TWS open."""
    st = state.get()
    st.tws = NS(ib=IB(), status=NS(connected=True, last_error=None))
    cycle, pos = risk.service.run_cycle, positions.service.run_cycle
    monkeypatch.setattr(risk.service, "run_cycle", lambda ib, s, c: cycle(ib, s, c, now=AT))
    monkeypatch.setattr(positions.service, "run_cycle", lambda ib, s, k, p: pos(ib, s, k, p, now=AT))

    async def go():
        monkeypatch.setattr(risk, "_busy", asyncio.Lock())
        monkeypatch.setattr(positions, "_busy", asyncio.Lock())
        await positions.check_now()
        await risk.check_now()
    asyncio.run(go())
    monkeypatch.setattr(risk.service, "run_cycle", cycle)
    monkeypatch.setattr(positions.service, "run_cycle", pos)
    return st


def trades():
    with TestClient(app, base_url="http://localhost:8800") as c:
        got = {p: c.get(p).json() for p in ("/api/manage", "/api/plan", "/api/exits", "/api/risk/trades", "/api/story/open", "/api/positions", "/api/risk", "/api/risk/plans")}
    return got


def test_the_pages_show_the_last_reading_after_a_restart_without_tws(root, monkeypatch):
    st = read(monkeypatch)
    was, book = {k: json.loads(json.dumps(st.extras[k], default=str)) for k in ("positions", "risk")}, inputs.current(st)
    assert was["positions"] == st.extras["positions"] and was["risk"] == st.extras["risk"]      # nothing is lost on the way to the disk
    fresh = {n: st.fresh.status(n, AT)["last_ok"] for n in ("ibkr_positions", "ibkr_risk", "risk_marks")}
    state.reset()       # the hub stops, and starts again with TWS closed
    got = trades()
    for p in ("/api/manage", "/api/plan", "/api/exits", "/api/risk/trades", "/api/story/open", "/api/positions", "/api/risk"):
        assert got[p]["status"] == "ok", p
    [t] = got["/api/manage"]["trades"]
    assert t["name"] == "MGN.SPX.TE.0904 - 1 LOT" and datetime.fromisoformat(got["/api/manage"]["as_of"]) == AT
    now = inputs.current(state.get())
    assert [(x["name"], x["spot"], x["one_pnl"], x["margin"]) for x in now["trades"]] == [(x["name"], x["spot"], x["one_pnl"], x["margin"]) for x in book["trades"]]
    # its times are the reading's own: a restart makes nothing look fresher
    assert datetime.fromisoformat(state.get().fresh.status("risk_marks", AT)["last_ok"]) == AT
    assert {n: state.get().fresh.status(n, AT)["last_ok"] for n in ("ibkr_positions", "ibkr_risk")} == {n: fresh[n] for n in ("ibkr_positions", "ibkr_risk")}
    assert "_kept" not in json.dumps(got) and "U1111111" not in json.dumps(got)


def test_a_kept_price_is_never_called_live_and_fires_no_alert(root, monkeypatch):
    st = read(monkeypatch)
    assert {lg["mark"]["quote"] for lg in inputs.current(st)["trades"][0]["legs"]} == {"live"}
    state.reset()
    asyncio.run(kept_readings.restore(state.get()))
    data = inputs.current(state.get())
    assert {lg["mark"]["quote"] for lg in data["trades"][0]["legs"]} == {"last reading"}
    row = {"id": data["trades"][0]["id"], "plan": {"rules": [{"kind": "stop", "state": "hit"}]}}
    assert alerts.unsure([row], data["trades"])[0]["plan"]["rules"][0]["state"] == "missing"


def test_the_first_reading_after_the_start_is_still_due(root, monkeypatch):
    read(monkeypatch)
    state.reset()
    st = state.get()
    st.settings["system"] = {"auto_update": {"enabled": True}}
    asyncio.run(kept_readings.restore(st))
    st.tws = NS(ib=object(), status=NS(connected=True, last_error=None))
    monkeypatch.setitem(update.status, "finished", None)
    monkeypatch.setattr(update, "_last", lambda s: {"finished": AT.isoformat()})
    assert update.next_auto(st, AT) == AT
    st.extras["risk"].pop("_kept")
    assert update.next_auto(st, AT) > AT


@pytest.mark.parametrize("gone", ["spot", "mid"])
def test_a_thin_reading_never_replaces_the_kept_one(root, monkeypatch, gone):
    """Without the underlyings' prices, and with those but without the options' own (review of PR 196)."""
    st = read(monkeypatch)
    kept = lambda: st.con.execute("SELECT at, body FROM kept_readings WHERE name='risk'").fetchone()[:]  # noqa: E731
    before = kept()

    async def thin(*a):
        res = json.loads(before[1])
        res["captured_at"] = "2026-08-20T19:00:00+00:00"
        for m in res["_feed"]["marks"]:
            m[gone] = None
        return res
    monkeypatch.setattr(risk.service, "run_cycle", thin)
    monkeypatch.setattr(risk, "_busy", asyncio.Lock())
    asyncio.run(risk.check_now())
    assert st.extras["risk"]["captured_at"].startswith("2026-08-20T19") and kept() == before


@pytest.mark.parametrize("change", ["accounts", "shape", "broken", "future", "demo"])
def test_a_reading_that_no_longer_fits_stays_missing(root, monkeypatch, change):
    st = read(monkeypatch)
    if change == "broken":
        st.con.execute("UPDATE kept_readings SET body='{'")
    elif change == "future":
        st.con.execute("UPDATE kept_readings SET at='2999-01-01T00:00:00+00:00'")
    elif change == "shape":
        monkeypatch.setattr(kept_readings, "SHAPE", 2)
    st.con.commit()
    state.reset()
    st = state.get()
    if change == "accounts":
        st.settings["accounts"] = {"OTHER": "U1111111"}
    elif change == "demo":
        st.settings["risk"] = {"demo_inputs": "x.json"}
    asyncio.run(kept_readings.restore(st))
    assert not any(st.extras.get(n) for n in (*kept_readings.NAMES, "risk_inputs"))


def test_a_disk_that_is_full_does_not_stop_the_reading(root, monkeypatch):
    monkeypatch.setattr(kept_readings.json, "dumps", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    st = NS(settings={}, lock=None, con=None)
    asyncio.run(kept_readings.keep(st, "risk", {"captured_at": "x"}))


def test_the_line_says_when_a_reading_is_from_before_the_last_close(root):
    """Out of hours any age counted as current, so a reading of last week stood under "from the last session"."""
    st, sat = state.get(), datetime(2026, 8, 22, 10, 0, tzinfo=clock.ET)
    row = lambda: next(r for r in dataline.payload(st, sat)["rows"] if r["id"] == "marks")  # noqa: E731
    for day, hour, minute, want in ((21, 15, 55, "ok"), (21, 17, 59, "ok"), (21, 14, 0, "old"), (20, 17, 59, "old")):
        st.con.execute("DELETE FROM freshness")
        st.fresh.ok("risk_marks", now=datetime(2026, 8, day, hour, minute, tzinfo=clock.ET))
        assert row()["state"] == want, (day, hour)
    assert "before the last close" in row()["why"]


def test_the_journal_opens_before_any_index_history_is_stored():
    import pandas as pd

    from trading_hub.review import journal
    got = journal._context({"open": datetime(2026, 8, 18, 5, 43), "close": None, "underlying": "SPX"}, lambda s: pd.Series(dtype=float))
    assert got["vix"] is None


def test_an_older_reading_never_replaces_a_newer_one(root):
    st = state.get()
    at = lambda: st.con.execute("SELECT at FROM kept_readings WHERE name='risk'").fetchone()[0]  # noqa: E731
    keep = lambda when, **k: asyncio.run(kept_readings.keep(st, "risk", {"captured_at": when, **k}))  # noqa: E731
    keep("2026-08-20T18:05:00+00:00")
    keep("2026-08-20T18:00:00+00:00")
    assert at() == "2026-08-20T18:05:00+00:00"
    st.settings["accounts"] = {"OTHER": "U1111111"}       # read for other accounts: the newer one is of no use any more
    keep("2026-08-20T18:01:00+00:00")
    assert at() == "2026-08-20T18:01:00+00:00"
    st.con.execute("UPDATE kept_readings SET at='2999-01-01T00:00:00+00:00'")       # a wrong clock never blocks the next reading
    keep("2026-08-20T18:02:00+00:00")
    assert at() == "2026-08-20T18:02:00+00:00"


@pytest.mark.parametrize("later, label", [(3, None), (6, "Check P&L"), (40, "Expired")])
def test_no_target_or_stop_is_called_on_an_old_reading(root, monkeypatch, later, label):
    """The trades still show, but a book of last week says so instead of telling him to close at a price of then."""
    read(monkeypatch)
    state.reset()
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or AT + timedelta(days=later)))
    monkeypatch.setattr(risk_trades, "_now", lambda data=None: AT + timedelta(days=later))
    got = trades()
    [t], [p] = got["/api/manage"]["trades"], got["/api/risk/plans"]["plans"]
    if label is None:
        assert "price of Thu" not in json.dumps(got) and not t["expired"]
        return
    assert t["do"]["label"] == label and p["plan"]["label"] == label
    assert p["unquoted"] and "price of Thu 20 Aug" in p["unquoted"][0]
    assert t["expired"] == (label == "Expired")


def test_an_earlier_sessions_pnl_is_not_called_todays(root, monkeypatch):
    from trading_hub.api import pnl
    t = {"session": "2026-08-20", "in_session": True, "accounts": {}}
    assert pnl._today(t) == t and pnl._today(None) is None
    real = clock.now_et
    monkeypatch.setattr(clock, "now_et", lambda now=None: real(now or AT + timedelta(days=1)))
    assert pnl._today(t) == {**t, "old": True, "in_session": False}
