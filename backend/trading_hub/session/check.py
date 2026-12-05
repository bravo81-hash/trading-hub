"""Session step 1 (Check): one go / no-go verdict for the last-hour window, built only from rules the hub already has.

Pure functions: `service.py` gathers the inputs from the other tabs' routes. Nothing here is a new trading rule:
- connection: the read-only TWS link and the data freshness registry;
- reconciliation: Positions (IBKR is the source of truth, ONE is checked against it);
- big-move signals: Market D2 (validated), the strong cluster's own banner says prefer a symmetrical fly;
- regime banner: Market D1 (heuristic, shown, never blocks);
- readiness size: Market D3 (VIX conditions, warnings, events), the size word as the readiness page has it;
- VIX/VIX3M and VIX9D/VIX: the Index board's backtest gates (index/board.py TS_MAX, FRONT_MAX);
- event risk: Desk heads-up D5 event score;
- limits: Risk & P&L -> Limits (stress, caps, A14 ids).
Missing data is a check that has not passed: it can only make the verdict stricter, never read as OK.
"""
from __future__ import annotations

OK, WARN, FAIL, MISSING = "ok", "warn", "fail", "missing"

# Readiness size words (market/vix_readiness.size_for) and what they let through
FULL = "Full size"
STAND_ASIDE = "Stand aside"


def _c(cid: str, label: str, state: str, value: str | None, sub: str | None = None, tag: str | None = None,
       blocks: bool = False, link: str | None = None, asof: str | None = None) -> dict:
    """`asof` says how old the reading is: 'live', 'N min ago' or 'close of <date>' (daily signals are meant to be)."""
    return {"id": cid, "label": label, "state": state, "value": value, "sub": sub, "tag": tag, "blocks": blocks, "link": link, "asof": asof}


def age(f: dict | None) -> str | None:
    """A freshness row as words: 'live' under 2 minutes, else 'N min ago', None when never fetched."""
    if not f or f.get("age_min") is None:
        return None
    m = f["age_min"]
    return "live" if m < 2 else f"{m:.0f} min ago" if m < 120 else f"{m / 60:.0f} h ago"


def close_of(d) -> str | None:
    return f"close of {str(d)[:10]}" if d else None


def connection(tws: dict | None, fresh: list[dict] | None, live: bool = True) -> dict:
    """In market hours a key source that is stale, failed or never fetched blocks entries: no trigger on old data.
    Outside market hours it only warns (planning)."""
    if not tws or not tws.get("connected"):
        why = (tws or {}).get("last_error") or "not connected"
        return _c("conn", "Connection & data", FAIL, "TWS not connected", why, blocks=True, link="system")
    by = {f.get("source"): f for f in fresh or []}
    bad = [by.get(k) or {"source": k, "label": k, "state": "missing"} for k in KEY_SOURCES]
    bad = [f for f in bad if f.get("state") in ("failed", "stale", "missing")]
    mode = "live" if tws.get("mode") == "live" else tws.get("mode") or "?"
    if bad:
        words = " · ".join(f"{f.get('label') or f['source']} {f['state']}" + (f" ({age(f)})" if age(f) else "") for f in bad)
        return _c("conn", "Connection & data", FAIL if live else WARN, f"{len(bad)} source(s) behind", words, blocks=live, link="system",
                  asof="now")
    oldest = max((by[k] for k in KEY_SOURCES if k in by), key=lambda f: f.get("age_min") or 0, default=None)
    return _c("conn", "Connection & data", OK, f"TWS {mode} · data fresh", "read-only, client " + str(tws.get("client_id", "?")),
              asof=f"oldest {age(oldest)}" if oldest else None)


# What a trigger is pulled on: IBKR positions, the option marks the plans and graphs use, and the SPX/RUT chain.
KEY_SOURCES = ("ibkr_positions", "risk_marks", "index_chain")


