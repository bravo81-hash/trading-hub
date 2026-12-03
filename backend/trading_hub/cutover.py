"""X: the cutover check. Run on the laptop while the old apps and the hub both run: each run compares the hub with
TWS Matcher (the app Positions and Risk were ported from) and appends one line to data/cutover.jsonl.
The old apps are switched off only after a full week of runs with nothing that differs (Bhavik, 2 Dec).

Compared, per account alias:
- Positions: every reconciliation line (IBKR vs ONE) by position label: same status, same IBKR and ONE quantities.
- Risk: Greeks per underlying (delta $, gamma $, theta, vega): within 2% or $5, since the two read TWS seconds apart.
  Missing on one side and present on the other is a difference; missing on both is reported, not passed.
Reads only: GETs to both apps. Account IDs are turned into aliases before anything is written.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime

from trading_hub import config
from trading_hub.core import clock

GREEKS = ("delta_dollars", "gamma_dollars", "theta", "vega")
REL, ABS = 0.02, 5.0


def _alias_of(settings: dict) -> Callable[[str], str]:
    by_id = {str(v): k for k, v in (settings.get("accounts") or {}).items() if v and str(v) != "U0000000"}
    return lambda a: by_id.get(str(a), "other")


def recon_lines(recon: dict | None, alias) -> dict:
    """{(alias, label): (status, ibkr_qty, one_qty)} from a reconciliation result (hub or TM: same shape)."""
    out = {}
    for acct, finds in ((recon or {}).get("accounts") or {}).items():
        for f in finds:
            out[(alias(acct), f.get("label"))] = (f.get("status"), f.get("ibkr_qty"), f.get("one_qty"))
    return out


def compare_positions(hub: dict | None, tm: dict | None, alias_hub, alias_tm) -> dict:
    if not hub or not tm:
        return {"ok": None, "why": "hub reconciliation missing" if not hub else "TWS Matcher reconciliation missing"}
    a, b = recon_lines(hub, alias_hub), recon_lines(tm, alias_tm)
    diffs = [{"account": k[0], "label": k[1], "hub": a.get(k), "tm": b.get(k)} for k in sorted(set(a) | set(b), key=str)
             if a.get(k) != b.get(k)]
    return {"ok": not diffs, "lines": len(set(a) | set(b)), "diffs": diffs}


def _close(x, y) -> bool:
    return abs(x - y) <= max(ABS, REL * max(abs(x), abs(y)))


def compare_risk(hub_per: dict | None, tm_per: dict | None, alias_tm) -> dict:
    """hub_per: hub risk per_account {alias: view}; tm_per: TM metrics per_account {account id: view}."""
    if not hub_per or not tm_per:
        return {"ok": None, "why": "hub risk missing" if not hub_per else "TWS Matcher risk missing"}
    tm = {alias_tm(k): v for k, v in tm_per.items()}
    diffs, both_missing, n = [], [], 0
    for acct in sorted(set(hub_per) | set(tm)):
        rows_h = {r.get("underlying"): r for r in (hub_per.get(acct) or {}).get("by_ticker") or []}
        rows_t = {r.get("underlying"): r for r in (tm.get(acct) or {}).get("by_ticker") or []}
        for und in sorted(set(rows_h) | set(rows_t), key=str):
            for g in GREEKS:
                n += 1
                x, y = (rows_h.get(und) or {}).get(g), (rows_t.get(und) or {}).get(g)
                if x is None and y is None:
                    both_missing.append(f"{acct} {und} {g}")
                elif x is None or y is None or not _close(float(x), float(y)):
                    diffs.append({"account": acct, "underlying": und, "greek": g, "hub": x, "tm": y})
    return {"ok": not diffs, "values": n, "diffs": diffs, "missing_both": both_missing}


def run(settings: dict, get: Callable[[str], dict | None], now: datetime | None = None) -> dict:
    """One comparison. `get(url)` returns parsed JSON or None (unreachable)."""
    c = settings.get("cutover") or {}
    hub_url = c.get("hub_url") or f"http://127.0.0.1:{(settings.get('app') or {}).get('port', 8800)}"
    tm_url = c.get("tm_url") or "http://127.0.0.1:8787"
    alias = _alias_of(settings)
    hub_pos, hub_risk = get(f"{hub_url}/api/positions"), get(f"{hub_url}/api/risk")
    tm_state, tm_risk = get(f"{tm_url}/api/state"), get(f"{tm_url}/api/risk")
    hub_recon = ((hub_pos or {}).get("result") or {}).get("recon")
    # the hub's reconciliation is keyed by alias already (positions.service); TM's by account ID
    pos = compare_positions(hub_recon, tm_state if (tm_state or {}).get("accounts") else None, lambda a: a, alias)
    risk = compare_risk(((hub_risk or {}).get("result") or {}).get("per_account"),
                        ((tm_risk or {}).get("metrics") or {}).get("per_account"), alias)
    now = now or datetime.now(UTC)
    rec = {"at": now.isoformat(timespec="seconds"), "session": clock.session_phase(now),
           "date": clock.now_et(now).date().isoformat(), "positions": pos, "risk": risk,
           "ok": pos["ok"] is True and risk["ok"] is True}
    return rec


def http_get(url: str) -> dict | None:
    import requests
    try:
        r = requests.get(url, timeout=20)
        return r.json() if r.ok else None
    except (requests.RequestException, ValueError):
        return None


def log(rec: dict) -> None:
    p = config.root() / "data" / "cutover.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, default=str) + "\n")


def summary(days_needed: int = 5) -> dict:
    """Per ET trading day: runs, runs that matched, runs not compared. Ready when the last `days_needed` trading
    days with runs all matched on every run."""
    p = config.root() / "data" / "cutover.jsonl"
    days: dict[str, dict] = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            d = days.setdefault(r["date"], {"runs": 0, "matched": 0, "not_compared": 0})
            d["runs"] += 1
            if r["ok"]:
                d["matched"] += 1
            elif r["positions"]["ok"] is None or r["risk"]["ok"] is None:
                d["not_compared"] += 1
    last = sorted(days)[-days_needed:]
    ready = len(last) == days_needed and all(days[d]["matched"] == days[d]["runs"] for d in last)
    return {"days": days, "ready": ready, "needed": days_needed,
            "why": "every run matched on the last {} trading days".format(days_needed) if ready
            else f"need {days_needed} trading days in a row where every run matched"}
