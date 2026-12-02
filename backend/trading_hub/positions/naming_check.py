"""Naming check: does each open ONE trade follow the naming convention?  (A10)

# from: TWS Matcher naming_check.py (project-folder copy). Takes parsed legs
# instead of a file path, and maps ONE groups to account aliases (MGN/SMSF)
# directly, so no IBKR account ID is needed.

For each ONE combo (grouped by TradeId) it reports the current name, whether it
conforms, and a suggested skeleton built from the legs (STRATEGY left '?').

Uses ONE's ``expiry_listed`` on purpose: it is the real expiration (the
Friday), so is_third_friday() classifies monthlies correctly. IBKR's last-trade
Thursday would misfire.
"""

from __future__ import annotations

from collections import defaultdict

from . import naming


def report(legs: list[dict], one_aliases: dict | None = None) -> list[dict]:
    """``legs``: one_reader.read_summary_report output. ``one_aliases``: ONE group -> alias."""
    one_aliases = one_aliases or {}
    trades = defaultdict(list)
    for leg in legs:
        if leg["is_open"]:
            trades[(leg["account"], leg["trade_id"])].append(leg)

    out = []
    for (acct, tid), tlegs in sorted(trades.items()):
        name = next((x.get("trade_name") for x in tlegs if x.get("trade_name")),
                    None) or f"trade {tid}"
        code = one_aliases.get(acct, acct)
        norm = [{**x, "expiry": x.get("expiry_listed") or x.get("expiry")} for x in tlegs]
        try:
            skel, geom = naming.skeleton_from_legs(code, norm)
            suggested = skel.format()
        except Exception as exc:                       # never break the panel
            suggested, geom = f"(err: {exc})", ""
        try:
            warnings = naming.PositionName.parse(name).validate()
            conforms = not warnings
        except Exception:
            conforms, warnings = False, ["doesn't match template"]
        out.append({"account": code, "trade_id": tid, "current": name,
                    "conforms": conforms, "warnings": warnings,
                    "suggested": suggested, "geometry": geom})
    return out
