"""Check a plan copied from the Options Live Trading Desk page against the hub (13 Dec 2026).

The desk page is a study page: its data, gates and picks are stand-ins. Its "Copy for hub" button copies one plan as
JSON (format below). Pasting it here runs the hub's own checks on it, so a page idea is only traded when the hub agrees:

1. format     - the plan parses: symbol, strategy key, legs with right / strike / expiry.
2. hub rule   - is this strategy a hub-REJECTED one (docs/research), close to a stock structure the hub ranks, or not in
                the hub at all (study only)?
3. gates      - today's decision-snapshot VIX gates (VIX/VIX3M < 0.90, VIX9D/VIX < 0.96), next to the values the page had
                typed, for context: no desk-page strategy is gated since the jade lizard was removed (22 Dec 2026). A
                missing gate is missing, never a pass.
4. day        - the day's one verdict for the account (the same one Session and Index show).
5. smsf       - core/smsf.py on the plan's legs when the plan is for the SMSF.
6. earnings   - earnings on or before the short legs' expiry, from the last structurer run (missing when unknown).
7. spot       - warns when the page's strikes sit on an old daily bar (the hub counts the NYSE sessions itself).

Read-only: nothing is stored, staged or fetched. The hub stays the single source of truth.

Plan format (v1), all keys optional except sym, strat and legs:
  {"kind": "desk-plan", "v": 1, "sym": "AAPL", "strat": "wheel", "name": "The Wheel", "acct": "MGN" | "SMSF",
   "made": "2026-12-13T15:10", "spot": 345.87, "spot_bar": "2026-12-11", "stale_sessions": 0, "iv": 22.0, "ivr": 41 | null,
   "gates": {"vix": 15.2, "vix3m": 17.9, "vix9d": 14.1},
   "legs": [{"qty": -1, "right": "P", "strike": 332.5, "expiry": "2027-01-29"}, ...],
   "est": {"net": 6.08, "max_risk": 392, "lots": 1}}
"""
from __future__ import annotations

import json
from datetime import date, datetime

from trading_hub.core import clock, smsf
from trading_hub.stocks import held_checks

# Hub status of each desk-page strategy key. Sources: docs/research/new-strategies.md (Step 1, 12 Dec 2026),
# docs/research index backtests, docs/research/STOCK_STRUCTURES.md (22 Dec 2026), stocks/options_structures.py NAMES.
REJECTED = {
    "jade": "Jade Lizard: removed on 22 Dec 2026. It lost after costs on 78 stocks (docs/research/STOCK_STRUCTURES.md).",
    "big": "Big Lizard: rejected in the hub's Step 1 backtest, and it lost after costs on 78 stocks.",
    "dpmcc": "Tom King weekly 8/21 EMA PMCC: rejected in the hub's Step 1 backtest.",
    "bwb": "Carl Allen 21 DTE SPX put BWB: rejected in the hub's Step 1 backtest.",
    "trap111": "111 / 112: rejected (SPX 111 checked against 41 recorded days: no edge after real quotes; SMSF 111 edge 0).",
}
SIMILAR = {   # desk key -> hub stock structure with a similar shape (the hub ranks it; the desk version is not tested)
    "bull_zebra": "zebra", "lazy": "itm_diag", "post_earn_pcs": "bull_put", "wheel": "csp", "schultz_put": "csp",
}
OK, FAIL, WARN, MISSING, INFO = "pass", "fail", "warn", "missing", "info"


def _row(check: str, status: str, text: str, tag: str | None = None) -> dict:
    return {"check": check, "status": status, "text": text, **({"tag": tag} if tag else {})}


def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _iso(x) -> str | None:
    s = str(x or "").strip().replace("/", "-")
    if len(s) == 8 and s.isdigit():
        s = f"{s[:4]}-{s[4:6]}-{s[6:]}"
    try:
        return date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        return None


