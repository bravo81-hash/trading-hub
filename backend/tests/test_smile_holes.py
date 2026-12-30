"""BUG-197, BUG-198 (30 Dec 2026): MGN's 5% day read 2.1% on 28 Dec and 8.0% on 29 Dec with the same trades. The recorded SPX volatilities had
holes, elsewhere each day. `fixtures/smiles_dec28_29.json` is what the recorder kept on those two days."""
import asyncio
import json
import math
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pytest

from trading_hub.core import clock, db
from trading_hub.market import chain, surface
from trading_hub.market.store import Store
from trading_hub.risk import badday, gap, limits, model

DAYS = json.loads((Path(__file__).parent / "fixtures" / "smiles_dec28_29.json").read_text())
AT = {d: datetime.fromisoformat(d + "T15:45").replace(tzinfo=clock.ET) for d in DAYS}
IV = {"2027-01-29": .22, "2027-02-05": .21, "2027-05-21": .134, "2027-06-17": .142}
TRADES = {"diagonal 7725": [(-1, 7725, "C", "2027-05-21"), (1, 7750, "C", "2027-06-17")],
          "diagonal 7875": [(-1, 7875, "C", "2027-05-21"), (1, 7900, "C", "2027-06-17")],
          "far put butterfly": [(4, 6600, "P", "2027-02-05"), (-8, 6500, "P", "2027-02-05"), (4, 6350, "P", "2027-02-05")],
          "put butterfly": [(1, 7350, "P", "2027-02-05"), (-2, 7225, "P", "2027-02-05"), (1, 7025, "P", "2027-02-05")]}


def trade(name, spot, **over):
    legs = [{"qty": q, "strike": float(k), "right": r, "expiry": e, "root": "SPX", "open_price": 1.0, "mark": {"iv": IV[e], "mid": 1.0, "price": 1.0}}
            for q, k, r, e in TRADES[name]]
    return {"id": name, "name": name, "account": "MGN", "underlying": "SPX", "spot": spot, "margin": 5000.0, "legs": legs, **over}


def smiles(day, drop=lambda e, k: False):
    return {"SPX": {e: [list(z) for z in zip(*[(k, v) for k, v in zip(ks, ivs) if not drop(e, k)])] for e, (ks, ivs) in DAYS[day]["smiles"].items()}}


@pytest.mark.parametrize("name", TRADES)
def test_the_same_trade_reads_the_same_on_both_days(name):
    a, b = (badday.moves(model.prep(trade(name, 7400.0), AT[d]), AT[d], smiles(d))["day"] for d in DAYS)
    assert a == pytest.approx(b, abs=250)      # it was up to 5,300 apart
    if name.startswith("diagonal"):
        assert a[0] > 0 > a[1] and b[0] > 0 > b[1]      # 29 Dec read a loss on a fall as well


def test_a_hole_is_filled_by_the_other_expiries():
    for d, x in DAYS.items():
        today, err = date.fromisoformat(d), []
        for e, (ks, ivs) in x["smiles"].items():
            days = (gap._yyyymmdd(e) - today).days
            if 25 <= days <= 175:
                got, _ = gap._curve({k: v for k, v in x["smiles"].items() if k != e}, days, x["spot"], today)
                off = np.interp(np.log(np.array(ks) / x["spot"]) / (gap.SD * math.sqrt(days / 365)), gap._GRID, got) - np.array(ivs)
                err += list(np.abs(off - np.median(off)))
        assert len(err) > 100 and np.quantile(err, .95) < 0.0022


def test_two_recordings_never_share_their_shapes():
    """SPX and RUT take turns, and pages are worked out side by side: each recording keeps its own."""
    (d1, a), (d2, b) = DAYS.items()
    today, alone = date.fromisoformat(d1), [gap._curve(x["smiles"], 60, 7400.0, date.fromisoformat(d1))[0] for x in (a, b)]
    for _ in range(3):
        for x, want in zip((a, b), alone):
            assert np.array_equal(gap.curve(x["smiles"], 60, 7400.0, today)[0], want)
    assert [s is x["smiles"] for (s, _), x in zip(gap._smooth, (b, a))] == [True, True]


def test_losing_an_expirys_strikes_changes_little():
    d, now = "2026-12-29", AT["2026-12-29"]
    t = model.prep(trade("diagonal 7875", 7400.0), now)
    full = badday.moves(t, now, smiles(d))["day"]
    assert badday.moves(t, now, smiles(d, lambda e, k: e == "20270521" and k > 7000))["day"] == pytest.approx(full, abs=150)
    assert gap.thin_legs(t, (-5, 5), smiles(d), now) == 0


