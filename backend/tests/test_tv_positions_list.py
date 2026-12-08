from trading_hub.positions import tv_list


def test_list_groups_by_alias_maps_indexes_and_skips_closed(tmp_path):
    legs = [{"account": "SMSF", "underlying": "SPX", "secType": "OPT", "position": -2},
            {"account": "SMSF", "underlying": "JNJ", "secType": "OPT", "position": 1},
            {"account": "MGN", "underlying": "BRK B", "secType": "STK", "position": 10},
            {"account": "MGN", "underlying": "AAPL", "secType": "STK", "position": 0},
            {"account": "MGN", "underlying": "USD", "secType": "CASH", "position": 5}]
    txt = tv_list.build(legs)
    assert txt == "###MGN\nBRK.B\n###SMSF\nJNJ\nTVC:SPX\n"
    p = tv_list.write(legs, root=tmp_path)
    assert p.read_text(encoding="utf-8") == txt
    assert tv_list.build([]) == ""


def test_empty_cycle_keeps_last_good_file(tmp_path):
    good = [{"account": "MGN", "underlying": "SPY", "secType": "OPT", "position": 1}]
    p = tv_list.write(good, root=tmp_path)
    assert tv_list.write([], root=tmp_path) is None
    assert p.read_text(encoding="utf-8") == "###MGN\nSPY\n"
