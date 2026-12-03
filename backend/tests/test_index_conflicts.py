"""A13 conflict check (index/conflicts.py), FLY's cases with legs from the C1 positions cycle."""
from trading_hub.index import conflicts as cf

LEGS = [{"account": "MGN", "underlying": "SPX", "tradingClass": "SPXW", "expiry": "20270115", "right": "P",
         "strike": 7325.0, "qty": -2.0},
        {"account": "SMSF", "underlying": "SPX", "tradingClass": "SPX", "expiry": "20270115", "right": "C",
         "strike": 8000.0, "qty": 1.0},
        {"account": "MGN", "underlying": "RUT", "tradingClass": "RUTW", "expiry": "20270115", "right": "P",
         "strike": 2300.0, "qty": -1.0}]
POS = {"legs": LEGS}


def leg(qty, right, strike, cls="SPXW", exp="20270115"):
    return {"qty": qty, "right": right, "strike": strike, "expiry": exp, "tradingClass": cls}


def test_opposite_side_blocks_same_side_flags():
    chk = cf.position_check(POS, {}, "MGN")
    assert chk.status == "live" and len(chk.held) == 1  # SMSF leg and RUT leg filtered out
    opp = cf.find_conflicts([leg(1, "P", 7325)], chk)
    assert opp[0].kind == "opposite" and opp[0].blocking
    same = cf.find_conflicts([leg(-1, "P", 7325)], chk)
    assert same[0].kind == "same" and not same[0].blocking


def test_skip_same_side_blocks():
    cands = cf.annotate([{"legs": [leg(-1, "P", 7325)]}], cf.position_check(POS, {}, "MGN"),
                        {"index": {"skip_same_side": True}})
    assert cands[0]["blocked"] and cands[0]["conflict_check"] == "live"


def test_avoid_list_and_held_line():
    s = {"index": {"avoid": ["SPXW 20270115 C 8100", "-1 SPX 2027-01-15 7000P", "rubbish", "RUT 20270115 P 2300"]}}
    chk = cf.position_check(POS, s, "MGN")
    assert chk.bad_lines == ["rubbish"] and len(chk.avoid) == 2  # the RUT line is for the RUT scan
    out = cf.find_conflicts([leg(-1, "C", 8100), leg(1, "P", 7000)], chk)
    assert [c.kind for c in out] == ["avoid", "opposite"] and all(c.blocking for c in out)


def test_spx_vs_spxw_mismatch_is_named():
    chk = cf.position_check(POS, {}, None)
    out = cf.find_conflicts([leg(-1, "C", 8000, cls="SPXW")], chk)
    assert out[0].kind == "opposite" and "SPXW" in out[0].text


def test_rut_scan_reads_rut_legs():
    chk = cf.position_check(POS, {}, "MGN", underlying="RUT")
    assert [h.strike for h in chk.held] == [2300.0]


def test_no_positions_is_not_checked_never_clear():
    chk = cf.position_check(None, {}, "MGN")
    c = cf.annotate([{"legs": [leg(1, "P", 7325)]}], chk, {})[0]
    assert c["conflict_check"] == "not_checked" and "not checked" in chk.summary
    off = cf.position_check(POS, {"index": {"check_live": False}}, "MGN")
    assert off.status == "not_checked" and not off.held
