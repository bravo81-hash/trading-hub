"""Session step 1 (Check): one go / no-go verdict for the last-hour window, built only from rules the hub already has.

Pure functions: `service.py` gathers the inputs from the other tabs' routes. Nothing here is a new trading rule:
- connection: the read-only TWS link and the data freshness registry;
- reconciliation: Positions (IBKR is the source of truth, ONE is checked against it);
- big-move signals: Market D2 (validated), the strong cluster's own banner says prefer a symmetrical fly;
- regime banner: Market D1 (heuristic, shown, never blocks);
- readiness size: Market D3 (VIX conditions, warnings, events), the size word as the readiness page has it;
- VIX/VIX3M and VIX9D/VIX: the Index board's backtest gates per family (index/board.py ts_gate_for, FRONT_MAX): A14 and
  calendars stop at 0.90, F49 / put BWB / fly one size down to 1.00 and stop there; families() gives each one its size;
- event risk: Desk heads-up D5 event score;
- limits: Book → Limits (stress, caps, A14 ids).
Missing data is a check that has not passed: it can only make the verdict stricter, never read as OK.
"""
from __future__ import annotations

from datetime import datetime

from trading_hub.core import clock
from trading_hub.risk.live_book import words

OK, WARN, FAIL, MISSING = "ok", "warn", "fail", "missing"

# Readiness size words (market/vix_readiness.size_for) and what they let through
FULL = "Full size"
QUARTER = "Quarter size"
STAND_ASIDE = "Stand aside"
STEPS = ["Stand aside", "Quarter size", "Half size", "Three-quarter size", "Full size"]
# 10 Dec (Grok's spec on PR 87): a global Stand aside that is not a hard sit-out blocks only these; the other families
# show it amber and fall back to their own gates at the smallest size.
GLOBAL_BLOCKS = ("a14", "f49")
SHORT = {"a14": "A14", "f49": "F49", "put_bwb": "put BWB", "fly": "fly", "cal": "calendars"}
FAMILIES = [("a14", "A14 put BWB"), ("f49", "F49 put fly"), ("put_bwb", "Put BWB"), ("fly", "Fly + call diagonal"), ("cal", "Calendars")]


def _c(cid: str, label: str, state: str, value: str | None, sub: str | None = None, tag: str | None = None,
       blocks: bool = False, link: str | None = None, asof: str | None = None, because: str | None = None) -> dict:
    """`asof` says how old the reading is: 'live', 'N min ago' or 'close of <date>' (daily signals are meant to be).
    `because`: a few words the verdict puts behind the name of a check that isn't known."""
    return {"id": cid, "label": label, "state": state, "value": value, "sub": sub, "tag": tag, "blocks": blocks, "link": link, "asof": asof, "because": because}


def age(f: dict | None) -> str | None:
    """A freshness row as words: 'live' under 2 minutes, else 'N min ago', None when never fetched."""
    if not f or f.get("age_min") is None:
        return None
    m = f["age_min"]
    return "live" if m < 2 else f"{m:.0f} min ago" if m < 120 else f"{m / 60:.0f} h ago"


def close_of(d) -> str | None:
    return f"close of {str(d)[:10]}" if d else None


def connection(tws: dict | None, fresh: list[dict] | None, live: bool = True, readings: list[dict] = ()) -> dict:
    """In market hours a key source that is stale, failed or never fetched blocks entries: no trigger on old data.
    Outside market hours it only warns (planning). `readings`: the rows of the line on top (system/dataline.py). One that isn't
    current turns the card amber: "data fresh" stood over FLY quotes nobody had read and yesterday's VIX (BUG-182)."""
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
    # BUG-174: a clock time, because this is worked out once and read for minutes. The PC page puts the line's own sentence here
    oldest = min((r["at"] for r in readings if r["at"]), key=datetime.fromisoformat, default=None)
    at = datetime.fromisoformat(oldest).astimezone(clock.ET) if oldest else None
    late = [r for r in readings if r["state"] in ("old", "failed", "missing")]
    if late:
        return _c("conn", "Connection & data", WARN, f"TWS {mode} · {len(late)} reading{'s' if len(late) > 1 else ''} not current", " · ".join(f"{r['label']}: {r['why'] or r['state']}" for r in late),
                  link="system", asof=f"{at:%a %H:%M} ET, the oldest reading" if at else None)
    return _c("conn", "Connection & data", OK, f"TWS {mode} · data fresh", "positions, option prices and index quotes · read-only, client " + str(tws.get("client_id", "?")),
              asof=f"{at:%a %H:%M} ET, the oldest reading" if at else None)


