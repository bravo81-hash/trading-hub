"""8 Dec 2026 (Bhavik): in the live session the stock Chains chip stayed 10 h old after Refresh all and after clicking
it. Only Find ideas (~18 min) re-read stock chains, Quick never did, and the chip's own click held Refresh all busy for
the whole run. Now a held-names chain step runs in Quick, the chip and Held & rolls; Find ideas starts in the background."""
import asyncio

from trading_hub.api import stocks as stocks_api
from trading_hub.stocks import options_pipeline as OP
from trading_hub.stocks import service as SV
from trading_hub.system import update


def _row(t, status="PASS"):
    return {"cs": {"ticker": t}, "status": status, "top": []}


class Fresh:
    def __init__(self):
        self.calls = []

    def ok(self, name, detail=None):
        self.calls.append(("ok", name, detail))

    def failed(self, name, err):
        self.calls.append(("failed", name, err))


def test_held_refresh_replaces_only_held_rows(monkeypatch):
    seen = {}

    def qc(bundle, S, names, account, tws=None, positions=None, max_n=5):
        seen.update(names=names, max_n=max_n, account=account)
        return {"rows": [_row("GLD", "CHECK"), _row("NVDA")], "errors": [], "at": "now", "data_source": "TWS (OPRA)"}
    monkeypatch.setattr(OP, "quick_check", qc)
    box = {"structurer": {"rows": [_row("GLD"), _row("MSFT"), _row("NVDA", "FAIL")], "at_iso": "old", "at": "old"}}
    fr = Fresh()
    pos = {"agg": {"NVDA": {}, "GLD": {}}}
    r = SV.refresh_held(box, {}, pos, "smsf", None, fr)
    assert r == {"n": 2, "of": 2, "errors": []}
    assert seen == {"names": ["GLD", "NVDA"], "max_n": 2, "account": "SMSF"}
    rows = {x["cs"]["ticker"]: x["status"] for x in box["structurer"]["rows"]}
    assert rows == {"GLD": "CHECK", "MSFT": "PASS", "NVDA": "PASS"}          # MSFT (not held) kept as it was
    assert box["structurer"]["at_iso"] == "old" and box["structurer"]["held_at"]   # the Ideas build time is untouched
    assert fr.calls == [("ok", "yahoo_chains", "TWS (OPRA)")]


def test_held_refresh_with_no_chains_marks_the_chip_failed(monkeypatch):
    monkeypatch.setattr(OP, "quick_check", lambda *a, **k: {"rows": [], "errors": ["NVDA: timeout"], "at": "x",
                                                             "data_source": "TWS (OPRA)"})
    fr, box = Fresh(), {}
    r = SV.refresh_held(box, {}, {"agg": {"NVDA": {}}}, "MGN", None, fr)
    assert r["n"] == 0 and fr.calls == [("failed", "yahoo_chains", "NVDA: timeout")]
    assert SV.refresh_held({}, {}, {"agg": {}}, "MGN") == {"skipped": "no held stock positions"}


def test_held_step_fails_loudly_and_skips_while_find_runs(monkeypatch):
    real = stocks_api.refresh_held_chains

    async def none(_a):
        return {"n": 0, "of": 3, "errors": ["AAPL: no chain"]}
    monkeypatch.setattr(stocks_api, "refresh_held_chains", none)
    try:
        asyncio.run(update._run_step("held_chains"))
        raise AssertionError("should fail")
    except RuntimeError as e:
        assert "AAPL: no chain" in str(e)
    monkeypatch.setitem(stocks_api._job, "state", "running")
    r = asyncio.run(real("MGN"))
    assert "Find ideas is running" in r["skipped"]


def test_find_step_starts_the_job_and_returns(monkeypatch):
    started = []

    async def post_find(body):
        started.append(body.account)
        stocks_api._job.update(state="running", typical_s=1080)
        return {}
    monkeypatch.setattr(stocks_api, "post_find", post_find)
    monkeypatch.setattr(stocks_api, "_job", {})
    r = asyncio.run(asyncio.wait_for(update._run_step("find"), 2))   # used to wait the whole ~18 min
    assert started and "18 min" in r["detail"]


def test_scopes_include_held_chains():
    assert "held_chains" in update.steps_for("quick")
    assert update.steps_for("held") == ["positions", "held_chains"]
