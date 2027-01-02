"""5 Dec 2026 exit rules (docs/research/EXITS.md, approved by Bhavik): conditional SPX A14 stop, regime exits,
A14 roll-out only, F49 7 DTE, the put BWB card, Flyagonal stop."""
import json
from pathlib import Path

import pytest

from trading_hub.risk import plans
from trading_hub.risk.model import prep

BOOK = json.loads((Path(__file__).parent / "fixtures" / "c3_book.json").read_text(encoding="utf-8"))
from datetime import datetime  # noqa: E402
NOW = datetime.fromisoformat(BOOK["now"])


def at(i, pct, ivts=None, **k):
    t = prep({**BOOK["trades"][i], **k}, NOW)
    assert t["basis"] != "partial"
    t["total_pct"] = pct
    t["ivts_close"] = None if ivts is None else {"value": ivts, "date": "2026-12-04"}
    return t


def test_spx_a14_stop_is_a_review_in_a_calm_curve_and_an_exit_when_stressed_or_unknown():
    calm = plans.plan_of(at(0, -22, 0.85), NOW)
    assert calm["act"] == "review" and "0.95" in calm["why"]
    assert plans.plan_of(at(0, -22, 0.97), NOW)["act"] == "exit"
    unknown = plans.plan_of(at(0, -22, None), NOW)
    assert unknown["act"] == "exit" and "unknown" in unknown["why"]  # missing is never a pass


def test_a14_exits_at_the_vix_line_on_both_indexes_and_rut_keeps_its_stop():
    assert plans.plan_of(at(1, -22, 0.85), NOW)["act"] == "exit"
    for i in (0, 1):                                            # 2 Jan 2027: SPX too, and at 0.95 instead of 1.00
        out = plans.plan_of(at(i, 1.0, 0.95), NOW)
        assert (out["act"], out["label"]) == ("exit", "Exit: VIX line"), i
        assert plans.plan_of(at(i, 1.0, 0.94), NOW)["act"] != "exit"


def test_a14_past_the_decide_line_is_a_review_and_never_a_reshape():
    p = plans.plan_of(at(0, -8, 0.85), NOW)
    assert p["act"] == "review" and "reshap" in p["why"].lower()
    assert p["adj"]["ok"] in ("no", "roll out", "?", "wait")
    if p["adj"]["ok"] != "no":
        assert "never reshape" in p["how"]


def test_calendar_cards_exit_when_the_curve_inverts():
    assert plans.plan_of(at(2, 1.0, 1.01), NOW)["label"] == "Exit: VIX line"
    assert plans.CARDS["Flyagonal"]["stop"] == -15


def test_f49_time_stop_is_7_dte():
    assert plans.CARDS["F49"]["time_dte"] == 7


@pytest.mark.parametrize("entry_dte,below", [(60, False), (90, True), (None, True)])
def test_put_bwb_card_adds_the_close_below_shorts_exit_for_long_entries(entry_dte, below):
    c = plans.card_for({"strategy": "Put BWB", "entry_dte": entry_dte})
    assert (c["tp"], c["time_dte"], c.get("stop"), c["below_shorts"]) == (10, 21, None, below)


def test_put_bwb_names_are_classified_but_a14_wins():
    from trading_hub.risk import feed
    import re
    cls = lambda text: next((lab for lab, pats in feed.STRATS if any(re.search(p, text.upper()) for p in pats)), None)  # noqa: E731
    assert cls("SPX PUT BWB 60D") == "Put BWB" and cls("A14 SPX BWB") == "A14"
