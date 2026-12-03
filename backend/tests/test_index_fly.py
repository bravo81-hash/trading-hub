"""C5b FLY engine on the hub (index/fly): model and live chains, verdict, A13 conflicts, alternatives, SMSF."""
import asyncio
import math
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from trading_hub.core import clock
from trading_hub.core.pricing import bs_price
from trading_hub.index.fly import engine, live
from trading_hub.index.fly import strategies as S
from trading_hub.index.fly import verdict as V
from trading_hub.index.fly.settings import load_settings

NOW = datetime(2026, 12, 2, 15, 0, tzinfo=clock.ET)  # Wednesday, in the preferred window
SPOT = 6800.0


class FakeStore:
    def __init__(self, vix3m=True):
        idx = pd.bdate_range(end="2026-12-01", periods=300)
        rng = np.random.default_rng(1)
        close = SPOT * np.exp(np.cumsum(rng.normal(0.0003, 0.008, len(idx))))
        close = close * SPOT / close[-1]
        self._bars = pd.DataFrame({"o": close, "h": close * 1.004, "l": close * 0.996, "c": close, "v": 1e9}, index=idx)
        self._ser = {"VIX": pd.Series(16.0, index=idx), "VIX9D": pd.Series(15.0, index=idx),
                     "VIX3M": pd.Series(18.5, index=idx) if vix3m else pd.Series(dtype=float),
                     "VIX6M": pd.Series(19.5, index=idx)}
        self.meta: dict = {}

    def bars(self, sym):
        return self._bars.copy() if sym == "^GSPC" else pd.DataFrame()

    def dseries(self, sym):
        return self._ser.get(sym, pd.Series(dtype=float)).copy()

    def set_meta(self, k, v):
        self.meta[k] = v

    def get_meta(self, k):
        return self.meta.get(k)


def third_fridays(n=10):
    out, d = [], date(2026, 12, 1)
    while len(out) < n:
        fr = [d.replace(day=x) for x in range(1, 29) if d.replace(day=x).weekday() == 4]
        if fr[2] > NOW.date():
            out.append(fr[2])
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


class FakeChain:
    """SPX monthlies (class SPX, keyed by the Friday) with a skewed smile; IBKR greeks on half the quotes."""

    def __init__(self):
        self.exps = {f.strftime("%Y%m%d"): (f - NOW.date()).days for f in third_fridays()}
        self.asked = []

    async def option_params_for(self, sym):
        strikes = [float(k) for k in range(4000, 8500, 5)]
        return SPOT, {e: ("SPX", strikes, e) for e in self.exps}

    async def quotes(self, sym, grid):
        self.asked += grid
        rows = []
        for i, (e, k, r, cls) in enumerate(grid):
            T = self.exps[e] / 365
            iv = 0.16 + 0.25 * max(0.0, (SPOT - k) / SPOT) - 0.05 * max(0.0, (k - SPOT) / SPOT)
            p = bs_price(SPOT, k, T, 0.04, 0.013, iv, r)
            rows.append({"expiry": e, "strike": k, "right": r, "bid": p * 0.99, "ask": p * 1.01, "mid": p,
                         "ib_iv": iv if i % 2 else None, "delta": None, "theta": None, "vega": None, "gamma": None,
                         "con_id": 1000 + i, "trading_class": cls, "mdt": 1})
        return rows


def test_model_fly_scan_picks_and_labels_model():
    r = engine.scan(S.FLY, FakeStore(), {}, "MGN", None, now=NOW)
    assert r["status"] == "ok" and r["source"] == "model" and r["items"]
    assert r["pick_id"] == r["items"][0]["id"]
    assert any("MODEL" in n for n in r["notes"])
    v = r["verdict"]
    assert v["label"] and v["session"]["label"] == "preferred"
    assert v["decision"] != V.DECISION_YES  # model prices can never give an unqualified Yes
    assert r["position_check"]["status"] == "not_checked"
    pick = r["items"][0]
    assert len(pick["legs"]) == 5 and {lg["right"] for lg in pick["legs"]} == {"P", "C"}
    assert pick["smsf"] is None
    assert len(r["alternatives"]) <= 4 and all(a["rank"] >= 2 for a in r["alternatives"])


