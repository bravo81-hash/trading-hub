from types import SimpleNamespace

from trading_hub.index import service as S


def _st(per, rates=None):
    return SimpleNamespace(extras={"risk": {"per_account": per, "_feed": {"usd_rates": rates or {}}}})


def test_nav_for_lots_converts_a_non_usd_account_with_ibkrs_rate():
    per = {"MGN": {"nav": 300_000, "nav_currency": "AUD"}, "SMSF": {"nav": 176_000, "nav_currency": "AUD"}}
    st = _st(per, {"MGN": 1.6, "SMSF": 1.6})
    assert S.nav_min(st) == 110_000
    assert S.nav_min(st, "MGN") == 187_500
    assert S.nav_min(_st(per, {"MGN": 1.6})) is None  # no rate for SMSF: missing, never mixed currencies
    assert S.nav_min(_st({"X": {"nav": 50_000, "nav_currency": "USD"}})) == 50_000