def parse(text_or_obj) -> tuple[dict | None, str | None]:
    """(plan, None) or (None, why). Accepts the JSON object, or pasted text with the JSON somewhere in it."""
    obj = text_or_obj
    if isinstance(obj, str):
        s = obj.strip()
        a, b = s.find("{"), s.rfind("}")
        if a < 0 or b <= a:
            return None, "No plan found: paste the text from the desk page's 'Copy for hub' button."
        try:
            obj = json.loads(s[a:b + 1])
        except json.JSONDecodeError as e:
            return None, f"The plan isn't valid JSON ({e.msg}). Copy it again from the desk page."
    if not isinstance(obj, dict) or obj.get("kind") != "desk-plan":
        return None, "Not a desk-page plan (kind must be 'desk-plan')."
    sym = str(obj.get("sym") or "").strip().upper()
    strat = str(obj.get("strat") or "").strip()
    if not sym or not strat:
        return None, "The plan has no symbol or strategy."
    legs = []
    for lg in obj.get("legs") or []:
        if not isinstance(lg, dict):
            continue
        right = str(lg.get("right") or "").upper()[:1]
        if right == "S":      # stock leg
            legs.append({"qty": _f(lg.get("qty")) or 0, "right": "S", "strike": None, "expiry": None})
            continue
        qty, k, exp = _f(lg.get("qty")), _f(lg.get("strike")), _iso(lg.get("expiry"))
        if right not in ("P", "C") or not qty or k is None or exp is None:
            return None, f"A leg can't be read: {lg}"
        legs.append({"qty": qty, "right": right, "strike": k, "expiry": exp})
    plan = {**obj, "sym": sym, "strat": strat, "acct": str(obj.get("acct") or "MGN").upper(), "legs": legs}
    return plan, None


def hub_rule(strat: str) -> dict:
    if strat in REJECTED:
        return _row("hub rule", FAIL, f"REJECTED by the hub. {REJECTED[strat]} Study only: don't trade it.")
    if strat in ("standdown", "toolarge", "nodata"):
        return _row("hub rule", INFO, "The page suggests no trade.")
    sim = SIMILAR.get(strat)
    if sim:
        from trading_hub.stocks.options_structures import NAMES
        return _row("hub rule", WARN, f"Not a hub rule. The nearest hub structure is '{NAMES.get(sim, sim)}' on Stocks > "
                    "Structurer: only take it if the hub ranks it for this ticker.")
    return _row("hub rule", WARN, "Not a hub rule (no hub backtest): study only. Only trade it if a hub Rule card passes the same idea.")


def gate_verdict(gates: dict | None) -> dict:
    """{status: pass | block | missing, text} from the snapshot's gates (its `ts` and `front` entries)."""
    g = gates or {}
    rows = [x for x in (g.get("ts"), g.get("front")) if isinstance(x, dict)]
    if len(rows) < 2:
        return {"status": "missing", "text": "Regime gates not available (no decision snapshot)."}
    bad = [x for x in rows if x.get("ok") is False]
    miss = [x for x in rows if x.get("ok") is None]

    def one(x):
        v = x.get("value")
        return f"{x.get('name')} {'n/a' if v is None else f'{v:.3f}'} ({x.get('rule')})"
    if bad:
        return {"status": "block", "text": "Regime gate fails: " + "; ".join(one(x) for x in bad)
                + (f". Clears at {bad[0]['flips']}" if bad[0].get("flips") else "") + "."}
    if miss:
        return {"status": "missing", "text": "Regime gate missing: " + "; ".join(one(x) for x in miss) + "."}
    return {"status": "pass", "text": "Regime gates pass: " + "; ".join(one(x) for x in rows) + "."}


def gates_row(gates: dict | None, page: dict | None) -> dict:
    v = gate_verdict(gates)
    p = page or {}
    vix, v3, v9 = _f(p.get("vix")), _f(p.get("vix3m")), _f(p.get("vix9d"))
    typed = []
    if vix and v3:
        typed.append(f"VIX/VIX3M {vix / v3:.3f}")
    if vix and v9:
        typed.append(f"VIX9D/VIX {v9 / vix:.3f}")
    page_txt = f" The page had typed {', '.join(typed)}." if typed else " The page had no VIX values typed."
    if v["status"] == "block":
        return _row("gates", WARN, v["text"] + page_txt + " (No desk strategy is gated in the hub; shown for context.)")
    if v["status"] == "missing":
        return _row("gates", MISSING, v["text"] + page_txt)
    return _row("gates", OK, v["text"] + page_txt)


def day_row(verdict: dict | None) -> dict:
    if not isinstance(verdict, dict) or not verdict.get("label"):
        return _row("day", MISSING, "Today's hub verdict isn't available (no decision snapshot yet).")
    # The day's verdict is about the index structures; a data / connection / limits stop matters to every plan.
    st = INFO if verdict.get("state") in ("go", "no_entries", "closed") else WARN
    why = verdict.get("why") or ""
    return _row("day", st, f"Hub verdict today (index structures): {verdict['label']}." + (f" {why}" if why else ""))


