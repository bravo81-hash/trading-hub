"""G11 / G14: the PV scan from the command line (`python -m trading_hub scan`). Look-only, research and education.
Same flags as PV run_scan_cli.py, mapped onto the hub's Stocks service. Without the running hub there is no TWS
session, so `tws` mode is refused here (use the Stocks tab) and `auto` uses the free sources."""
from __future__ import annotations

import argparse
import json

from trading_hub import config

from . import service as SV


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m trading_hub scan", description=__doc__)
    ap.add_argument("mode", nargs="?", default="auto", choices=["auto", "tws", "free"])
    ap.add_argument("--lists", nargs="*", default=[], help="watchlist names")
    ap.add_argument("--no-defaults", action="store_true", help="skip the default list")
    ap.add_argument("--refresh-evidence", action="store_true", help="rebuild the evidence (event study + walk-forward)")
    ap.add_argument("--asof", default=None, help="replay as of this day's close (YYYY-MM-DD)")
    ap.add_argument("--no-journal", action="store_true", help="kept for PV compatibility: the hub's scan never journals")
    ap.add_argument("--no-r2000", action="store_true", help="leave out the liquid Russell 2000 slice")
    ap.add_argument("--options", action="store_true", help="also run the Options Structurer on the finalists")
    ap.add_argument("--ticker", nargs="*", default=[], help="Structurer: also check these tickers")
    ap.add_argument("--only-ticker", action="store_true", help="Structurer: these tickers only (scan just them)")
    ap.add_argument("--account", default="MGN", help="Structurer account alias (SMSF rules apply to SMSF)")
    ap.add_argument("--hide-held", action="store_true", help="Structurer: hide tickers already held")
    ap.add_argument("--show-grades", action="store_true", help="print each long's experimental grade too")
    ap.add_argument("--demo", action="store_true", help="synthetic data (demo mode, F12)")
    ap.add_argument("--json", action="store_true", help="print the full JSON summary")
    return ap


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    if a.mode == "tws":
        print("tws mode needs the running hub's TWS session: use the Stocks tab, or auto/free here.")
        return 2
    settings = config.load_settings()
    S = SV.settings_for(settings)
    pos = SV.held_positions(S, None)
    params = {"mode": "free" if a.mode == "auto" else a.mode, "lists": a.lists,
              "use_defaults": not (a.no_defaults or a.only_ticker), "pasted": " ".join(a.ticker) if a.only_ticker else "",
              "r2000": False if a.no_r2000 else bool((S.get("pv_universe") or {}).get("r2000_slice", True)),
              "asof": a.asof, "refresh_evidence": a.refresh_evidence, "demo": a.demo}
    b = SV.run_scan(S, pos, params)
    summ = SV.scan_summary(b, pos)
    if a.json:
        print(json.dumps(summ, indent=1, default=str))
    else:
        print(f"Scan {summ['at']} · last bar {summ['last_bar']} · source {summ['primary']} · {summ['n_tickers']} tickers in {summ['secs']}s")
        for r in summ["picks"]:
            g = f" · grade {r.get('grade')}" if a.show_grades and r.get("grade") is not None else ""
            print(f"  {r.get('ticker', ''):<6} {r.get('setup') or r.get('call') or ''}{g}")
    if a.options:
        out = SV.run_structurer(b, S, pos, {"account": a.account, "tickers": a.ticker, "allowed_states": [],
                                            "hide_held": a.hide_held, "demo": a.demo}, None, None)
        print(json.dumps(SV.structurer_view(out, S), indent=1, default=str))
    return 0
