"""The phone copy: picked from the hub's own GET routes (in-process, no TWS calls), cut down to what a phone screen
shows, numbers rounded, then scrubbed. Fields are picked by name, never passed through whole, so the POST token and
anything not listed here never leave the PC. A route that fails is recorded under `missing`, never as zero."""
from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from trading_hub.core import clock

log = logging.getLogger(__name__)
SCHEMA = 1

PATHS = ["shell", "freshness", "pnl", "risk", "risk/trades", "risk/plans", "risk/book", "risk/book?days=7", "risk/capital",
         "decision",
         "session/check", "desk/heads", "market/regime", "market/term", "market/readiness", "market/expected",
         "index/pick", "stocks/held-plans", "stocks/ideas", "review/journal", "review/scoreboard", "alerts/tradingview",
         "market/breadth", "market/cross-asset", "desk/playbooks", "review/evidence",
         # what the Desk page asks the hub for (it runs on the phone against this copy)
         "desk/live-positions", "market/vix-conditions", "market/volatility", "stocks/iv"]
SLOW = {"review/journal", "review/scoreboard", "stocks/ideas", "market/term", "market/expected", "market/breadth",
        "market/cross-asset", "desk/playbooks", "review/evidence", "stocks/iv"}  # rebuilt hourly
# Views the hub only has while TWS feeds it; service.keep_last holds their last good reading over a restart.
TWS_FED = ["risk", "risk/trades", "risk/plans", "risk/book", "risk/book?days=7", "risk/capital", "stocks/held-plans",
           "desk/live-positions", "pnl"]
# The Desk page's own ticker list (DRILL_ORDER in static/desk.html); held stock tickers are added to it.
DESK_TICKERS = ["SPY", "QQQ", "IWM", "GLD", "GDX", "AAPL", "INTC", "NVDA", "MSFT", "META"]
DESK_DIRECT = ["desk/live-positions", "market/vix-conditions", "market/volatility", "stocks/iv"]


def desk_paths(raw: dict) -> list[str]:
    """Per-ticker routes the Desk page calls: daily bars (120) and IV for its tickers plus held stocks (max 24)."""
    tickers = list(DESK_TICKERS)
    lp = raw.get("desk/live-positions")
    for t in (lp.get("trades") or []) if isinstance(lp, dict) else []:
        u = str((t or {}).get("underlying") or "").upper()
        if (t or {}).get("workspace") == "stocks" and re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,9}", u) and u not in tickers:
            tickers.append(u)
    out = []
    for u in tickers[:24]:
        out += [f"market/ohlcv?symbol={u}&interval=1D&count=120", f"stocks/iv?ticker={u}"]
    return out


# ------------------------------------------------------------------ helpers
def rnd(x: Any) -> Any:
    if isinstance(x, bool) or not isinstance(x, float):
        return x
    if x != x or x in (float("inf"), float("-inf")):
        return None
    return round(x, 1) if abs(x) >= 1000 else round(x, 2) if abs(x) >= 10 else round(x, 4)


