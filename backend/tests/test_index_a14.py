"""F1 A14 scanner (index/a14.py): chain fetch through a fake TwsChain, smiles, scan, curve, next id."""
import asyncio
import math
from datetime import datetime

import numpy as np
import pandas as pd

from trading_hub.core import clock
from trading_hub.index import a14
from trading_hub.review.backtest import put_price

NOW = datetime(2026, 12, 2, 11, 0, tzinfo=clock.ET)  # Wednesday
EXP = "20270122"  # Friday, 51 DTE: inside the rule's 42-56 window
EXP2 = "20270115"  # 44 DTE: a calendar's front month (lower IV: contango)
DTES = {EXP: 51, EXP2: 44}
SPOT = 6000.0


def smile_iv(k, F=SPOT, T=51 / 365):
    m = math.log(k / F) / (0.16 * math.sqrt(T))
    return max(0.16 - 0.03 * m + 0.004 * m * m, 0.06)


class FakeChain:
    def __init__(self, spot=SPOT):
        self.spot = spot

    async def option_params_for(self, sym):
        strikes = [float(k) for k in range(4500, 6600, 5)]
        return self.spot, {e: ("SPXW", strikes, e) for e in (EXP, EXP2, "20261204")}

    async def quotes(self, sym, grid):
        rows = []
        for e, k, r, _cls in grid:
            T = DTES[e] / 365
            iv = smile_iv(k, T=T) - (0.01 if e == EXP2 else 0)
            p = float(put_price(SPOT, k, T, iv))
            if r == "C":
                p = p + SPOT - k  # parity with zero rates
            rows.append({"expiry": e, "strike": k, "right": r, "bid": p * 0.99, "ask": p * 1.01, "mid": p, "ib_iv": iv})
        return rows


def blob():
    return asyncio.run(a14.fetch_chain(FakeChain(), symbols=("SPX",), now=NOW))


def test_fetch_chain_keeps_rule_expiry_and_fits_iv():
    b = blob()
    rows = b["symbols"]["SPX"]["rows"]
    assert {r["expiry"] for r in rows} == {EXP, EXP2}  # 2 DTE expiry is outside 7-110
    assert all(r["trading_class"] == "SPXW" for r in rows)
    sm = a14.smiles(b["symbols"]["SPX"])[EXP]
    assert abs(sm["F"] - SPOT) < 1
    assert abs(float(a14.iv_at(sm, 5700)) - smile_iv(5700)) < 0.003


def test_scan_ranks_and_labels():
    out = a14.scan(blob(), rv={"SPX": 0.12}, symbols=("SPX",))
    assert "error" not in out and out["count"] > 10
    c = out["candidates"][0]
    assert c["rule"] and c["upper"] > c["short"] > c["lower"] and c["L"] >= c["U"]
    assert c["h"] == a14.DEFAULT_HOLD and c["risk"] > 0
    assert [lg["qty"] for lg in c["legs"]] == [1, -2, 1] and c["legs"][0]["tradingClass"] == "SPXW"
    assert {h["expiry"] for h in out["heat"]} == {EXP, EXP2}


def test_scan_without_chain_is_an_error_not_empty():
    assert "error" in a14.scan(None)


def test_hold_days_uses_typical_hold_then_default():
    assert a14.hold_days(49, None, {"46–70": 20.4}) == 20
    assert a14.hold_days(49) == a14.DEFAULT_HOLD
    assert a14.hold_days(5, 14) == 4


def test_curve_and_trend():
    cv = a14.curve(blob(), "SPX", EXP, 6000, 5900, 5775)
    assert len(cv["S"]) == 161 and cv["h"] == a14.DEFAULT_HOLD
    assert "error" in a14.curve(blob(), "SPX", "20270101", 6000, 5900, 5775)
    s = pd.Series(np.linspace(100, 121, 30), index=[f"2026-11-{i:02d}" for i in range(1, 31)])
    t = a14.trend(s)
    assert t["vs_sma20"] > 0 and a14.trend(s.iloc[:10]) is None


def test_next_id_needs_backtest_data():
    assert a14.next_id("SPX", blob(), None, 100000, None) is None
    D = {"vix": np.array([0.15]), "vix3m": np.array([0.18])}
    import trading_hub.review.backtest as bt
    orig = bt.sd_now
    bt.sd_now = lambda D, u, dte: 0.05
    try:
        n = a14.next_id("SPX", blob(), D, 200000, {"vs_sma20": 1.5})
    finally:
        bt.sd_now = orig
    assert n["expiry"] == EXP and n["tilt"] == 0.2 and n["upper"] > n["short"] > n["lower"]
    assert n["lower"] <= 2 * n["short"] - n["upper"]  # lower wing at least as wide as the upper
    assert n["lots"]["Stand aside"] == 0


