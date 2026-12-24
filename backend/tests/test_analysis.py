"""B7 / B8 offline diagnostics: ONE performance, IBKR statements, trade attribution, CLI."""
import json

import pytest

from trading_hub.analysis import __main__ as cli
from trading_hub.analysis.attribution import attribute
from trading_hub.analysis.broker_statement import (
    nav_bridge_check,
    read_statement,
    statement_time,
    summary,
    trades,
)
from trading_hub.analysis.one_performance import (
    family,
    local_time,
    number,
    profile,
    read_report,
)
from trading_hub.core.clock import ET
from trading_hub.positions.service import Aliases

ALIAS = Aliases({"MGN": "U1111111"})
ONE_TO_ID = {"ONE": "U1111111"}

SUMMARY = (
    "Date/Time:{cap}\nFilter: All Positions\n"
    ",Account,TradeId,TradeName,Status,Underlying,PnL,PnLperc,MaxAbsRisk,OpenDate,CloseDate,Comms\n"
    ",2. ONE,181,A14 SPX,Closed,SPX,{pnl},0.4,10280.24,2/9/2026 06:08:00,1/10/2026 05:49:00,{comms}\n"
    ",2. ONE,182,BCS RUT,Closed,RUT,-50,-1,5000,2/8/2026 06:08:00,1/9/2026 05:49:00,10\n"
    ",2. ONE,183,X4,Open,SPX,20,1,2000,2/9/2026 06:08:00,,5\n"
    ",9. Private group,900,TEST,Closed,SPX,1,1,100,2/9/2026 06:08:00,1/10/2026 05:49:00,1\n"
    ",,Account,TradeId,Symbol,Qty,Transaction,PnL,CloseDate\n"
    ",,2. ONE,181,SPXW  261002P07000000,2,Buy,41.56,1/10/2026\n"
    ",,2. ONE,183,SPXW  261016P06000000,1,Sell,20,\n"
    ",,2. ONE,184,SPXW  261016P06000000,1,Sell,0,\n"
)


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


# ------------------------------------------------------------------ B7
def test_sydney_october_first_is_september_us_session():
    assert local_time("1/10/2026 05:49:00 AM").astimezone(ET).strftime("%Y-%m-%d") == "2026-09-30"
    assert local_time("5/10/2026 06:00:00 AM").astimezone(ET).strftime("%Y-%m-%d %H:%M") == "2026-10-04 15:00"


def test_missing_and_nonfinite_values_are_not_zero():
    for v in ("", "nan", "inf", None):
        assert number(v) is None
    assert number("-1,234.56") == -1234.56


def test_family_requires_explicit_token():
    assert family("30 SEP.BCS.MGN.SPX") == "BCS"
    assert family("AN_A14X_NAME") == "Unclassified"


def test_closed_trade_kept_and_headers_by_name(tmp_path):
    r = read_report(write(tmp_path, "s.csv", SUMMARY.format(cap="1/10/2026 06:00:00", pnl="41.56", comms="88.44")))
    assert r["metadata"]["filter"] == "All Positions"
    t = r["trades"][0]
    assert (t["account"], t["margin"], t["pnl"], t["status"]) == ("ONE", 10280.24, 41.56, "Closed")
    assert r["legs"][0]["trade_id"] == "181"


def test_profile_uses_aliases_and_hides_unmapped_group_names(tmp_path):
    p = write(tmp_path, "s.csv", SUMMARY.format(cap="1/10/2026 06:00:00", pnl="41.56", comms="88.44"))
    out = profile([p], {"ONE": "MGN"})
    text = json.dumps(out, default=str)
    assert "Private group" not in text and "U1111111" not in text
    assert out["unmapped_one_groups"] == 1
    assert out["months"] == ["2026-08", "2026-09"]  # close months in US time
    sep = {c["group"]: c for c in out["cohorts"] if c["month"] == "2026-09"}
    assert sep["All closed trades"]["lifetime_pnl"] == 41.56
    assert sep["A14"]["carried_from_earlier_month"] == 0
    assert out["worst_closed"]["2026-09"][0]["trade_id"] == "181"
    shared = out["shared_open_contracts"]
    assert shared == [{"account": "MGN", "symbol": "SPXW261016P06000000", "trade_ids": ["183", "184"]}]
    cmp = out["month_compare"][0]
    assert cmp["net_difference"] == pytest.approx(41.56 + 50)