def recon(pos: dict | None) -> dict:
    r = ((pos or {}).get("result") or {}).get("recon") if pos else None
    asof = age(((pos or {}).get("freshness") or {}).get("ibkr_positions"))
    if not r:
        return _c("recon", "IBKR ↔ ONE", MISSING, None, "positions not checked yet", link="positions")
    drift = sum(1 for rows in (r.get("accounts") or {}).values() for f in rows if f.get("actionable") and not f.get("acknowledged"))
    ghost, unsettled = len(r.get("ghost_trades") or []), len(r.get("unsettled_trades") or [])
    sub = f"{ghost} ghost · {unsettled} unsettled"
    if drift or ghost:
        return _c("recon", "IBKR ↔ ONE", WARN, f"{drift + ghost} to check", sub + " · manage from IBKR's numbers", link="positions", asof=asof)
    return _c("recon", "IBKR ↔ ONE", OK, "Matched", sub, link="positions", asof=asof)


def big_move(reg: dict | None) -> dict:
    b = (reg or {}).get("big_move")
    if not b:
        return _c("big", "Big-move signals", MISSING, None, "no SPX/VIX history", tag="validated", link="market")
    n = b.get("n_on") or 0
    asof = close_of(b.get("as_of"))
    if b.get("strong_cluster"):
        return _c("big", "Big-move signals", FAIL, f"{n} on · big-move window",
                  "no short-dated BWB: the banner says prefer a symmetrical fly at 100/130 or 130/160 DTE",
                  tag="validated", blocks=False, link="market", asof=asof)
    if b.get("cluster"):
        return _c("big", "Big-move signals", WARN, f"{n} on · elevated", "volatility-cluster flag, not a direction", tag="validated", link="market", asof=asof)
    return _c("big", "Big-move signals", OK, f"{n} on", None, tag="validated", link="market", asof=asof)


def regime(reg: dict | None) -> dict:
    b = (reg or {}).get("banner")
    if not b:
        return _c("regime", "Regime", MISSING, None, "no ETF bars yet", tag="heuristic", link="market")
    tone = b.get("tone")
    return _c("regime", "Regime", WARN if tone == "red" else OK, b.get("label"), b.get("detail") or b.get("why"), tag="heuristic", link="market",
              asof="daily closes")


def readiness(rd: dict | None) -> dict:
    if not rd or rd.get("missing") or not rd.get("size"):
        return _c("size", "Readiness (size)", MISSING, None, (rd or {}).get("error") or "no VIX conditions", link="market")
    size = rd["size"]
    sub = rd.get("why")
    asof = close_of(rd.get("date"))
    if size == STAND_ASIDE:
        return _c("size", "Readiness (size)", FAIL, size, sub, tag="heuristic", blocks=True, link="market", asof=asof)
    if size.startswith("Unknown"):
        return _c("size", "Readiness (size)", MISSING, size, sub, tag="heuristic", link="market", asof=asof)
    return _c("size", "Readiness (size)", OK if size == FULL else WARN, size, sub, tag="heuristic", link="market", asof=asof)


def gate(cid: str, label: str, g: dict | None, who: str, blocks: bool = False) -> dict:
    """One of the Index board's backtest gates (VIX/VIX3M for every family, so it blocks entries; VIX9D/VIX for A14)."""
    if not g or g.get("ok") is None:
        return _c(cid, label, MISSING, None, (g or {}).get("rule") or "no history", tag="backtested", link="index")
    v = g.get("value")
    return _c(cid, label, OK if g["ok"] else FAIL, f"{v:.3f}" if isinstance(v, (int, float)) else None,
              f"{who}: {g.get('rule')}", tag="backtested", blocks=blocks and not g["ok"], link="index",
              asof="live (chain)" if "live with the chain" in str(g.get("rule")) else "last close")


