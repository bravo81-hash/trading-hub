"""Strategy map, stocks side (6 Dec 2026, Bhavik picked the mock): chart state x IV regime, filled from the structurer's own
router (options_structures.plan), so the map can never disagree with the cards. The selected ticker is placed at its chart
state and IV percentile today, with a trail of the four sessions before (causal: each day's state uses bars up to that day,
its IV is that day's saved Yahoo sweep value ranked against the days before it). A day with no saved IV is shown as missing,
never guessed. Read-only.
"""
from __future__ import annotations

from trading_hub.core import smsf

from . import options_data as OD
from . import options_screen as OS
from . import options_structures as OB

ROWS = [("Fresh Breakout", "Breakout"), ("Jumped / Extended Today", "Extended"), ("Pullback to Support", "Pullback"),
        ("Range / Chop", "Range"), ("Downtrend / Avoid", "Down")]
COLS = ["Cheap", "Normal", "Rich"]
ROW_OF = {s: i for i, (s, _) in enumerate(ROWS)}
ROW_OF["No clear setup"] = ROW_OF["Downtrend / Avoid"]
ROW_OF[OS.HEDGE] = ROW_OF["Downtrend / Avoid"]
SHORT = {"bull_call": "Bull call", "diagonal": "Call diagonal", "zebra": "ZEBRA", "bull_put": "Bull put",
         "asym_ir": "Asym iron rev.", "jade": "Jade lizard", "bear_ir": "Bear iron rev.", "iron_condor": "Iron condor",
         "itm_diag": "ITM PMCC", "big_lizard": "Big lizard"}
TAGS = {"jade": "0 up risk", "itm_diag": "income", "zebra": "stock sub", "big_lizard": "caution", "bull_put": "credit",
        "bull_call": "debit", "diagonal": "PMCC"}
TRAIL = 4
# colour family on the map (7 Dec 2026, Grok polish): what the trade is, at a glance
FAMILY = {"bull_call": "debit", "diagonal": "debit", "zebra": "debit", "itm_diag": "debit", "bull_put": "credit",
          "iron_condor": "credit", "asym_ir": "combo", "jade": "combo", "bear_ir": "combo", "big_lizard": "combo"}


def _gate_cell(k: str, gate: dict | None) -> dict:
    """13 Dec (sync audit #5): a gated structure (jade) carries the snapshot's regime-gate verdict, as _gated() does
    for the structurer, Ideas and Quick check. block -> blocked; missing is tagged, never a pass."""
    from trading_hub.stocks import regime_gate
    if k not in regime_gate.GATED or gate is None:
        return {}
    return {"regime_gate": {"status": gate["status"], "text": gate["text"], "basis": regime_gate.BASIS},
            "blocked": gate["status"] == "block"}


def grid(tier: str = "Mega-Cap Liquid", gate: dict | None = None) -> list[list[list[dict]]]:
    """rows x cols of the structures plan() offers there, best first. The down row offers no long structure (a hedge-window
    ETF gets the bearish iron reversal from the Hedge panel instead)."""
    out = []
    for state, _ in ROWS:
        row = []
        for reg in COLS:
            keys = OB.plan(state, reg, tier)
            if state == "Downtrend / Avoid":
                keys = OB.plan(OS.HEDGE, reg, tier)
            row.append([{"key": k, "name": SHORT.get(k, OB.NAMES.get(k, k)), "full": OB.NAMES.get(k, k), "tag": TAGS.get(k),
                         "caution": k == "big_lizard", "hedge_only": state == "Downtrend / Avoid",
                         "family": FAMILY.get(k, "debit"), "smsf": smsf.CHECK if k in smsf.CHECK_KINDS else smsf.ALLOWED,
                         **_gate_cell(k, gate)} for k in keys])
        out.append(row)
    return out