def slim(o: Any, cap: int = 60, depth: int = 0) -> Any:
    """Round every float and cap every list (keeps the first `cap` items)."""
    if depth > 8:
        return None
    if isinstance(o, dict):
        return {k: slim(v, cap, depth + 1) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [slim(v, cap, depth + 1) for v in list(o)[:cap]]
    return rnd(o)


def pick(d: Any, *keys: str) -> dict:
    d = d if isinstance(d, dict) else {}
    return {k: rnd(d.get(k)) if not isinstance(d.get(k), (dict, list)) else slim(d.get(k)) for k in keys if k in d}


def every(xs: Any, n: int) -> list:
    """Keep about n points of a long series, always the last one."""
    xs = list(xs or [])
    if len(xs) <= n:
        return xs
    step = len(xs) / n
    out = [xs[int(i * step)] for i in range(n)]
    out[-1] = xs[-1]
    return out


def gone(v: Any) -> bool:
    """A view the collector could not read ({"missing": "why"}). Routes that carry their own `missing: false` are fine."""
    return isinstance(v, dict) and isinstance(v.get("missing"), str)


DEMO = "the hub is showing its demo book, not yours"
DEMO_RUN = "the hub's last run used demo data, not the market"


def is_demo(v: Any) -> bool:
    """Made-up data, by its own label. No screen of the phone may show it: it would read as his."""
    if not isinstance(v, dict):
        return False
    return bool(v.get("demo")) or str(v.get("source") or "").lower().startswith("demo") or is_demo(v.get("result"))


def has_data(v: Any) -> bool:
    """A TWS-fed view that holds a reading. An empty book that was read (`as_of` set) is a reading; "not loaded" is not, and
    neither is the hub's demo book."""
    return (isinstance(v, dict) and bool(v) and not gone(v) and not is_demo(v) and v.get("status") != "missing"
            and not (v.get("status") == "empty" and not v.get("as_of")))


def ok(raw: dict, path: str) -> dict:
    v = raw.get(path)
    return v if isinstance(v, dict) and not gone(v) else {}


# ------------------------------------------------------------------ sections
def _hub(raw):
    sh = ok(raw, "shell")
    tws = sh.get("tws") or {}
    return {"session": sh.get("session"), "et": sh.get("et"), "melbourne": sh.get("melbourne"),
            "account": sh.get("account"), "accounts": sh.get("accounts") or [],
            "tws": "live" if tws.get("connected") and tws.get("mode") == "live" else
                   "paper" if tws.get("connected") else "offline",
            "snapshot": slim((sh.get("snapshot") or {}).get("vol")), "staging": bool(sh.get("staging_enabled"))}


def _freshness(raw):
    f = raw.get("freshness")
    rows = f if isinstance(f, list) else (f.get("sources") or []) if isinstance(f, dict) and not gone(f) else []
    return [pick(r, "source", "label", "state", "age_min", "error", "last_ok") for r in rows if isinstance(r, dict) and r.get("label")]


def _pnl(raw):
    p = ok(raw, "pnl")
    t = p.get("today") or {}
    accts = []
    for alias, a in (t.get("accounts") or {}).items():
        by = sorted(((k, v.get("daily")) for k, v in (a.get("by_ticker") or {}).items() if isinstance(v, dict)),
                    key=lambda kv: -abs(kv[1] or 0))
        accts.append({"alias": alias, **pick(a, "nav", "currency", "nav_change", "prior_nav", "prior_date", "ibkr_daily",
                                             "ibkr_unrealized", "ibkr_realized"),
                      "by_ticker": [{"t": k, "pnl": rnd(v)} for k, v in by[:10]]})
    h = p.get("history") or {}
    names = h.get("accounts") or []
    days, weeks, months = [], [], []
    for w in reversed(h.get("weeks") or []):
        ac = w.get("acct") or {}
        weeks.append({"key": w.get("key"), "acct": {n: pick(ac.get(n), "pnl", "pct", "end_nav") for n in names if ac.get(n)}})
        # one record a day per account ({"date", "pnl", "nav", ...}); 22 Dec: the whole record was sent as the number,
        # so the phone's daily P&L calendar and 30-day bars were blank
        daily = {n: {x.get("date"): x.get("pnl") for x in (ac.get(n) or {}).get("daily") or [] if isinstance(x, dict)} for n in names}
        for d in w.get("days") or []:
            days.append({"d": d, **{n: rnd(daily[n].get(d)) for n in names}})
    for m in reversed(h.get("months") or []):
        ac = m.get("acct") or {}
        months.append({"key": m.get("key"), "acct": {n: pick(ac.get(n), "pnl", "pct", "end_nav") for n in names if ac.get(n)}})
    return {"session": t.get("session"), "in_session": t.get("in_session"), "captured_at": t.get("captured_at"),
            "accounts": accts, "names": names, "days": days[-130:], "weeks": weeks, "months": months}


def _risk(raw):
    r = (ok(raw, "risk").get("result") or {})
    b = r.get("book") or {}
    by = []
    for x in b.get("by_ticker") or []:
        t = x.get("ticker") or x.get("underlying") or x.get("symbol") or x.get("key")
        by.append({"t": t, **pick(x, "delta", "gamma", "vega", "theta", "delta_dollars", "daily_pnl", "unrealized_pnl",
                                  "market_value", "positions", "greeks_missing")})
    radar = b.get("radar") or {}
    leg = ("account", "underlying", "expiry_label", "strike", "right", "qty", "dte", "spot", "delta", "extrinsic", "itm")
    return {"captured_at": r.get("captured_at"), "worst_headroom_pct": rnd(r.get("worst_headroom_pct")),
            "nav": rnd(b.get("nav")), "nav_currency": b.get("nav_currency"),
            "totals": pick(b.get("totals"), "currency", "theta", "vega", "delta_dollars", "gamma_dollars", "move_up_1pct",
                           "move_down_1pct", "daily_pnl", "unrealized_pnl", "missing_greeks"),
            "by_ticker": by, "expiring": [pick(x, *leg) for x in (radar.get("expiring") or [])[:12]],
            "assignment": [pick(x, *leg) for x in (radar.get("assignment_risk") or [])[:12]],
            "iv": {k: pick(v, "iv", "iv_rank", "iv_percentile", "chg_pct", "low_1y", "high_1y", "iv_as_of")
                   for k, v in (r.get("iv") or {}).items() if isinstance(v, dict)}}


PLAN_KEYS = ("act", "label", "why", "pri", "how", "tp", "decide", "stop", "dte", "time_dte", "max_days", "dit", "lv",
             "exits", "unverified", "partial", "basis", "notes")


def _trades(raw):
    plans = {p.get("id"): p for p in ok(raw, "risk/plans").get("plans") or [] if isinstance(p, dict)}
    out = []
    for x in ok(raw, "risk/trades").get("trades") or []:
        if not isinstance(x, dict):
            continue
        t = x.get("trade") or {}
        idx = list(range(0, len(x.get("xs") or []), 2))
        if idx and idx[-1] != len(x["xs"]) - 1:
            idx.append(len(x["xs"]) - 1)
        cut = lambda ys: [round(ys[i]) if isinstance(ys[i], (int, float)) else None for i in idx if i < len(ys)]  # noqa: E731
        p = plans.get(t.get("id") or x.get("id")) or {}
        out.append({
            "id": t.get("id") or x.get("id"), "status": x.get("status"), "model": x.get("model"),
            **pick(t, "name", "account", "underlying", "strategy", "spot", "margin", "pnl_now", "one_pnl", "total_pct",
                   "day_chg", "day_pct", "entered", "dit_now", "entry_dte", "first_exp", "basis", "marked", "per_day"),
            "unquoted": len(t.get("unquoted") or []),
            "legs": [pick(lg, "qty", "strike", "right", "expiry", "mid", "open_price", "price_src") for lg in (t.get("legs") or [])[:12]],
            "greeks": pick(x.get("greeks"), "delta", "gamma", "theta", "vega", "dollar_delta_1pct"),
            "xs": [rnd(x["xs"][i]) for i in idx], "levels": [rnd((x.get("levels") or [None] * (i + 1))[i]) for i in idx],
            "steps": [{"label": s.get("label"), "days": s.get("days"), "ys": cut(s.get("ys") or [])}
                      for s in (x.get("steps") or []) if isinstance(s, dict)],
            "worst": slim(x.get("worst")),
            "plan": pick(p.get("plan"), *PLAN_KEYS) if p else None,
        })
    unpriced = [pick(u, "id", "name", "account", "strategy", "entered", "dit", "why")
                for u in ok(raw, "risk/plans").get("unpriced") or []]
    return out, unpriced


def _book(raw):
    b = ok(raw, "risk/book")
    if not b:
        return {}
    wi = b.get("what_if") or {}
    # `total.dated` is the curve on the asked date, and the plain route asks for today: the second line needs its own request
    wk = ok(raw, "risk/book?days=7").get("total") or {}
    return {"week": {"days": 7, "dated": slim(wk.get("dated"))} if wk.get("dated") else None,
            **pick(b, "xs", "pnl_now", "delta_1pct", "theta", "vega", "worst", "n_trades", "as_of", "source", "model"),
            "total": slim(b.get("total")), "accounts": slim(b.get("accounts")),
            "what_if": pick(wi, "status", "sd_pct", "horizon_days", "vix", "spx", "sds", "spx_levels", "ivs", "grid", "accounts")}


def _capital(raw):
    c = ok(raw, "risk/capital")
    return pick(c, "margin", "theta_day", "book_pace", "gap_day", "by_strategy", "by_account", "by_ticker", "by_expiry", "buckets")


def _decision(raw):
    d = ok(raw, "decision")
    g = d.get("gates_now") or {}
    return {"verdict": pick(d.get("verdict"), "state", "tone", "label", "why", "size", "open"),
            "vol": pick(d.get("vol"), "vix", "vix3m", "vix9d", "term", "front", "src", "asof"),
            "families": [pick(f, "family", "label", "size", "state", "why", "flips", "by_sym") for f in d.get("families") or []],
            "cards": [pick(c, "id", "label", "group", "state", "why", "size", "what", "score") for c in d.get("cards") or []],
            "gates": {"limits": slim(g.get("limits")), "ts": pick(g.get("ts"), "name", "ok", "warn", "value", "rule", "flips"),
                      "front": pick(g.get("front_gate"), "name", "ok", "warn", "value", "rule", "flips")},
            "readiness": pick(d.get("readiness"), "size", "why", "risk", "base", "date"),
            "window": pick(d.get("window"), "phase", "et", "melbourne", "open", "last_hour")}


def _session(raw):
    s = ok(raw, "session/check")
    ch = s.get("charts") or {}
    return {"checks": [pick(c, "id", "label", "state", "value", "sub", "blocks", "asof") for c in s.get("checks") or []],
            "strategies": slim(s.get("strategies")),
            "charts": {"spx": every(ch.get("spx"), 60), "band": slim(ch.get("band")), "ivts": every(ch.get("ivts"), 40),
                       "front": every(ch.get("front"), 40), "curve": slim(ch.get("curve")), "ts_max": ch.get("ts_max"),
                       "front_max": ch.get("front_max"), "basis": ch.get("basis")}}


def _heads(raw):
    h = ok(raw, "desk/heads")
    if not h:
        return {}
    now = datetime.now(UTC).isoformat()
    macro = [pick(m, "date", "title", "importance", "zones", "forecast", "previous", "actual", "period")
             for m in h.get("macro") or [] if isinstance(m, dict) and (m.get("date") or "") >= now[:10]]
    macro = [m for m in macro if (m.get("importance") or 0) >= 1][:30] or macro[:20]
    ov = h.get("overnight") or {}
    st = h.get("stress") or {}
    return {"score": pick(h.get("score"), "level", "why", "pct24", "pct48"), "macro": macro,
            "earnings": [pick(e, "sym", "name", "when", "zones", "session", "weight", "top") for e in (h.get("earnings") or [])[:20]],
            "futures": [pick(f, "sym", "index", "last", "chg", "spark", "implied", "cash", "alert", "at") for f in ov.get("futures") or []],
            "vx": slim(ov.get("vx")), "movers": [pick(m, "sym", "weight", "move", "alert") for m in (ov.get("movers") or [])[:10]],
            "stress": {**pick(st, "n", "of", "level", "pct", "date"),
                       "signals": [pick(x, "id", "group", "name", "on", "reading", "rule") for x in st.get("signals") or []],
                       "hist": slim(st.get("hist"))}}


def _market(raw):
    rg = ok(raw, "market/regime")
    bn = rg.get("banner") or {}
    bm = rg.get("big_move") or {}
    tm = ok(raw, "market/term")
    rd = ok(raw, "market/readiness")
    ex = ok(raw, "market/expected")
    hist = {k: every([[p.get("d"), rnd(p.get("v"))] for p in v if isinstance(p, dict)][-250:], 125)
            for k, v in (tm.get("vix_hist") or {}).items() if isinstance(v, list)}
    ratio = tm.get("ratio") or {}
    return {
        "regime": pick(bn, "label", "tone", "lean", "points", "validated", "notes", "indexes", "vix", "sectors"),
        "big_move": {**pick(bm, "spot", "sma200", "dist_ma200_pct", "rsi2", "rsi14", "rv10", "rv20", "atr_pct", "vix", "vix9d",
                            "vix3m", "vix6m", "n_on", "cluster", "strong_cluster", "base_rate_pct", "banners", "as_of", "source"),
                     "signals": [pick(s, "id", "label", "on", "value", "precision_pct", "lift", "validated") for s in bm.get("signals") or []]},
        "asof": slim(rg.get("asof")),
        "term": {"date": tm.get("date"), "curves": slim(tm.get("curves")), "extra": slim(tm.get("extra")),
                 "ratio": {**pick(ratio, "now", "z", "pct"),
                           "hist": every([[p.get("d"), rnd(p.get("v"))] for p in ratio.get("hist") or [] if isinstance(p, dict)][-250:], 125)},
                 "hist": hist},
        "readiness": pick(rd, "size", "why", "risk", "base", "inputs", "strategies", "ivts_band", "trends", "flips", "label", "date", "sitout"),
        "expected": {s: {**pick(v, "spot", "day_sd"),
                         "expiries": [pick(e, "expiry", "dte", "sd", "sd2", "iv", "straddle", "held") for e in (v.get("expiries") or [])[:4]]}
                     for s, v in (ex.get("symbols") or {}).items() if isinstance(v, dict)},
        "expected_ts": ex.get("ts"),
    }


def _index(raw):
    p = ok(raw, "index/pick")
    cells = []
    for c in p.get("cells") or []:
        best = c.get("best") if isinstance(c.get("best"), dict) else {}
        cells.append({**pick(c, "sym", "structure", "checks_ok", "checks_passed", "checks_n", "rank"),
                      "best": pick(best, "label", "what", "expiry", "dte", "credit", "debit", "max_risk", "pop", "score", "strikes")})
    return {"cells": cells, "pick": slim(p.get("pick")), "model_pick": slim(p.get("model_pick")), "chain_ts": p.get("chain_ts"),
            "model": p.get("model"), "trend": slim(p.get("trend"))}


def _stocks(raw):
    hp = ok(raw, "stocks/held-plans")
    ide = ok(raw, "stocks/ideas")
    held = [pick(r, "ticker", "accounts", "structures", "bias", "status", "label", "why", "close", "date", "atr", "ma20", "ma50",
                 "ma200", "line", "line_basis", "dist_atr", "line_dist_atr", "tag", "flags", "warnings", "rules", "trades",
                 "close_kind", "early")
            for r in hp.get("rows") or []]
    rank = {"Take": 0, "Watch": 1, "Held": 2, "Skip": 3}
    rows = sorted((r for r in ide.get("rows") or [] if isinstance(r, dict)),
                  key=lambda r: (rank.get(str(r.get("verdict") or ""), 9), -(r.get("chart_score") or 0)))
    ideas = []
    for r in rows[:20]:
        best = r.get("best") if isinstance(r.get("best"), dict) else {}
        ideas.append({**pick(r, "ticker", "state", "tier", "close", "close_kind", "date", "chart_score", "signal", "iv", "held", "verdict",
                             "verdict_why", "skip_why", "ma20", "ma50", "ma200", "rsi14", "support"),
                      "reasons": (r.get("reasons") or [])[:3] if isinstance(r.get("reasons"), list) else r.get("reasons"),
                      "best": pick(best, "name", "label", "structure", "expiry", "dte", "credit", "debit", "max_risk", "pop", "score")})
    return {"held": held, "held_counts": slim(hp.get("counts")), "held_basis": hp.get("basis"), "held_at": hp.get("saved_at"),
            "trades_why": hp.get("trades_why"), "marks_at": hp.get("marks_at"),
            "ideas": ideas, "idea_counts": slim(ide.get("counts")), "ideas_at": ide.get("at"),
            "regime": pick(ide.get("regime"), "label", "tone", "lean", "points")}


def _review(raw):
    j = ok(raw, "review/journal")
    views = j.get("views") or {}
    jr = j.get("journal") or {}
    closed = [t for t in jr.get("trades") or [] if isinstance(t, dict) and t.get("close")]
    closed.sort(key=lambda t: str(t.get("close")), reverse=True)
    ov = views.get("overview") or {}
    sb = (ok(raw, "review/scoreboard").get("scoreboard") or {})
    return {"overview": {**pick(ov, "n", "open", "wins", "win_rate", "pnl", "avg_pnl", "by_strategy"), "curve": every(ov.get("curve"), 120)},
            "edge": [pick(e, "strategy", "n", "expectancy_r", "avg_win_r", "avg_loss_r", "payoff", "win_rate", "judge") for e in views.get("edge") or []],
            "discipline": pick(views.get("discipline"), "scored", "followed", "rate", "broken", "mean_r_followed", "mean_r_broken"),
            "behaviour": slim(views.get("behaviour")),
            "due": [pick(d, "decision", "ticker", "strategy", "why", "exit") for d in ((j.get("due") or {}).get("due") or [])[:20]],
            "streak": (j.get("due") or {}).get("streak"),
            "recent": [pick(t, "name", "ticker", "strategy", "open", "close", "pnl", "ret", "dit", "adjustments") for t in closed[:30]],
            "drawdown": slim(sb.get("drawdown"))}


def _breadth(raw):
    b = ok(raw, "market/breadth")
    out = {}
    for key, v in (b.get("series") or {}).items():  # flat keys: "BR.SPX.20", "BR.NDX.50", "BR.SPX.AD" ...
        if isinstance(v, dict) and str(key).startswith("BR."):
            out[str(key)[3:]] = {**pick(v, "label", "now", "then5", "date"),
                                 "hist": every([[h.get("d"), rnd(h.get("v"))] for h in v.get("hist") or [] if isinstance(h, dict)], 60)}
    return {"series": out, "state": b.get("s5fi_state")}


def _cross(raw):
    c = ok(raw, "market/cross-asset")
    pairs = []
    for p in c.get("pairs") or []:
        if isinstance(p, dict):
            n = len(p.get("vals") or [])
            idx = every(list(range(n)), 45)
            pairs.append({**pick(p, "pair", "desc", "now", "sma20", "above"),
                          "d": [(p.get("dates") or [None] * n)[i] for i in idx],
                          "v": [rnd((p.get("vals") or [None] * n)[i]) for i in idx],
                          "s": [rnd((p.get("sma") or [None] * n)[i]) for i in idx]})
    return {"pairs": pairs, "canary": slim(c.get("canary"))}


def _playbooks(raw):
    pb = ok(raw, "desk/playbooks")
    return [{**pick(r, "id", "name", "verdict", "verdict_label"),
             "hub": pick(r.get("hub_rule"), "status", "entry", "target", "defense", "basis"),
             "book": pick(r.get("playbook"), "source", "entry", "target", "defense", "best_time", "worst_time"),
             "differences": (r.get("differences") or [])[:5]} for r in pb.get("rows") or [] if isinstance(r, dict)]


def _evidence(raw):
    e = ok(raw, "review/evidence")
    ev = e.get("evidence") or {}
    return {"as_of": e.get("as_of"), "n": ev.get("n"), "note": ev.get("note"),
            "features": [{**pick(f, "key", "label", "hint", "n", "win_n", "loss_n", "win_median", "loss_median"),
                          "rule": pick(f.get("best_rule"), "side", "threshold", "skipped", "skipped_losers", "skipped_winners",
                                       "pnl_skipped", "pnl_kept")} for f in ev.get("features") or [] if isinstance(f, dict)],
            "by_strategy": [pick(s, "strategy", "n", "wins", "pnl") for s in ev.get("by_strategy") or []],
            "trades": [pick(t, "date", "strategy", "pnl", "ret_pct", "win", *[f.get("key") for f in ev.get("features") or []
                                                                              if isinstance(f, dict) and f.get("key")])
                       for t in (ev.get("trades") or [])[:80] if isinstance(t, dict)]}


def _desk(raw):
    """{"/api/<path>": payload} for the Desk page's own requests. Bars keep all 120 rows."""
    out = {}
    for p, v in raw.items():
        if (p in DESK_DIRECT or p.startswith("market/ohlcv?") or p.startswith("stocks/iv?")) and isinstance(v, dict) and not gone(v):
            out["/api/" + p] = slim(v, 400)
    return out


def _alerts(raw):
    a = ok(raw, "alerts/tradingview")
    rows = a.get("alerts") or a.get("rows") or []
    return [pick(x, "received", "ticker", "symbol", "title", "message", "price", "kind", "at") for x in rows[:20] if isinstance(x, dict)]


SECTIONS = {"hub": _hub, "freshness": _freshness, "pnl": _pnl, "risk": _risk, "book": _book, "capital": _capital,
            "decision": _decision, "session": _session, "heads": _heads, "market": _market, "index": _index,
            "stocks": _stocks, "review": _review, "alerts": _alerts, "breadth": _breadth, "cross": _cross,
            "playbooks": _playbooks, "evidence": _evidence, "desk": _desk}


def shape(raw: dict, inbox: list[dict] | None = None) -> dict:
    # the last gate, whatever happened before it: a view that says demo goes out as missing, with that reason
    raw = {k: {"missing": DEMO if k in TWS_FED else DEMO_RUN} if is_demo(v) else v for k, v in raw.items()}
    out: dict = {"schema": SCHEMA, "built": datetime.now(UTC).isoformat(timespec="seconds"),
                 "built_et": clock.now_et().isoformat(timespec="minutes"),
                 "missing": {**{k: v["missing"] for k, v in raw.items() if gone(v)}, **(raw.get("_lost") or {})}}
    kept = raw.get("_kept") or {}
    out["kept"] = {"at": min(kept.values()), "views": sorted(kept), "why": raw.get("_why") or {}} if kept else None
    out["read_at"] = raw.get("_read_at") or {}      # each TWS-fed view's own time: the phone says so when it is old
    for name, fn in SECTIONS.items():
        try:
            out[name] = fn(raw)
        except Exception as e:  # noqa: BLE001 - one broken section must not stop the phone copy; it says so
            log.exception("phone payload section %s failed", name)
            out[name] = None
            out["missing"][name] = f"{type(e).__name__}: {e}"[:160]
    out["trades"], out["unpriced"] = out.pop("trades", None) or _safe_trades(raw, out)
    out["inbox"] = inbox or []
    return out


def _safe_trades(raw, out):
    try:
        return _trades(raw)
    except Exception as e:  # noqa: BLE001
        log.exception("phone payload trades failed")
        out["missing"]["trades"] = f"{type(e).__name__}: {e}"[:160]
        return [], []