def test_smsf_fly_uses_same_expiry_or_put_hedges_and_passes_smsf():
    r = engine.scan(S.FLY, FakeStore(), {}, "SMSF", None, now=NOW)
    assert r["status"] == "ok" and r["items"]
    for it in r["items"]:
        assert it["smsf"]["status"] != "Blocked", it["id"]  # no call calendar/diagonal on SPX


def test_call_calendar_is_blocked_in_smsf():
    r = engine.scan(S.CALL_CAL, FakeStore(), {}, "SMSF", None, now=NOW)
    assert r["status"] == "blocked" and not r["items"]


def test_calendar_scan_has_conditions_and_event_note():
    r = engine.scan(S.PUT_CAL, FakeStore(), {}, "MGN", None, now=NOW)
    assert r["status"] == "ok" and r["items"]
    assert r["items"][0]["conditions"] and "filters" in r["items"][0]
    assert any("event" in n.lower() for n in r["notes"])
    r2 = engine.scan(S.PUT_CAL, FakeStore(), {}, "MGN", None, now=NOW, events=[{"date": "2026-12-03", "name": "CPI"}])
    assert r2["events"] and r2["events"][0]["name"] == "CPI"


def test_missing_history_is_an_error_not_a_default():
    s = FakeStore(vix3m=False)
    with pytest.raises(LookupError):
        engine.scan(S.FLY, s, {}, "MGN", None, now=NOW)


def test_live_chain_fetch_and_scan():
    st, ch = FakeStore(), FakeChain()
    settings = load_settings({})
    blob = asyncio.run(live.fetch(ch, S.FLY, settings, "MGN", vix=16.0, now=NOW))
    assert blob["pairs"] and blob["spot"] == SPOT
    rows = [r for v in blob["chains"].values() for r in v]
    assert {r["source"] for r in rows} == {"model"}  # the fake sends no IBKR delta: IV from the mid, labelled model
    assert all(r["mid"] > 0 for r in rows)
    assert len(ch.asked) < 2000  # narrow windows, not the full chain
    live.save(st, blob)
    r = engine.scan(S.FLY, st, {}, "MGN", None, now=NOW)
    assert r["source"] == "live" and r["chain_ts"] == blob["ts"] and r["items"]


def test_conflict_with_a_held_contract_skips_the_pick():
    st = FakeStore()
    first = engine.scan(S.FLY, st, {}, "MGN", None, now=NOW)
    pick = first["items"][0]
    short = next(lg for lg in pick["legs"] if lg["qty"] < 0 and lg["right"] == "P")
    positions = {"legs": [{"account": "MGN", "tradingClass": short["tradingClass"], "underlying": "SPX",
                           "expiry": short["expiry"], "right": "P", "strike": short["strike"], "qty": 2}]}
    r = engine.scan(S.FLY, st, {}, "MGN", positions, now=NOW)
    assert r["position_check"]["status"] == "live"
    blocked = {i["id"] for i in r["items"] if i["blocked"]}
    assert pick["id"] in blocked and r["pick_id"] not in blocked
    assert r["conflict_note"]


def test_risk_graph_and_overview():
    st = FakeStore()
    r = engine.scan(S.FLY, st, {}, "MGN", None, now=NOW)
    g = engine.risk(S.FLY, r["pick_id"], st, {}, "MGN", None, iv_shock=3.0, now=NOW)
    assert g["status"] == "ok" and len(g["x"]) == len(g["series"][0]["data"]) and g["strikes"]
    assert engine.risk(S.FLY, "nope", st, {}, "MGN", None, now=NOW)["status"] == "missing"
    ov = engine.overview(st, {}, "SMSF", None, now=NOW)
    by = {x["strategy"]: x for x in ov["rows"]}
    assert set(by) == set(S.ALL_STRATEGIES) and by[S.CALL_CAL]["status"] == "blocked"


def test_session_clock_uses_holidays_and_early_closes():
    assert V.session_status(datetime(2026, 12, 25, 11, 0, tzinfo=clock.ET)).label == "closed"
    s = V.session_status(datetime(2026, 11, 27, 12, 0, tzinfo=clock.ET))  # day after Thanksgiving, 13:00 close
    assert s.label == "preferred" and "11:30–13:00" in s.message
    # one session after Thu 24 Dec is Mon 28 Dec (Christmas Friday is a holiday)
    assert len(V.events_within(date(2026, 12, 24), 1, [{"date": "2026-12-28", "name": "x"}])) == 1