def _point(state: str | None, iv: dict, day: str | None, source: str) -> dict:
    reg = iv.get("regime")
    return {"date": day, "state": state, "row": ROW_OF.get(state or ""), "regime": reg,
            "col": COLS.index(reg) if reg in COLS else None, "pctile": iv.get("pctile"), "rank": iv.get("rank"),
            "ratio": iv.get("ratio"), "basis": iv.get("basis"), "source": source}


def _iv_for(S: dict, ticker: str, day: str, cs) -> dict:
    v = OD.iv_on(S, day, ticker, "Yahoo")
    if v is None:
        return {"regime": None, "basis": f"no saved IV for {day} (the IV sweep saves one value a day)"}
    return OD.iv_regime(v, cs.hv20, OD.iv_series(S, ticker, "Yahoo", before=day), S, hv60=cs.hv60)


# 8 Dec: index symbols belong on the Index map (VIX gates, FLY rules), not on the stock chart x IV grid.
INDEXES = {"SPX", "RUT", "NDX", "XSP", "VIX", "DJX", "OEX", "^SPX", "^RUT", "^NDX", "^GSPC", "^VIX"}


def is_index(t: str | None) -> bool:
    return bool(t) and str(t).upper() in INDEXES


def build(scan: dict | None, struct_out: dict | None, S: dict, ticker: str | None = None, gates: dict | None = None) -> dict:
    from trading_hub.stocks import regime_gate
    gate = regime_gate.verdict(gates)   # 13 Dec (sync audit #5): the decision snapshot's gates (None -> missing)
    rows = (struct_out or {}).get("rows") or []
    every = [r["cs"]["ticker"] for r in rows if r.get("cs")]
    tickers = [x for x in every if not is_index(x)]
    indexes = [x for x in every if is_index(x)]
    analysed = (scan or {}).get("analysed") or {}
    if is_index(ticker):
        return {"status": "index", "why": f"{ticker.upper()} is an index: its structures are on the Index map.",
                "rows": [label for _, label in ROWS], "cols": COLS, "tickers": tickers, "indexes": indexes,
                "ticker": ticker.upper(), "grid": grid(gate=gate), "regime_gate": gate}
    t = (ticker or (tickers[0] if tickers else "")).upper()
    base = {"rows": [label for _, label in ROWS], "cols": COLS, "tickers": tickers, "indexes": indexes, "ticker": t or None,
            "regime_gate": gate,
            "basis": "Cells = the structurer's own order of preference (plan()); heuristic, except where a card says validated."}
    if not t:
        return {"status": "missing", "why": "No structurer run yet: press Find ideas on Ideas, then come back.",
                "grid": grid(gate=gate), **base}
    row = next((r for r in rows if r["cs"]["ticker"] == t), None)
    tier = (row or {}).get("cs", {}).get("tier") or "Mega-Cap Liquid"
    now = None
    if row:
        cs = row["cs"]
        state = cs.get("chart_state") or cs.get("state")
        now = _point(state, row.get("iv") or {}, cs.get("date"), "structurer")
    trail, missing = [], []
    if t in analysed:
        f, _p = analysed[t]
        vix = (((scan or {}).get("regime") or {}).get("vix") or {}).get("level")
        size = ((scan or {}).get("sizes") or {}).get(t)
        for back in range(0 if now is None else 1, TRAIL + 1):
            sub = f.iloc[:len(f) - back] if back else f
            cs = OS.classify(t, sub, S, size, vix)
            if cs is None:
                continue
            p = _point(cs.state, _iv_for(S, t, cs.date, cs), cs.date, "bars + saved IV")
            if back == 0:
                now, tier = p, cs.tier
            elif p["col"] is None:
                missing.append(f"{cs.date}: {p['basis']}")
            else:
                trail.append(p)
    elif now is None:
        return {"status": "missing", "why": f"{t} is not in the last scan or structurer run.", "grid": grid(gate=gate), **base}
    trail.reverse()       # oldest first
    return {"status": "ok", "grid": grid(tier, gate), "tier": tier, "now": now, "trail": trail, "trail_missing": missing, **base}