def events(heads: dict | None, rd: dict | None) -> dict:
    s = (heads or {}).get("score")
    if not s:
        return _c("events", "Event risk", MISSING, None, "heads-up not read yet", link="desk/heads")
    level = s.get("level") or "unknown"
    why = s.get("why") or []
    ev = (rd or {}).get("events") or []
    sub = why[0] if why else None
    if ev:
        sub = "High-impact release within 3 days: " + ", ".join(sorted({e.get("title", "?") for e in ev})) + " (calendars step down)"
    asof = f"read {str(heads.get('ts'))[11:16]} ET" if heads.get("ts") else None
    if level == "unknown":
        return _c("events", "Event risk", MISSING, "Unknown", sub, link="desk/heads", asof=asof)
    return _c("events", "Event risk", {"green": OK, "amber": WARN, "red": WARN}.get(level, WARN), level.capitalize(), sub, link="desk/heads", asof=asof)


def limits(lim: dict | None, account: str) -> dict:
    accts = (lim or {}).get("accounts") or []
    if not lim or lim.get("status") != "ok" or not accts:
        return _c("limits", "Limits room", MISSING, None, (lim or {}).get("why") or "limits not checked yet", link="risk/limits")
    rows = accts if account == "All" else [a for a in accts if a.get("label") == account]
    if not rows:
        return _c("limits", "Limits room", MISSING, None, f"no limits row for {account}", link="risk/limits")
    over = [a for a in rows if a.get("over")]
    if over:
        a = over[0]
        return _c("limits", "Limits room", FAIL, f"{a.get('label')} over a limit", (a.get("alerts") or ["over"])[0], blocks=True, link="risk/limits")
    a = rows[0]
    st = a.get("stress") or {}
    a14 = a.get("a14") or {}
    if a14.get("worst_pct") is not None and a14.get("lim"):
        val, sub = f"{a14['worst_pct']:.0f}% of {a14['lim']:g}%", "A14 worst case vs cap"
    elif st.get("pct") is not None and st.get("limit"):
        val, sub = f"{st['pct']:.1f}% of {st['limit']:g}%", f"{st.get('move', '?')}% day vs stress limit"
    else:
        return _c("limits", "Limits room", MISSING, None, a.get("reason") or "no limit set", link="risk/limits")
    return _c("limits", "Limits room", OK, val, sub, link="risk/limits", asof=age(lim.get("freshness")))


def verdict(checks: list[dict], size: str | None, live: bool = True) -> dict:
    """GO (at the readiness size) unless a blocking check fails; a missing deciding check means no new entries until
    it is known. Managing open trades is always allowed. Outside market hours there is no GO: plan only."""
    by = {c["id"]: c for c in checks}
    blocking = [c for c in checks if c["state"] == FAIL and c["blocks"]]
    deciding_missing = [c for c in checks if c["state"] == MISSING and c["id"] in ("conn", "size", "limits", "big", "ivts")]
    warns = [c for c in checks if c["state"] in (WARN, FAIL) and not c["blocks"]]
    if blocking:
        return {"state": "no_entries", "tone": "r", "label": "Manage only · no new entries",
                "why": "; ".join(f"{c['label']}: {c['value']}" for c in blocking), "size": None}
    if deciding_missing:
        return {"state": "no_entries", "tone": "a", "label": "Manage only · data missing",
                "why": "Not known yet: " + ", ".join(c["label"] for c in deciding_missing) + ". Missing never counts as a pass.",
                "size": None}
    sz = size or by.get("size", {}).get("value")
    if not live:
        return {"state": "closed", "tone": "n", "label": "Market closed · plan only",
                "why": f"Prices are from the last session. On today's readings it would be GO at {(sz or 'unknown size').lower()}; check again in market hours.",
                "size": sz}
    tone = "g" if sz == FULL and not warns else "a"
    why = "Every deciding check passes." + (" Watch: " + "; ".join(f"{c['label']} {c['value']}" for c in warns) if warns else "")
    return {"state": "go", "tone": tone, "label": f"GO · {(sz or 'size unknown').lower()}", "why": why, "size": sz}