# What a trigger is pulled on: IBKR positions, the option marks the plans and graphs use, and the SPX/RUT chain.
KEY_SOURCES = ("ibkr_positions", "risk_marks", "index_chain")


QTY = ("IBKR_ONLY", "ONE_ONLY", "QTY_MISMATCH")      # reconcile.py: the kinds a trade he made since the report leaves behind


def recon(pos: dict | None, record: list[dict] | None = None, live: bool = False) -> dict:
    """`record` (risk/live_book.py): what he traded since the ONE report, which he writes down after the close. When that is all there is, and
    it is today's, nothing is wrong."""
    r = ((pos or {}).get("result") or {}).get("recon") if pos else None
    asof = age(((pos or {}).get("freshness") or {}).get("ibkr_positions"))
    if not r:
        return _c("recon", "IBKR ↔ ONE", MISSING, None, "positions not checked yet", link="positions")
    todo = [f for rows in (r.get("accounts") or {}).values() for f in rows if f.get("actionable") and not f.get("acknowledged")]
    drift = len(todo)
    ghost, unsettled = len(r.get("ghost_trades") or []), len(r.get("unsettled_trades") or [])
    sub = f"{ghost} ghost · {unsettled} unsettled"
    if drift and not ghost and live and record and all(x["today"] for x in record) and all(f.get("status") in QTY for f in todo):
        return _c("recon", "IBKR ↔ ONE", OK, f"{len(record)} to record after the close", words(record), link="positions", asof=asof)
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
    if rd.get("flips"):
        sub = f"{sub} · lifts at {rd['flips']}" if sub else f"lifts at {rd['flips']}"
    if size == STAND_ASIDE:
        hard = rd.get("sitout", True)  # an older payload without the flag: treat as a hard sit-out (stricter)
        return _c("size", "Readiness (size)", FAIL, size, sub if hard else f"{sub} · blocks A14 and F49; other structures at their own gates",
                  tag="heuristic", blocks=hard, link="market", asof=asof)
    if size.startswith("Unknown"):
        return _c("size", "Readiness (size)", MISSING, size, sub, tag="heuristic", link="market", asof=asof)
    return _c("size", "Readiness (size)", OK if size == FULL else WARN, size, sub, tag="heuristic", link="market", asof=asof)


def gate(cid: str, label: str, g: dict | None, who: str, blocks: bool = False) -> dict:
    """One of the Index board's backtest gates. `g` is the strict family's gate (A14's): a fail blocks the whole session only
    when `blocks` and every family fails it (VIX/VIX3M at 1.00+); otherwise the per-family rows say who it stops."""
    if not g or g.get("ok") is None:
        return _c(cid, label, MISSING, None, (g or {}).get("rule") or "no history", tag="backtested", link="index")
    v = g.get("value")
    sub = f"{who}: {g.get('rule')}" + (f" · clears at {g['flips']}" if g.get("flips") else "")
    return _c(cid, label, OK if g["ok"] else FAIL, f"{v:.3f}" if isinstance(v, (int, float)) else None,
              sub, tag="backtested", blocks=blocks and not g["ok"], link="index",
              asof=_gate_asof(g))


def _gate_asof(g: dict) -> str:
    """11 Dec: the board's gates now say their source ('src'); VIX9D/VIX's rule text never said "live with the chain",
    so it read "last close" while it was live. Older payloads fall back to the rule text."""
    src = g.get("src") or ("live" if "live with the chain" in str(g.get("rule")) else "close")
    return "with the quotes" if src == "live" else "last close"