def test_strikes_nothing_backs_make_the_limit_an_estimate():
    """All expiries stop at 7,200: nothing says how the calls above it move, so the account is neither inside nor over."""
    d, now = "2026-12-29", AT["2026-12-29"]
    cut, t = smiles(d, lambda e, k: k > 7200), trade("diagonal 7875", 7400.0)
    margins = {"MGN": {"nav": 100000.0, "rate": 1.0}}
    grid, each = gap.gap_grid([t], now, smiles=cut), badday.rows([t], now, cut, 5.0, None)
    a = limits.evaluate([t], margins, grid, {"stress": 0.1}, 5.0, None, each)[0]
    assert grid["accounts"][0]["thin"] == grid["accounts"][0]["guessed"] == each[0]["guessed"] == 2
    assert not a["over"] and not a["checked"] and "a hole at the strikes of 2 of 2 option legs" in a["reason"] and "live volatility" not in a["reason"]
    whole = gap.gap_grid([t], now, smiles=smiles(d))
    assert limits.evaluate([t], margins, whole, {"stress": 0.1}, 5.0, None, each)[0]["over"]


def test_no_recording_at_all_keeps_each_strikes_volatility():
    t = model.prep(trade("put butterfly", 7400.0), AT["2026-12-29"])
    assert gap.slid(t, .05, {}, AT["2026-12-29"]) is None and gap.thin_legs(t, (-5, 5), {}, AT["2026-12-29"]) == 0


# ------------------------------------------------------------------ the recorder: a strike the expiry doesn't list
class Fake:
    """TWS lists every 5 for the near expiry, only every 50 for the far one."""
    def __init__(self):
        self.asked = []

    async def index_spot_and_params(self, sym, exch):
        return 7419.0, [{"trading_class": "SPXW", "expirations": ["20270119", "20270521"], "strikes": [float(k) for k in range(5000, 9500, 5)]}]

    def _has(self, g):
        return g[0] == "20270119" or g[1] % 50 == 0

    async def quotes(self, sym, grid):
        self.asked += grid
        from trading_hub.core.pricing import bs_price
        out = []
        for e, k, r, cls in grid:
            if self._has((e, k)):
                t = (date(int(e[:4]), int(e[4:6]), int(e[6:])) - date(2026, 12, 28)).days / 365
                p = bs_price(7419.0, k, t, 0.0, 0.0, 0.16, r)
                out.append({"expiry": e, "strike": k, "right": r, "bid": p * .99, "ask": p * 1.01, "mid": p, "ib_iv": .16, "trading_class": cls})
        return out

    def unlisted(self, sym, grid):
        return [g for g in grid if not self._has(g)]


def test_the_recorder_takes_a_strike_that_exists():
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    s, tws = Store(con, threading.RLock()), Fake()
    res = asyncio.run(surface.record_all(s, tws, AT["2026-12-28"], only=["SPX"]))
    assert "error" not in res["SPX"] and len(tws.asked) == len(set(tws.asked))      # nothing is asked or kept twice
    rows = [dict(r) for r in s.query("SELECT expiry, strike, right FROM quotes")]
    far = sorted({r["strike"] for r in rows if r["expiry"] == "20270521"})
    assert len(far) >= 17 and all(k % 50 == 0 for k in far) and far[0] < 5200 and far[-1] > 8900
    assert max(b - a for a, b in zip(far, far[1:])) <= 400
    assert {"C", "P"} == {r["right"] for r in rows if r["expiry"] == "20270521" and r["strike"] == 7400}       # the pair its forward comes from


def test_expected_moves_ask_only_for_their_own_strikes():
    """They ask for a few near and round strikes per expiry already: no stand-ins from the last expiry's list."""
    class Near(Fake):
        async def option_params_for(self, sym):
            ks = [float(k) for k in range(7000, 7805, 5)]
            return 7419.0, {"20270119": ("SPXW", ks, "20270119"), "20270521": ("SPXW", ks[::20], "20270521")}

        def unlisted(self, sym, grid):
            raise AssertionError("not for expected moves")
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.row_factory = sqlite3.Row
    db.migrate(con)
    out = asyncio.run(surface.refresh_expected(Store(con, threading.RLock()), Near(), now=AT["2026-12-28"]))
    assert all("error" not in x for x in out["symbols"].values()) and out["symbols"]["SPX"]["expiries"]


def test_unlisted_is_what_tws_said_it_doesnt_have():
    keep = dict(chain._QUAL)
    try:
        chain._QUAL.clear()
        chain._QUAL.update({("SPX", "20270521", 7425.0, "C", "SPXW"): None, ("SPX", "20270521", 7400.0, "C", "SPXW"): object()})
        c = object.__new__(chain.TwsChain)
        grid = [("20270521", k, "C", "SPXW") for k in (7425, 7400.0, 7450.0)]
        assert c.unlisted("SPX", grid) == [("20270521", 7425, "C", "SPXW")]      # 7,450: TWS was not asked, or didn't answer
    finally:
        chain._QUAL.clear()
        chain._QUAL.update(keep)