def test_missing_commission_leaves_total_missing(tmp_path):
    p = write(tmp_path, "s.csv", SUMMARY.format(cap="1/10/2026 06:00:00", pnl="", comms=""))
    out = profile([p], {"ONE": "MGN"}, months=["2026-09"])
    c = next(c for c in out["cohorts"] if c["group"] == "All closed trades")
    assert c["lifetime_pnl"] is None and c["commission"] is None and c["missing_pnl"] == 1
    assert out["snapshots"][0]["accounts"]["MGN"]["pnl"] is None


def test_snapshot_bridge_within_month(tmp_path):
    a = write(tmp_path, "a.csv", SUMMARY.format(cap="2/9/2026 08:00:00", pnl="10", comms="1"))
    b = write(tmp_path, "b.csv", SUMMARY.format(cap="20/9/2026 08:00:00", pnl="41.56", comms="1"))
    out = profile([a, b], {"ONE": "MGN"}, months=["2026-09"])
    br = out["snapshot_bridge"][0]
    assert br["common_model_pnl_change"] == pytest.approx(31.56)
    assert br["closed_trade_revisions"] == [{"trade_id": "181", "before": 10.0, "after": 41.56}]


# ------------------------------------------------------------------ B8
def fixtures(status="Closed"):
    statement = {"account": "U1111111", "currency": "AUD", "sydney_times_verified": True, "sections": {
        "Financial Instrument Information": [{"Asset Category": "Equity and Index Options",
            "Symbol": "SPXW  261002P07000000", "Description": "SPXW 02OCT26 7000 P", "Conid": "10",
            "Underlying": "SPX", "Multiplier": "100", "Expiry": "2026-10-02", "Type": "P", "Strike": "7000"}],
        "Trades": [
            {"DataDiscriminator": "Order", "Asset Category": "Equity and Index Options", "Currency": "USD",
             "Symbol": "SPXW 02OCT26 7000 P", "Date/Time": "2026-09-02, 06:08:00", "Quantity": "1",
             "T. Price": "10", "Proceeds": "-1000", "Comm/Fee": "-1", "Realized P/L": "0", "MTM P/L": "10",
             "Code": "O", "_line": 1},
            {"DataDiscriminator": "Order", "Asset Category": "Equity and Index Options", "Currency": "USD",
             "Symbol": "SPXW 02OCT26 7000 P", "Date/Time": "2026-10-01, 05:49:00", "Quantity": "-1",
             "T. Price": "12", "Proceeds": "1200", "Comm/Fee": "-1", "Realized P/L": "198", "MTM P/L": "0",
             "Code": "C", "_line": 2}],
        "Open Positions": []}}
    detail = {"trades": [{"account": "ONE", "trade_id": "1", "trade_name": "A14", "underlying": "SPX",
                          "status": status, "pnl": 99}],
              "legs": [{"account": "ONE", "trade_id": "1", "Symbol": "SPXW  261002P07000000", "Underlying": "SPX",
                        "Expiry": "2/10/2026", "Qty": "1", "Price": "50", "Transaction": side, "Date": d}
                       for side, d in [("Buy", "2/9/2026 06:08:00"), ("Sell", "1/10/2026 05:49:00")]]}
    return statement, detail


def test_statement_dates_convert_to_us_month():
    assert statement_time("2026-10-01, 05:49:00", True).astimezone(ET).strftime("%Y-%m-%d") == "2026-09-30"
    with pytest.raises(ValueError):
        statement_time("2026-10-01, 05:49:00", False)


def test_order_rows_only_and_description_alias():
    st, _ = fixtures()
    st["sections"]["Trades"].append({**st["sections"]["Trades"][0], "DataDiscriminator": "SubTotal"})
    rows = trades(st)
    assert len(rows) == 2 and rows[0]["conId"] == "10"
    assert rows[0]["key"] == ("SPX", "20261002", 7000.0, "P")


def test_option_without_strike_has_no_key_instead_of_crashing():
    st, _ = fixtures()
    st["sections"]["Financial Instrument Information"][0].update(Strike="", Type="")
    assert trades(st)[0]["key"] is None


