"""12 Dec 2026 (new-strategies Step 2 PR 1): the Stocks jade lizard follows the decision snapshot's regime gates.

No regime of its own: a gate that fails moves the card to skipped, a missing gate is never shown as a pass."""
from trading_hub.index import board
from trading_hub.stocks import regime_gate as RG


def _gates(term, front):
    fr = None if front is None else {"name": "VIX9D/VIX", "ok": front < board.FRONT_MAX, "value": front, "rule": "under 0.96"}
    return {"ts": board.ts_gate_for("a14", term, "close", 20.0), "front": fr}


def _run():
    jade = {"key": "jade", "name": "Defined-Risk Jade Lizard"}
    put = {"key": "bull_put", "name": "Bull Put Spread"}
    return {"rows": [{"cs": {"ticker": "QQQ"}, "top": [put, jade], "skipped": []},
                     {"cs": {"ticker": "AAPL"}, "top": [jade], "skipped": [], "no_trade": None},
                     {"cs": {"ticker": "MSFT"}, "top": [put], "skipped": []}]}


def test_pass_keeps_and_tags_the_card():
    out = RG.apply(_run(), _gates(0.85, 0.90))
    j = out["rows"][0]["top"][1]
    assert j["regime_gate"]["status"] == "pass" and "VIX/VIX3M 0.850" in j["regime_gate"]["text"]
    assert "regime_gate" not in out["rows"][0]["top"][0]


def test_failing_gate_moves_the_card_to_skipped():
    src = _run()
    out = RG.apply(src, _gates(0.93, 0.90))
    assert [c["key"] for c in out["rows"][0]["top"]] == ["bull_put"]
    assert out["rows"][0]["skipped"][-1][0] == "Defined-Risk Jade Lizard" and "VIX/VIX3M" in out["rows"][0]["skipped"][-1][1]
    assert out["rows"][1]["top"] == [] and out["rows"][1]["no_trade"].startswith("Regime gate fails")
    assert out["rows"][2] is src["rows"][2]
    assert len(src["rows"][0]["top"]) == 2      # the stored run is never changed
    out2 = RG.apply(_run(), _gates(0.85, 0.99))
    assert "VIX9D/VIX" in out2["rows"][1]["no_trade"]


def test_missing_gate_is_never_a_pass():
    for g in (None, {}, _gates(None, 0.9), _gates(0.85, None)):
        out = RG.apply(_run(), g)
        j = out["rows"][1]["top"][0]
        assert j["regime_gate"]["status"] == "missing", g


def test_run_without_a_jade_card_is_returned_as_is():
    src = {"rows": [{"cs": {"ticker": "MSFT"}, "top": [{"key": "bull_put"}], "skipped": []}]}
    assert RG.apply(src, None) is src and RG.apply(None, None) is None


def test_quick_endpoint_applies_jade_regime_gate(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from trading_hub.api import stocks as api_stocks

    monkeypatch.setattr(api_stocks, "_ctx", lambda: (SimpleNamespace(), {}, {}, {}))
    monkeypatch.setattr(api_stocks.SV, "run_quick", lambda *a, **kw: _run())

    import trading_hub.snapshot as snap
    monkeypatch.setattr(snap, "get", lambda _st: SimpleNamespace(gates=_gates(0.93, 0.90)))
    blocked = asyncio.run(api_stocks.get_quick("QQQ", account="MGN", demo=True))
    assert [c["key"] for c in blocked["rows"][0]["top"]] == ["bull_put"]
    assert blocked["rows"][0]["skipped"][-1][0] == "Defined-Risk Jade Lizard"
    assert blocked["rows"][1]["top"] == [] and blocked["rows"][1]["no_trade"].startswith("Regime gate fails")

    monkeypatch.setattr(snap, "get", lambda _st: SimpleNamespace(gates=_gates(0.85, 0.90)))
    passed = asyncio.run(api_stocks.get_quick("QQQ", account="MGN", demo=True))
    assert passed["rows"][0]["top"][1]["regime_gate"]["status"] == "pass"