def ts_check(strict: dict | None, soft: dict | None) -> dict:
    """VIX/VIX3M for the session: amber at 0.90 (A14 and calendars stop, F49 / put BWB / fly one size down), blocks every
    entry at 1.00 (backwardation, every family stops)."""
    c = gate("ivts", "VIX / VIX3M", soft, "every structure", blocks=True)
    if c["state"] == OK and strict and strict.get("ok") is False:
        c["state"] = WARN
        c["sub"] = (f"A14 and calendars stop at {strict['value']} (they need under 0.90) · F49, put BWB, fly one size down"
                    + (f" · A14 clears at {strict['flips']}" if strict.get("flips") else ""))
    return c


def _down(size: str, n: int = 1, floor: str = QUARTER) -> str:
    """n size steps down, never below `floor` (an amber gate trims size; it does not stand the family aside)."""
    if size not in STEPS:
        return size
    return STEPS[max(STEPS.index(floor), STEPS.index(size) - n)]


# 19 Dec 2026 (Bhavik, decision card): SPX/RUT short calendars paused. Real trades to 1 Dec: -$8.9k over 17, and the
# model can't price calendars (vol >30 DTE 4-9% high), so no tested edge. Switch: index.pause_calendars (System → Settings).
PAUSED_WHY = {"cal": "paused by you on 19 Dec: real calendars lost $8.9k over 17 trades and the model can't price them yet "
                     "(turn off in System → Settings → Index)"}


def paused(settings: dict | None) -> tuple[str, ...]:
    """The families you paused. 22 Dec 2026 (Bhavik: strip what is only noise): a paused family is left out of every
    new-trade screen, scan and chain fetch. Only the warning on Stage still names it, and held trades are managed as usual."""
    return ("cal",) if ((settings or {}).get("index") or {}).get("pause_calendars", True) else ()


# 28 Dec 2026 (Bhavik, decision card "All five"): F49 is watched, not offered. It stays on the board and in the signal log, so
# its record goes on; it is never a GO, and Stage says so and still sends (his 22 Dec choice). Held ones are managed as usual.
WATCH = "Watch only"
WATCH_WHY = {"f49": "On watch only since 28 Dec: no edge in the tests since 2018 once volatility is corrected, and the same bet as A14"}


def watched(settings: dict | None) -> tuple[str, ...]:
    """The families the hub follows but doesn't offer. Switch: index.watch_f49 (System → Settings)."""
    return ("f49",) if ((settings or {}).get("index") or {}).get("watch_f49", True) else ()


def families(rd: dict | None, ts: dict | None, soft: dict | None, front: dict | None,
             paused: tuple | list | set = (), watch: tuple | list | set = ()) -> list[dict]:
    """Per-family entry size for the session. `ts` = VIX/VIX3M gate for A14 and calendars (0.90), `soft` = the same reading
    for F49, put BWB and fly (amber 0.90-1.00, block at 1.00), `front` = VIX9D/VIX (A14 only). Missing data is never a pass."""
    size = (rd or {}).get("size")
    hard = bool((rd or {}).get("sitout"))
    strat = {x["name"]: x["size"] for x in (rd or {}).get("strategies") or []}
    out = []
    for fam, label in FAMILIES:
        if fam in paused:
            row = {"family": fam, "label": label, "size": STAND_ASIDE, "state": FAIL, "paused": True,
                   "why": PAUSED_WHY.get(fam, "paused by you (System → Settings)"), "flips": None}
            if fam in PER_SYM:
                row["by_sym"] = {sym: {k: row[k] for k in ("size", "state", "why")} for sym in ("SPX", "RUT")}
            out.append(row)
            continue
        row = _family(fam, label, "SPX", rd, ts, soft, front, size, hard, strat)
        if fam in PER_SYM:
            # 11 Dec (guardrails): readiness already sizes A14 and calendars per index (RUT has its own steps: its trend,
            # thin RVX premium). The family row stays SPX's; each symbol's own verdict rides along for the Check.
            row["by_sym"] = {sym: {k: r[k] for k in ("size", "state", "why")}
                             for sym, r in (("SPX", row), ("RUT", _family(fam, label, "RUT", rd, ts, soft, front, size, hard, strat)))}
        if fam in watch:      # `would`: the size its gates give today, for the signal log and the warning on Stage
            row = {**row, "watch": True, "would": row["size"], "gates_why": row["why"], "size": WATCH, "state": "watch", "why": WATCH_WHY.get(fam, "watch only")}
        out.append(row)
    return out


