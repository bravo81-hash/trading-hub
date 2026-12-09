"""9 Dec 2026: chains stayed a day old in a live session. Held chains ran last, behind a 10+ minute FLY step, and a
chain refresh clicked while an update ran was dropped. Now held chains run before FLY, and a request joins the run."""
import asyncio
from types import SimpleNamespace as NS

from trading_hub import state
from trading_hub.system import update


def test_held_chains_run_before_the_fly_chains():
    q = update.steps_for("quick")
    assert q.index("held_chains") < q.index("fly_chains")


def test_a_request_while_an_update_runs_joins_it_and_goes_next():
    order = []

    async def runner(key):
        order.append(key)
        if key == "index_chain":   # while the index chain runs, ask for held chains and the macro bars
            assert update.enqueue(["positions", "held_chains", "macro"]) == ["held_chains", "macro"]
        await asyncio.sleep(0)
        return {}

    st = state.get()
    old = st.tws
    try:
        st.tws = NS(status=NS(connected=True), ib=object())
        assert asyncio.run(update.run("manual", runner=runner, only=["positions", "index_chain", "fly_chains", "expected"]))
    finally:
        st.tws = old
    tws_order = [k for k in order if k in ("index_chain", "held_chains", "fly_chains", "expected")]
    assert tws_order == ["index_chain", "held_chains", "fly_chains", "expected"]   # the asked step jumped the queue
    assert "macro" in order                                                          # an added web step still ran
    assert all(s["state"] == "done" for s in update.status["steps"])
    assert update.enqueue(["held_chains"]) == []                                     # nothing running: nothing queued
