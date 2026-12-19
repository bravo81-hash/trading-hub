"""Capital efficiency of closed trades (research only, not imported by the hub).

Usage: python research/capital_eff/journal_stats.py <journal.json>
where journal.json is the hub's GET /api/review/journal saved to a file.

Return on capital = P&L / sum(margin x days held) x 365, i.e. annualised return on the
capital each trade tied up while it was open. "margin" is ONE's Margin / MaxAbsRisk column
(for defined-risk trades = max loss; for cash-secured puts = cash held).
"""
import json
import re
import statistics as S
import sys

FAMILIES = [("CSP", "CSP"), (".CC", "CC"), (" CC", "CC"), ("ZEBRA", "ZEBRA"), (".IC.", "Iron condor"),
            ("PCS", "Credit spread"), ("CDS", "Debit spread"), ("DCS", "Debit spread"), ("PDS", "Debit spread"),
            (".LC.", "Long call"), (".PD.", "Debit spread")]


def family(t):
    if t["strategy"] != "Other":
        return t["strategy"]
    name = t["name"].upper()
    return next((v for k, v in FAMILIES if k in name), "Other")


def lots(name):
    m = re.search(r"(\d+)\s*LOT", name.upper())
    return int(m.group(1)) if m else None


def cap_days(g):
    return sum(t["margin"] * max(t["dit"] or 1, 1) for t in g)


def row(label, g):
    if not g:
        return
    pnl = sum(t["pnl"] for t in g)
    rets = [t["pnl"] / t["margin"] * 100 for t in g]
    print(f"{label:34} n {len(g):3}  win {100 * sum(r > 0 for r in rets) / len(g):3.0f}%  P&L {pnl:9,.0f}  "
          f"capital-years ${cap_days(g) / 365:8,.0f}  ann. return {pnl / cap_days(g) * 36500:7.1f}%  "
          f"avg/trade {S.mean(rets):6.2f}%  worst {min(rets):6.1f}%")


def main(path):
    trades = [t for t in json.load(open(path))["journal"]["trades"] if t["pnl"] is not None and t["margin"]]
    print(f"{len(trades)} closed trades, entries {min(t['entry_us'] for t in trades)} .. "
          f"{max(t['entry_us'] for t in trades)}\n")
    fams = {}
    for t in trades:
        fams.setdefault(family(t), []).append(t)
    row("ALL", trades)
    for k, g in sorted(fams.items(), key=lambda kv: -cap_days(kv[1])):
        row(k, g)

    a14 = fams.get("A14", [])
    print("\nA14 splits")
    for tk in ("SPX", "RUT"):
        row(f"A14 {tk}", [t for t in a14 if t["ticker"] == tk])
    for a, b, lbl in (("2026-03", "2026-07", "Jun"), ("2026-07", "2026-10", "Jul-Sep"), ("2026-10", "2027", "Oct-Nov")):
        for lo, hi in ((0, 50), (51, 999)):
            row(f"A14 entered {lbl}, DTE {lo}-{hi}",
                [t for t in a14 if a <= t["entry_us"][:7] < b and lo <= (t["dte"] or 0) <= hi])
    print("\nA14 by number of adjustments (margin per lot = capital tied up at close)")
    for tk in ("SPX", "RUT"):
        for lo, hi in ((0, 3), (4, 10), (11, 99)):
            g = [t for t in a14 if t["ticker"] == tk and lo <= t["adjustments"] <= hi and lots(t["name"])]
            if g:
                mpl = S.median(t["margin"] / lots(t["name"]) for t in g)
                row(f"A14 {tk} adj {lo}-{hi} (${mpl:,.0f}/lot)", g)


if __name__ == "__main__":
    main(sys.argv[1])