def test_f49_tent_from_the_chain():
    from trading_hub.index import f49
    out = f49.scan(blob(), {"SPX": "Half size"}, 200000)
    s = out["SPX"]
    assert s["expiry"] == EXP and s["straddle"] > 0 and len(s["cands"]) == 3
    rule = next(c for c in s["cands"] if c["rule"])
    assert rule["short"] < SPOT and rule["L"] >= rule["U"] and rule["quoted"]
    assert rule["lots"] == int(rule["lots_full"] * 0.5) or rule["lots"] <= rule["lots_full"]
    assert out["RUT"]["note"].startswith("No chain")
    assert f49.scan(blob(), {}, 200000)["SPX"]["cands"][0]["lots"] is None  # unknown size: lots missing, not zero


def test_today_pick_ranks_cells_and_keeps_unknowns_unknown():
    from trading_hub.index import pick
    rows = [{"strategy": "A14", "open": False, "ret": 6.0, "dit": 12, "dte0": 49, "vs20": 1.2},
            {"strategy": "A14", "open": False, "ret": -4.0, "dit": 20, "dte0": 50, "vs20": -0.5},
            {"strategy": "A14", "open": False, "ret": 8.0, "dit": 16, "dte0": 45, "vs20": 0.4},
            {"strategy": "TimeEdge", "open": False, "ret": 3.0, "dit": 5, "dte0": 15, "vs20": 0.1}]
    st = pick.a14_stats(rows, {"SPX": {"vs_sma20": 1.0}})
    assert st["n"] == 3 and st["by_dte"]["46–70"]["n"] == 2 and pick.typical_hold(st) == {"46–70": 16.0}
    out = pick.today(blob(), ivts=0.85, front=0.8, stats=st, evidence_trades=[{"vix_vix3m": 0.8, "pnl": 100.0}],
                     gates={"SPX": [{"name": "TimeEdge", "pass": None, "checks": [{"label": "x", "ok": None, "value": "–"}]}]},
                     rv={"SPX": 0.12})
    spx = {c["structure"]: c for c in out["cells"] if c["sym"] == "SPX"}
    assert spx["bwb"]["best"]["structure"] == "bwb" and spx["bwb"]["checks_ok"]
    assert spx["calendar"]["best"] and spx["calendar"]["best"]["legs"][0]["qty"] == -1
    assert not spx["calendar"]["checks_ok"] and "not all known" in spx["calendar"]["checks"][1]["text"]
    assert out["pick"] == {"sym": "SPX", "structure": "bwb", "checks_ok": True}
    rut = [c for c in out["cells"] if c["sym"] == "RUT"]
    assert all(c["best"] is None for c in rut) and rut[0]["checks"][0]["ok"] is None  # no RUT trend: unknown
    assert "error" in pick.today(None, ivts=None, front=None, stats=st, evidence_trades=[], gates={}, rv={})


def test_fly_filters_and_skew_test_on_each_candidate():
    out = a14.scan(blob(), rv={"SPX": 0.12}, symbols=("SPX",), settings={"index": {"bwb_filters": {"max_loss_usd_max": 1.0}}})
    c = out["candidates"][0]
    assert set(c["filters"]) == {"delta", "theta", "vega", "debit %", "max loss", "skew"}
    assert c["filters"]["max loss"]["ok"] is False  # the setting overrides FLY's default
    assert c["body_rich"] is not None and a14.body_rich([6000, 5900, 5775], [0.15, 0.16, 0.18]) == round(16 - (18 + 125 / 225 * -3), 3)


def test_realised_vol_skips_a_bad_index_close():
    # Grok's 6 Dec audit: one bad print (an 88% "move") must not feed RV20 and with it every model P(profit)
    import math as _m
    good = [5000 * _m.exp(0.01 * ((-1) ** i)) for i in range(30)]
    clean = a14.realised_vol(good)
    spiked = good[:-5] + [good[-5] * 1.88] + good[-4:]
    assert clean is not None and abs(a14.realised_vol(spiked) - clean) < 0.05
    assert a14.realised_vol([5000.0, 9400.0] * 15) is None  # nothing usable left: missing, not a number


def test_a_tent_priced_as_free_money_is_dropped_not_sized():
    """22 Dec 2026: a bad quote made the worst case a gain, and the old $5 floor on risk sized it at thousands of lots."""
    from trading_hub.index import f49
    b = blob()
    rule = next(c for c in f49.scan(b, {"SPX": "Full size"}, 200000)["SPX"]["cands"] if c["rule"])
    q = next(r for r in b["symbols"]["SPX"]["rows"] if (r["expiry"], r["strike"], r["right"]) == (EXP, rule["short"], "P"))
    q.update({k: q[k] + rule["L"] for k in ("bid", "ask", "mid")})
    cands = f49.scan(b, {"SPX": "Full size"}, 200000)["SPX"]["cands"]
    assert all(c["short"] != rule["short"] for c in cands)
    assert all(c["risk"] >= 100 * a14.MIN_RISK for c in cands)