STATEMENT_CSV = (
    "Statement,Header,Field Name,Field Value\nStatement,Data,Title,Activity Statement\n"
    "Account Information,Header,Field Name,Field Value\nAccount Information,Data,Account,U1111111\n"
    "Account Information,Data,Base Currency,AUD\n"
    "Net Asset Value,Header,Asset Class,Prior Total\nNet Asset Value,Data,Total,100\n"
    "Net Asset Value,Header,Time Weighted Rate of Return\nNet Asset Value,Data,2%\n"
    "Change in NAV,Header,Field Name,Field Value\nChange in NAV,Data,Starting Value,100\n"
    "Change in NAV,Data,Mark-to-Market,7\nChange in NAV,Data,Deposits & Withdrawals,5\n"
    "Change in NAV,Data,Ending Value,112\n"
    "Notes/Legal Notes,Header,Type,Note\n"
    "Notes/Legal Notes,Data,Notes,All times are in Australian Eastern Daylight Time.\n"
)


def test_section_headers_change_columns_and_daylight_notes_accepted(tmp_path):
    st = read_statement(write(tmp_path, "U.csv", STATEMENT_CSV))
    assert st["twr"] == "2%"
    assert st["sections"]["Net Asset Value"][0]["Prior Total"] == "100"
    assert st["sydney_times_verified"]
    assert nav_bridge_check(st) == {"start": 100, "end": 112, "deposits": 5, "residual": 0, "reconciles": True}
    s = summary(st, ALIAS)
    assert s["account"] == "MGN" and "U1111111" not in json.dumps(s)


def test_statement_without_timezone_note_is_not_guessed(tmp_path):
    st = read_statement(write(tmp_path, "U.csv", STATEMENT_CSV.replace("Australian Eastern Daylight Time", "local time")))
    assert not st["sydney_times_verified"]


def test_cash_pnl_uses_broker_prices_and_commissions_once():
    st, detail = fixtures()
    r = attribute(detail, [st], ONE_TO_ID, ALIAS)
    t = r["trade_results"][0]
    assert t["broker_lifetime_pnl"] == 198 and t["allocation_status"] == "matched_statement"
    assert t["model_difference"] == 99 - 198
    assert r["allocations"][0]["price_delta"] == 40
    assert "U1111111" not in json.dumps(r, default=str) and t["account"] == "MGN"


def test_competing_trade_ids_are_not_guessed():
    st, detail = fixtures()
    detail["legs"].append({**detail["legs"][0], "trade_id": "2"})
    detail["trades"].append({**detail["trades"][0], "trade_id": "2"})
    r = attribute(detail, [st], ONE_TO_ID, ALIAS)
    assert r["trade_results"][0]["broker_lifetime_pnl"] is None
    assert any("Competing" in u["reason"] for u in r["unmatched"])


def test_partial_broker_fills_form_one_commit():
    st, detail = fixtures()
    buy = st["sections"]["Trades"][0]
    buy.update({"Quantity": ".5", "Proceeds": "-500", "Comm/Fee": "-.5"})
    st["sections"]["Trades"].append({**buy, "_line": 3, "Date/Time": "2026-09-02, 06:08:10"})
    r = attribute(detail, [st], ONE_TO_ID, ALIAS)
    assert r["trade_results"][0]["broker_lifetime_pnl"] == 198
    assert r["broker_allocated_rows"] == 3


def test_missing_commission_blocks_total():
    st, detail = fixtures()
    st["sections"]["Trades"][0]["Comm/Fee"] = ""
    assert attribute(detail, [st], ONE_TO_ID, ALIAS)["trade_results"][0]["broker_lifetime_pnl"] is None


def test_open_trade_without_mark_and_exercise_need_review():
    st, detail = fixtures("Open")
    detail["legs"] = detail["legs"][:1]
    st["sections"]["Trades"] = st["sections"]["Trades"][:1]
    assert attribute(detail, [st], ONE_TO_ID, ALIAS)["trade_results"][0]["reason"] == "Missing current broker mark"
    st, detail = fixtures()
    st["sections"]["Trades"][1]["Code"] = "C;Ex"
    assert attribute(detail, [st], ONE_TO_ID, ALIAS)["trade_results"][0]["broker_lifetime_pnl"] is None


def test_unmapped_one_group_is_counted_not_matched():
    st, detail = fixtures()
    r = attribute(detail, [st], {}, ALIAS)
    assert r["trade_results"] == [] and r["unmapped_one_trades"] == 1 and r["invalid_one_rows"] == []