PER_SYM = ("a14", "cal")


def _family(fam, label, sym, rd, ts, soft, front, size, hard, strat) -> dict:
    """One family's session size for one index (`sym` picks readiness's own A14 / calendar row)."""
    why, flips = [], None
    g = ts if fam in ("a14", "cal") else soft
    base = size
    if fam == "a14" and strat.get(f"A14 {sym}"):
        base = strat[f"A14 {sym}"]          # readiness's own A14 steps (trend, front of curve)
    if fam == "cal" and strat.get(f"Calendar {sym}"):
        base = strat[f"Calendar {sym}"]     # and its calendar steps (events, trend)
    if not size or size.startswith("Unknown"):
        return {"family": fam, "label": label, "size": None, "state": MISSING, "why": "readiness size not known"}
    if hard:
        return {"family": fam, "label": label, "size": STAND_ASIDE, "state": FAIL, "why": (rd or {}).get("why") or "sit-out rule",
                "flips": (rd or {}).get("flips")}
    state = OK if base == FULL else WARN
    if size == STAND_ASIDE:
        if fam in GLOBAL_BLOCKS:
            base, state = STAND_ASIDE, FAIL
            why.append(f"readiness: stand aside ({(rd or {}).get('why')})")
            flips = (rd or {}).get("flips")
        else:
            base, state = QUARTER, WARN
            cal = next((x for x in (rd or {}).get("strategies") or [] if x["name"] == f"Calendar {sym}"), None)
            if fam == "cal" and cal is not None:
                # its own steps (term structure, trend, events) still apply from quarter size: never an upgrade
                base = STAND_ASIDE if cal.get("steps") is None else _down(QUARTER, cal["steps"], floor=STAND_ASIDE)
            why.append("readiness says stand aside: this family uses its own gates, at quarter size at most")
    if not g or g.get("ok") is None:
        base, state = None, MISSING
        why.append("VIX/VIX3M not known")
    elif g["ok"] is False:
        base, state = STAND_ASIDE, FAIL
        why.append(f"VIX/VIX3M {g['value']}: {g['rule']}")
        flips = flips or g.get("flips")
    elif g.get("step") and base not in (STAND_ASIDE, None):
        new = _down(base, g["step"])
        # 13 Dec (sync audit #11): already at the floor, the amber band changes nothing; don't claim a step down
        why.append(f"VIX/VIX3M {g['value']}: one size down (amber band)" if new != base else
                   f"VIX/VIX3M {g['value']}: at the Quarter floor (amber band; no smaller size)")
        base, state = new, WARN
        flips = flips or g.get("flips")
    if fam == "a14" and base not in (STAND_ASIDE, None):
        if not front or front.get("ok") is None:
            base, state = None, MISSING
            why.append("VIX9D/VIX not known")
        elif front["ok"] is False:
            base, state = STAND_ASIDE, FAIL
            why.append(f"VIX9D/VIX {front['value']}: {front['rule']}")
            flips = flips or front.get("flips")
    if base == STAND_ASIDE:
        state = FAIL
    return {"family": fam, "label": label, "size": base, "state": state,
            "why": "; ".join(why) or "no family-specific flags", "flips": flips}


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
    asof = f"read {et_stamp(heads.get('ts'))} ET" if heads.get("ts") else None
    if level == "unknown":
        return _c("events", "Event risk", MISSING, "Unknown", sub, link="desk/heads", asof=asof)
    return _c("events", "Event risk", {"green": OK, "amber": WARN, "red": WARN}.get(level, WARN), level.capitalize(), sub, link="desk/heads", asof=asof)