def smsf_row(plan: dict, settings: dict | None, today: date) -> dict | None:
    if plan["acct"] != "SMSF":
        return None
    opts = [lg for lg in plan["legs"] if lg["right"] in ("P", "C")]
    legs = [{"qty": lg["qty"], "right": lg["right"], "expiry": lg["expiry"]} for lg in opts]
    res = smsf.check(plan["sym"], legs, settings, today=today)
    status = {smsf.ALLOWED: OK, smsf.BLOCKED: FAIL, smsf.CHECK: WARN}[res["status"]]
    return _row("smsf", status, f"{res['status']}: {res['note']}")


def earnings_row(plan: dict, events: dict | None, today: date) -> dict | None:
    shorts = [lg for lg in plan["legs"] if lg["right"] in ("P", "C") and lg["qty"] < 0]
    if not shorts:
        return None
    if smsf.is_cash_index(plan["sym"]):
        return None
    ev = (events or {}).get(plan["sym"])
    if not ev or (ev.get("earnings") is None and ev.get("earnings_unknown") is not False):
        return _row("earnings", MISSING, f"The hub has no earnings date for {plan['sym']} (it isn't in the last Stocks "
                    "structurer run). Check the date before entering.")
    if ev.get("earnings") is None:
        return _row("earnings", OK, f"No earnings date known before the short legs expire ({plan['sym']}).")
    last = max(lg["expiry"] for lg in shorts)
    flag = held_checks.earnings_flag(ev.get("earnings"), last, today, "leg")
    if flag:
        return _row("earnings", WARN, flag["text"])
    return _row("earnings", OK, f"Earnings {ev.get('earnings')} are after the short legs expire ({last}).")


def spot_row(plan: dict, now: datetime | None) -> dict | None:
    """14 Dec (Gemini/Grok): warn when the page anchored its strikes on an old daily bar. The hub counts the sessions
    itself from the bar date (NYSE calendar, ET); the page's own count is used only when it sent no bar date."""
    bar = _iso(plan.get("spot_bar"))
    behind = clock.sessions_behind(bar, now) if bar else None
    if behind is None:
        page_n = _f(plan.get("stale_sessions"))
        behind = int(page_n) if page_n is not None and page_n > 0 else None
    if not behind:
        return None
    return _row("spot", WARN, f"The page anchored its strikes on the {bar or 'unknown-date'} close, {behind} session(s) behind the "
                "last completed session. Re-check the live price and strikes in the hub.")


def check(plan_in, *, gates: dict | None, verdict: dict | None, settings: dict | None, events: dict | None,
          today: date, now: datetime | None = None) -> dict:
    """{status: pass | fail | warn | missing | info | error, summary, rows: [...], plan: {...}}."""
    plan, why = parse(plan_in)
    if plan is None:
        return {"status": "error", "summary": why, "rows": [_row("format", FAIL, why)]}
    rows = [_row("format", OK, f"{plan['sym']} · {plan.get('name') or plan['strat']} · {plan['acct']} · {len(plan['legs'])} leg(s)"
                 + (f" · made {plan['made']} on the page" if plan.get("made") else ""))]
    rows.append(hub_rule(plan["strat"]))
    rows.append(gates_row(gates, plan.get("gates")))
    rows.append(day_row(verdict))
    for extra in (smsf_row(plan, settings, today), earnings_row(plan, events, today)):
        if extra:
            rows.append(extra)
    for lg in plan["legs"]:
        if lg["expiry"] and lg["expiry"] < today.isoformat():
            rows.append(_row("legs", FAIL, f"A leg expires {lg['expiry']}, which is already past."))
            break
    spot = spot_row(plan, now)
    if spot:
        rows.append(spot)
    if (plan.get("est") or {}).get("zero_lots"):
        rows.append(_row("size", WARN, "The page sized this at 0 lots (1 lot breaks its 2% cap, or no model credit). Size it in the hub."))
    if plan["strat"] in ("standdown", "toolarge", "nodata") or not plan["legs"]:
        return {"status": INFO, "summary": "The page suggests no trade: nothing to check.", "rows": rows,
                "plan": {k: plan.get(k) for k in ("sym", "strat", "name", "acct", "made", "legs", "est")}}
    sts = [r["status"] for r in rows]   # info rows never change the result
    status = FAIL if FAIL in sts else WARN if WARN in sts else MISSING if MISSING in sts else OK
    summary = {FAIL: "Don't trade this plan: the hub fails it.",
               WARN: "Not cleared: read the warnings; only trade it if a hub Rule card passes the same idea.",
               MISSING: "Not cleared: some hub data is missing (missing is never a pass).",
               OK: "The hub's checks pass. Size and price it in the hub (Stage / TWS), not from the page."}[status]
    return {"status": status, "summary": summary, "rows": rows,
            "plan": {k: plan.get(k) for k in ("sym", "strat", "name", "acct", "made", "legs", "est")}}