# ------------------------------------------------------------------ CLI
SETTINGS = {"accounts": {"MGN": "U1111111"}, "positions": {"one_accounts": {"ONE": "MGN"}}}


def test_cli_perf_and_statement(tmp_path, capsys):
    p = write(tmp_path, "s.csv", SUMMARY.format(cap="1/10/2026 06:00:00", pnl="41.56", comms="88.44"))
    assert cli.main(["perf", str(p)], SETTINGS) == 0
    assert json.loads(capsys.readouterr().out)["trades_by_account"] == {"MGN": 3}
    out = tmp_path / "o.json"
    st = write(tmp_path, "U.csv", STATEMENT_CSV)
    assert cli.main(["--out", str(out), "statement", str(st)], SETTINGS) == 0
    assert json.loads(out.read_text(encoding="utf-8"))[0]["account"] == "MGN"


def test_cli_reports_a_missing_file(tmp_path, capsys):
    assert cli.main(["perf", str(tmp_path / "nope.csv")], SETTINGS) == 2
    assert "error" in capsys.readouterr().err


# ------------------------------------------------------------------ Codex on #15
def _open_with_marks(*marks):
    st, detail = fixtures("Open")
    detail["legs"] = detail["legs"][:1]
    st["sections"]["Trades"] = st["sections"]["Trades"][:1]
    sts = []
    for period, close in marks:
        s = {**st, "period": period, "sections": {**st["sections"], "Open Positions": [
            {"DataDiscriminator": "Summary", "Symbol": "SPXW  261002P07000000", "Close Price": close}]}}
        sts.append(s)
    return detail, sts


def test_open_trade_uses_the_newest_statement_mark_whatever_the_order():
    detail, sts = _open_with_marks(("January 1, 2026 - October 2, 2026", "15"),
                                   ("January 1, 2026 - September 1, 2026", "11"))
    # the older statement holds the buy; both carry the open position
    newer = {**sts[0], "sections": {**sts[0]["sections"], "Trades": []}}
    r = attribute(detail, [newer, sts[1]], ONE_TO_ID, ALIAS)
    assert r["trade_results"][0]["broker_lifetime_pnl"] == -1001 + 1500


def test_undated_statements_with_different_marks_give_no_mark():
    detail, sts = _open_with_marks(("", "15"), ("", "11"))
    r = attribute(detail, sts[:1] + [{**sts[1], "sections": {**sts[1]["sections"], "Trades": []}}], ONE_TO_ID, ALIAS)
    assert r["trade_results"][0]["reason"] == "Missing current broker mark"


def test_missing_option_multiplier_is_not_one():
    detail, sts = _open_with_marks(("January 1, 2026 - October 2, 2026", "15"))
    sts[0]["sections"]["Financial Instrument Information"] = [
        {**sts[0]["sections"]["Financial Instrument Information"][0], "Multiplier": ""}]
    r = attribute(detail, sts, ONE_TO_ID, ALIAS)
    assert r["trade_results"][0]["reason"] == "Missing contract multiplier"
    assert r["trade_results"][0]["broker_lifetime_pnl"] is None


def test_duplicate_one_trade_id_is_not_matched():
    st, detail = fixtures()
    detail["trades"].append({**detail["trades"][0]})
    r = attribute(detail, [st], ONE_TO_ID, ALIAS)
    assert all(t["broker_lifetime_pnl"] is None and "Duplicate" in t["reason"] for t in r["trade_results"])


def test_snapshot_bridge_does_not_pair_duplicate_ids(tmp_path):
    dup = ",2. ONE,181,A14 copy,Closed,SPX,5,0.1,100,2/9/2026 06:08:00,1/10/2026 05:49:00,1\n"
    a = write(tmp_path, "a.csv", SUMMARY.format(cap="2/9/2026 08:00:00", pnl="10", comms="1"))
    text = SUMMARY.format(cap="20/9/2026 08:00:00", pnl="41.56", comms="1")
    b = write(tmp_path, "b.csv", text.replace(",,Account,TradeId,Symbol", dup + ",,Account,TradeId,Symbol"))
    br = profile([a, b], {"ONE": "MGN"}, months=["2026-09"])["snapshot_bridge"][0]
    assert br["duplicate_trade_ids"] == ["181"] and br["common_model_pnl_change"] is None
    assert all(r["trade_id"] != "181" for r in br["ranked_changes"])