def et_stamp(ts) -> str:
    """13 Dec (sync audit #16): 'Fri 11 Dec 17:27' in ET. A bare 17:27 next to an 08:17 clock read like a future time."""
    from datetime import datetime

    from trading_hub.core import clock
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        t = t.astimezone(clock.ET) if t.tzinfo else t
        return f"{t:%a} {t.day} {t:%b %H:%M}"
    except ValueError:
        return str(ts)[:16]


def et_hhmm(ts) -> str:
    """11 Dec: heads-up stamps its read time in UTC; the label sliced the text and called it ET (21:23 'ET' was 16:23)."""
    from datetime import datetime

    from trading_hub.core import clock
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return (t.astimezone(clock.ET) if t.tzinfo else t).strftime("%H:%M")
    except ValueError:
        return str(ts)[11:16]


def limits(lim: dict | None, account: str) -> dict:
    accts = (lim or {}).get("accounts") or []
    if not lim or lim.get("status") != "ok" or not accts:
        return _c("limits", "Limits room", MISSING, None, (lim or {}).get("why") or "limits not checked yet", link="risk/limits")
    if lim.get("demo"):   # 23 Dec 2026: the demo book's room is not his, and here (and on the phone) nothing else says demo
        return _c("limits", "Limits room", MISSING, None, "this is the demo book, not yours: nothing about your limits is known", link="risk/limits")
    rows = accts if account == "All" else [a for a in accts if a.get("label") == account]
    if not rows:
        return _c("limits", "Limits room", MISSING, None, f"no limits row for {account}", link="risk/limits")
    over = [a for a in rows if a.get("over")]
    # 22 Dec 2026: a stress figure priced on stand-in volatilities can't say over or inside, so that account is "not known"
    # and takes no new entries until its volatilities are back.
    unsure = [a for a in rows if not a.get("over") and ((a.get("stress") or {}).get("guessed") and (a["stress"].get("limit") is not None or (a.get("crash") or {}).get("limit") is not None) or a.get("ibkr_gone"))]
    if unsure and len(unsure) == len(rows):
        why = " · ".join(f"{a.get('label')}: {a.get('reason')}" for a in unsure) if len(rows) > 1 else unsure[0].get("reason")
        return _c("limits", "Limits room", MISSING, None, why, link="risk/limits", asof=age(lim.get("freshness")),
                  because="IBKR's positions not read in full" if all(a.get("ibkr_gone") for a in unsure) else None)
    names, unknown = [x.get("label") for x in over], [x.get("label") for x in unsure]
    free = [x.get("label") for x in rows if x not in over and x not in unsure]
    val = " · ".join(([f"{', '.join(names)} over a limit"] if names else []) + ([f"{', '.join(unknown)} can't be checked"] if unknown else []))
    why = (over[0].get("stops") or over[0].get("alerts") or ["over"])[0] if over else unsure[0].get("reason") if unsure else None
    if over and not free:
        c = _c("limits", "Limits room", FAIL, val if len(rows) == 1 or unknown else "every account over a limit", why, blocks=True, link="risk/limits")
        c.update(blocked=names + unknown, unsure=unknown)
        return c
    if over or unsure:
        # 11 Dec (guardrails): one account over its limit stops new entries in THAT account only. Under "All" it used to
        # block the whole session, so SMSF over its 10% day-move limit stopped Borg and MGN too.
        c = _c("limits", "Limits room", WARN, val, f"no new entries in {', '.join(names + unknown)} ({why}) · open in {', '.join(free)}",
               link="risk/limits", asof=age(lim.get("freshness")))
        c.update(blocked=names + unknown, unsure=unknown, open=free)
        return c
    many = len(rows) > 1
    of = lambda x: f"{x['label']}: " if many else ""  # noqa: E731
    known = [x for x in rows if x.get("tightest")]      # BUG-73: this read every A14's worst case together against the limit for one
    if not known:
        return _c("limits", "Limits room", MISSING, None, rows[0].get("reason") or "no limit set", link="risk/limits")
    a = max(known, key=lambda x: x["tightest"]["pct"] / x["tightest"]["limit"])     # BUG-183: "All" showed the first account by name, and not the one with the least room
    near = a["tightest"]
    val, sub = f"{of(a)}{near['pct']:.1f}% of {near['limit']:g}%", f"{near['what']}, the limit closest to being used up"
    out = [(x, x["left_out"]) for x in rows if x.get("left_out")] + [(x, f"not checked, {x['reason']}") for x in rows if x not in known and x.get("reason") and not x.get("left_out")]
    if out:   # BUG-71: room worked out on a book that lacks something he holds is not a pass; it stops nothing by itself
        return _c("limits", "Limits room", WARN, val, " · ".join(of(x) + why for x, why in out), link="risk/limits",
                  asof=age(lim.get("freshness")))
    # BUG-176: 10.4% of 7.5% stood beside a green tick. It stops nothing (limits.evaluate: `stops`), and it isn't fine. An alert can also have no
    # percentage of its own: one A14 id too many, or a risk budget over its line with a trade of unknown size (BUG-183)
    said = [f"{of(x)}{t[:1].upper()}{t[1:]}" for x in sorted(rows, key=lambda x: x is not a) for t in x.get("alerts") or []]
    if said or near["pct"] > near["limit"]:
        first = said[0] if said else f"{near['what']} is over its limit"
        return _c("limits", "Limits room", WARN, val, f"{first}{f' (and {len(said) - 1} more)' if len(said) > 1 else ''}. A warning: it stops no new trade", link="risk/limits", asof=age(lim.get("freshness")))
    return _c("limits", "Limits room", OK, val, sub, link="risk/limits", asof=age(lim.get("freshness")))


