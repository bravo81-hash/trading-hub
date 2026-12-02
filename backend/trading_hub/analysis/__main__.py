"""Command line for the offline diagnostics (B7, B8). Prints JSON; --out writes it to a file."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from trading_hub.config import load_settings
from trading_hub.positions.service import Aliases

from . import attribution, broker_statement, one_performance


def _maps(settings: dict) -> tuple[dict, dict, Aliases, str]:
    pos = settings.get("positions") or {}
    accounts = {k: str(v) for k, v in (settings.get("accounts") or {}).items() if v and str(v) != "U0000000"}
    one_alias = {k: v for k, v in (pos.get("one_accounts") or {}).items()
                 if k not in (pos.get("ignore_one_accounts") or [])}
    one_to_id = {k: accounts[a] for k, a in one_alias.items() if a in accounts}
    return one_alias, one_to_id, Aliases(accounts), pos.get("flex_timezone") or one_performance.ONE_TZ


def main(argv: list[str] | None = None, settings: dict | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m trading_hub.analysis", description=__doc__)
    ap.add_argument("--out", help="write the full JSON here instead of printing it")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("perf", help="B7: ONE trade diagnostics (oldest export first; the last is the current view)")
    p.add_argument("exports", nargs="+")
    p.add_argument("--month", action="append", default=[], help="US close month YYYY-MM (repeatable)")
    s = sub.add_parser("statement", help="B8: IBKR Activity Statement summary and NAV-bridge check")
    s.add_argument("statements", nargs="+")
    s.add_argument("--since", default="", help="first month YYYY-MM in the monthly table")
    a = sub.add_parser("attribute", help="B8: allocate ONE transactions to statement fills")
    a.add_argument("--detail", required=True, help="ONE Detail report CSV")
    a.add_argument("statements", nargs="+")
    a.add_argument("--window", type=int, default=120, help="seconds either side of a ONE transaction")
    args = ap.parse_args(argv)

    one_alias, one_to_id, alias, tz = _maps(settings if settings is not None else load_settings())
    try:
        if args.cmd == "perf":
            result = one_performance.profile(args.exports, one_alias, args.month, tz)
        elif args.cmd == "statement":
            result = [broker_statement.summary(broker_statement.read_statement(x), alias, args.since)
                      for x in args.statements]
        else:
            detail = one_performance.read_report(args.detail, tz)
            sts = [broker_statement.read_statement(x) for x in args.statements]
            result = attribution.attribute(detail, sts, one_to_id, alias, args.window, tz)
            result["summary"] = {
                "trade_status": dict(Counter(r["allocation_status"] for r in result["trade_results"])),
                "unmatched_reasons": dict(Counter(r["reason"] for r in result["unmatched"])),
                "largest_model_differences": sorted(
                    [r for r in result["trade_results"] if r["model_difference"] is not None],
                    key=lambda r: -abs(r["model_difference"]))[:8]}
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    text = json.dumps(result, indent=2, default=str)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
