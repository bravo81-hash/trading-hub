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


def test_confirmed_flat_book_clears_after_timeout(tmp_path):
    tv_list._flat_since[0] = None
    good = [{"account": "MGN", "underlying": "SPY", "secType": "OPT", "position": 1}]
    p = tv_list.write(good, root=tmp_path, now=1000.0)
    # TWS not answering (not confirmed): kept however long
    assert tv_list.write([], root=tmp_path, now=1000.0 + 30 * 3600) is None and p.read_text(encoding="utf-8")
    # confirmed flat: the clock starts now; 5 h later still kept
    assert tv_list.write([], root=tmp_path, confirmed=True, now=200000.0) is None
    assert tv_list.write([], root=tmp_path, confirmed=True, now=200000.0 + 5 * 3600) is None
    # 6 h of confirmed-flat cycles: cleared; an empty file isn't rewritten again
    assert tv_list.write([], root=tmp_path, confirmed=True, now=200000.0 + 6 * 3600) == p
    assert p.read_text(encoding="utf-8") == ""
    assert tv_list.write([], root=tmp_path, confirmed=True, now=200000.0 + 9 * 3600) is None
    # legs again: written, and the flat clock resets
    assert tv_list.write(good, root=tmp_path, now=300000.0) == p and tv_list._flat_since[0] is None
    tv_list._flat_since[0] = None


def test_real_canonical_legs_are_listed(tmp_path):
    """Pin the shape: legs come from canonical.normalize_position (field "qty"), not hand-made dicts."""
    from types import SimpleNamespace as NS
    from trading_hub.positions import canonical

    def pos(acct, sym, sec, qty):
        c = NS(conId=1, secType=sec, symbol=sym, tradingClass=sym, lastTradeDateOrContractMonth="20261218",
               strike=100.0 if sec == "OPT" else 0, right="P" if sec == "OPT" else "", multiplier="100" if sec == "OPT" else "1",
               localSymbol=sym, currency="USD", exchange="SMART", primaryExchange="")
        return NS(account=acct, contract=c, position=qty, avgCost=1.0)

    legs = [canonical.normalize_position(p) for p in (pos("SMSF", "SPX", "OPT", -2), pos("MGN", "IWM", "STK", 0),
                                                       pos("MGN", "JNJ", "STK", 50))]
    assert tv_list.build(legs) == "###MGN\nJNJ\n###SMSF\nTVC:SPX\n"


def test_asx_share_gets_its_exchange_prefix():
    legs = [{"account": "SMSF", "underlying": "EVN", "secType": "STK", "qty": 250, "currency": "AUD"},
            {"account": "SMSF", "underlying": "EVN", "secType": "OPT", "qty": 1, "currency": "USD"}]
    assert tv_list.build(legs) == "###SMSF\nASX:EVN\nEVN\n"
