"""X: the cutover comparison between the hub and TWS Matcher."""
import json
from datetime import UTC, datetime

from trading_hub import config, cutover

S = {"accounts": {"MGN": "U7654321", "SMSF": "U1111111"}}
LINE = {"label": "SPX 20270318 7125P", "status": "MATCH", "ibkr_qty": -4, "one_qty": -4}


def _apps(hub_qty=-4, hub_theta=120.0, tm_theta=121.0, hub_up=True):
    hub = {"http://127.0.0.1:8800/api/positions": {"result": {"recon": {"accounts": {"MGN": [{**LINE, "ibkr_qty": hub_qty}]}}}},
           "http://127.0.0.1:8800/api/risk": {"result": {"per_account": {"MGN": {"by_ticker": [
               {"underlying": "SPX", "delta_dollars": 1000.0, "gamma_dollars": -50.0, "theta": hub_theta, "vega": None}]}}}}}
    tm = {"http://127.0.0.1:8787/api/state": {"accounts": {"U7654321": [LINE]}},
          "http://127.0.0.1:8787/api/risk": {"metrics": {"per_account": {"U7654321": {"by_ticker": [
              {"underlying": "SPX", "delta_dollars": 1003.0, "gamma_dollars": -50.0, "theta": tm_theta, "vega": None}]}}}}}
    data = {**(hub if hub_up else {}), **tm}
    return lambda url: data.get(url)


def test_matching_apps_pass_and_ids_become_aliases():
    r = cutover.run(S, _apps())
    assert r["ok"] and r["positions"]["lines"] == 1 and r["risk"]["missing_both"] == ["MGN SPX vega"]
    assert "U7654321" not in json.dumps(r)


def test_a_quantity_or_greek_difference_fails():
    r = cutover.run(S, _apps(hub_qty=-3))
    assert not r["ok"] and r["positions"]["diffs"][0]["hub"] == ("MATCH", -3, -4)
    r = cutover.run(S, _apps(hub_theta=60.0))
    assert not r["ok"] and r["risk"]["diffs"][0]["greek"] == "theta"


def test_hub_down_is_not_compared_never_passed():
    r = cutover.run(S, _apps(hub_up=False))
    assert r["ok"] is False and r["positions"]["ok"] is None and r["risk"]["ok"] is None


def test_summary_needs_five_clean_trading_days(hub_root):
    for i, ok in enumerate([True, True, True, True, False, True]):
        day = datetime(2026, 12, 7 + i, 15, tzinfo=UTC)
        rec = cutover.run(S, _apps(hub_qty=-4 if ok else -3), now=day)
        cutover.log(rec)
    s = cutover.summary()
    assert not s["ready"] and (config.root() / "data" / "cutover.jsonl").exists()
    for i in range(4):
        cutover.log(cutover.run(S, _apps(), now=datetime(2026, 12, 14 + i, 15, tzinfo=UTC)))
    assert cutover.summary()["ready"]