def verdict(checks: list[dict], size: str | None, live: bool = True, fams: list[dict] | None = None) -> dict:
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
                "why": "Not known yet: " + ", ".join(c["label"] + (f" ({c['because']})" if c.get("because") else "") for c in deciding_missing) + ". Missing never counts as a pass.",
                "size": None}
    sz = size or by.get("size", {}).get("value")
    fams = [f for f in fams or [] if not f.get("watch")]      # one that is only watched opens and stops nothing
    if fams:
        open_ = [f for f in fams if f["state"] in (OK, WARN)]
        if not open_:
            stop = [f for f in fams if f["state"] == FAIL]
            lift = next((f["flips"] for f in stop if f.get("flips")), None)
            return {"state": "no_entries", "tone": "r" if stop else "a", "label": "Manage only · no new entries" if stop else "Manage only · data missing",
                    "why": "Every structure is stopped: " + "; ".join(f"{f['label']}: {f['why']}" for f in fams[:2])
                           + (f". Lifts at {lift}." if lift else ""), "size": None, "flips": lift}
        if len(open_) < len(fams):
            best = max(open_, key=lambda f: STEPS.index(f["size"]) if f["size"] in STEPS else -1)
            sz = best["size"]
            if not live:
                return {"state": "closed", "tone": "n", "label": "Market closed · plan only",
                        "why": "On today's readings it would be GO for " + ", ".join(f"{f['label']} ({f['size'].lower()})" for f in open_)
                               + "; check again in market hours.", "size": sz}
            return {"state": "go", "tone": "a", "label": "GO · " + ", ".join(SHORT[f["family"]] for f in open_) + " only",
                    "why": "Open: " + ", ".join(f"{f['label']} at {f['size'].lower()}" for f in open_) + ". Stopped: "
                           + ", ".join(f["label"] for f in fams if f["state"] not in (OK, WARN)) + ".", "size": sz}
    if not live:
        return {"state": "closed", "tone": "n", "label": "Market closed · plan only",
                "why": f"Prices are from the last session. On today's readings it would be GO at {(sz or 'unknown size').lower()}; check again in market hours.",
                "size": sz}
    tone = "g" if sz == FULL and not warns else "a"
    why = "Every deciding check passes." + (" Watch: " + "; ".join(f"{c['label']} {c['value']}" for c in warns) if warns else "")
    return {"state": "go", "tone": tone, "label": f"GO · {(sz or 'size unknown').lower()}", "why": why, "size": sz}
