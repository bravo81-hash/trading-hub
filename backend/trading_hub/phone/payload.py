"""The phone copy: picked from the hub's own GET routes (in-process, no TWS calls), cut down to what a phone screen
shows, numbers rounded, then scrubbed. Fields are picked by name, never passed through whole, so the POST token and
anything not listed here never leave the PC. A route that fails is recorded under `missing`, never as zero."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from trading_hub.core import clock
from trading_hub.risk import greeklines
from trading_hub.risk.graph import thin
from trading_hub.risk.greeklines import SECOND

log = logging.getLogger(__name__)
SCHEMA = 1

PATHS = ["shell", "system/line", "freshness", "pnl", "risk", "risk/trades", "risk/together/all", "risk/plans", "risk/book", "risk/book?days=7", "risk/capital",
         "decision",
         "session/check", "desk/heads", "market/regime", "market/term", "market/smile?symbol=SPX", "market/smile?symbol=RUT", "market/readiness", "market/expected",
         "index/pick", "stocks/held-plans", "stocks/bounce?live=false", "stocks/falling", "stocks/trend-funds", "stocks/ideas", "review/journal", "review/scoreboard", "alerts/tradingview",
         "market/breadth", "market/cross-asset", "market/sectors", "market/watchlist", "market/ohlcv?symbol=AMEX:SPY&count=340", "stocks/macro", "strategies", "review/evidence", "stocks/leaders",
         "plan", "plan/odds", "story/open", "ahead", "exits", "own-alerts", "risk/stress", "risk/stress/past", "risk/exposure", "risk/outcomes", "risk/outcomes?span=month", "risk/hedges", "story/closing", "risk/limits", "risk/switch", "stage/after", "positions"]
SLOW = {"review/journal", "review/scoreboard", "stocks/ideas", "market/term", "market/smile?symbol=SPX", "market/smile?symbol=RUT", "market/expected", "market/breadth",
        "market/cross-asset", "market/sectors", "market/watchlist", "market/ohlcv?symbol=AMEX:SPY&count=340", "stocks/macro", "strategies", "review/evidence"}  # rebuilt hourly
# Views the hub only has while TWS feeds it; service.keep_last holds their last good reading over a restart.
TWS_FED = ["risk", "risk/trades", "risk/together/all", "risk/plans", "risk/book", "risk/book?days=7", "risk/capital", "stocks/held-plans", "pnl",
           "plan", "plan/odds", "story/open", "ahead", "exits", "risk/stress", "risk/stress/past", "risk/exposure", "risk/outcomes", "risk/outcomes?span=month", "risk/hedges", "risk/limits", "stage/after"]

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
            "snapshot": slim((sh.get("snapshot") or {}).get("vol")), "staging": bool(sh.get("staging_enabled")), "computer": _computer(sh.get("twin")),
            "prep": pick(ok(raw, "system/line").get("prep"), "phase", "tone", "text")}


def _computer(t) -> dict | None:
    """Which of his two computers sent this (N21). None: he has one."""
    if not isinstance(t, dict) or not t.get("on") or not t.get("name"):
        return None
    o = t.get("other") or {}
    return {"name": t["name"], "other": o.get("name"), "other_on": o.get("on"), "behind": o.get("behind"), "warn": t.get("warn")}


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
            "accounts": accts, "names": names, "days": days[-130:], "weeks": weeks, "months": months, "calendar": _pnl_calendar(p.get("calendar"), t.get("captured_at"))}


def _pnl_calendar(c: Any, at: str | None = None) -> dict | None:
    """The PC's P&L calendar: the last 13 months, the eight biggest tickers a day. None = this PC's hub doesn't have it yet."""
    if not isinstance(c, dict) or not isinstance(c.get("days"), list):
        return None
    days = []
    last = (c.get("today") or (c["days"][-1]["d"] if c["days"] else ""))[:7]
    lo = f"{int(last[:4]) - 1}{last[4:]}" if last else ""        # whole months only: a month cut in the middle adds up to something else than on the PC
    for x in (x for x in c["days"] if x["d"][:7] >= lo):
        r = {"d": x.get("d"), "spx": rnd(x.get("spx")), "a": {n: {k: rnd(v) if k != "s" else v for k, v in v0.items() if v is not None} for n, v0 in (x.get("a") or {}).items()}, **({"c": rnd(x["c"])} if x.get("c") else {})}
        if x.get("t"):
            r["t"] = {n: [[s, rnd(v)] for s, v in rows[:8]] for n, rows in x["t"].items()}
        days.append(r)
    return {"today": c.get("today"), "currency": c.get("currency") or {}, "closed": [d for d in c.get("closed") or [] if d[:7] >= lo], "days": days,
            "live": c.get("live"), "statement": c.get("statement"), "at": at}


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


RULE_KEYS = ("id", "kind", "title", "do", "hard", "usd", "price", "date", "start", "state", "now", "near", "event")
PARTS = ("ok", "why", "pnl", "time", "price", "vol", "costs", "other", "from")
LEG = ("qty", "strike", "right", "expiry")


def _whole(p: dict) -> dict | None:
    """A trade's whole plan: its dates, every rule with where it stands, and what is next."""
    if not p:
        return None
    return {**pick(p, "basis", "name", "next", "entered", "first", "last", "max_loss"), "marks": [pick(m, "date", "kind", "label", "hard", "start", "event") for m in p.get("marks") or []],
            "rules": [pick(r, *RULE_KEYS) for r in p.get("rules") or []]}


def _told(s: dict) -> dict | None:
    """What happened to a trade: its steps, one point a day, and its result split up."""
    if not s:
        return None
    legs = lambda xs: [pick(x, *LEG) for x in xs or []]  # noqa: E731
    sp = s.get("split") or {}
    return {**pick(s, "why_none", "partial", "pnl", "off", "from"), "split": {**pick(sp, *PARTS), "legs": [pick(x, *LEG, "pnl", "on") for x in sp.get("legs") or []]}, "today": pick(s.get("today"), *PARTS), "range": s.get("range"),
            "steps": [{**pick(x, "kind", "title", "date", "cash"), "on": legs(x.get("on")), "off": legs(x.get("off")), "after": legs(x.get("after"))} for x in s.get("steps") or []],
            "days": [[rnd(v) for v in d] for d in s.get("days") or []]}


ORDER = ("side", "type", "price", "trigger", "units", "tif", "until", "working", "when", "role", "opens", "full", "closes", "usd", "also")


def _waiting(x: dict, read: dict) -> dict | None:
    """The orders that wait in TWS to close a trade. None: the hub didn't say; `known` false: TWS's orders couldn't be read."""
    if not x:
        return None
    return {"known": read.get("status") == "ok", **pick(read, "why", "read_at"), "cover": x.get("cover"), "target": pick(x["order"], "side", "px", "units") | pick(x.get("stand"), "usd", "why") if x.get("order") else None, "orders": [pick(o, *ORDER) for o in x.get("orders") or []]}


AFTER = ("max_gain", "max_loss", "breakevens", "end", "pop", "estimated")


def _ideas(a: dict) -> dict | None:
    """The changes worked out ahead for a trade that needs a decision, each with the trade as it would be after it."""
    if not a:
        return None
    curve = lambda x: {**pick(x, *AFTER), "ys": [round(y) for y in x.get("ys") or []]} if isinstance(x, dict) else None  # noqa: E731
    return {**pick(a, "at", "why", "spot", "source", "levels", "view"), "now": curve(a.get("now")),
            "ideas": [{**pick(i, "key", "name", "say", "when", "net", "tag", "why"), "legs": [pick(x, *LEG) for x in i.get("legs") or []], "after": curve(i.get("after"))} for i in a.get("ideas") or []]}


def _greek_lines(x: dict, idx: list[int]) -> dict | None:
    """Today's Greeks over the price, at every other price of the graph, today's and the strikes (gamma peaks there), in three figures. None when an
    option has no volatility, as on the PC."""
    t, lv = x.get("trade") or {}, x.get("levels") or []
    legs, at = t.get("legs") or [], [lv[i] for i in idx if i < len(lv)][::2]
    if x.get("status") != "ok" or not legs or len(at) < 2 or not t.get("spot") or not x.get("at") or any(lg.get("vol") is None or not lg.get("exp_at") for lg in legs):
        return None
    at = sorted({*at, *(p for p in (t["spot"], *(lg["strike"] for lg in legs)) if at[0] < p < at[-1])})
    got = greeklines.lines([{**pick(lg, "qty", "strike", "right", "vol"), "exp_at": datetime.fromisoformat(lg["exp_at"]), **({"from": t["spot"]} if x.get("follow") else {})} for lg in legs], at, t["spot"], [0], datetime.fromisoformat(x["at"]))[0]
    return {"levels": [rnd(v) for v in at], **{k: [float(f"{v:.3g}") for v in got[k]] for k in (*greeklines.NAMES, *SECOND)}}


def _drawn(x: dict) -> dict:
    """What the phone draws a risk graph from: 41 points across the view and every strike, whole dollars, the options and the Greeks."""
    t = x.get("trade") or {}
    idx = thin(x.get("levels") or x.get("xs") or [], x.get("view"), {lg.get("strike") for lg in t.get("legs") or []} - {None}, 41)
    cut = lambda ys: [round(ys[i]) if isinstance(ys[i], (int, float)) else None for i in idx if i < len(ys)]  # noqa: E731
    return {"legs": [pick(lg, "qty", "strike", "right", "expiry", "mid", "open_price", "price_src", "iv_src") for lg in (t.get("legs") or [])[:200]],
            "greeks": {**pick(x.get("greeks"), "delta", "gamma", "theta", "vega", "dollar_delta_1pct"), **slim(pick(x.get("greeks"), *SECOND, "by_expiry"))},
            "sd": rnd(x.get("sd")), "follow": x.get("follow"), "greek_lines": _greek_lines(x, idx),
            "xs": [rnd(x["xs"][i]) for i in idx], "levels": [rnd((x.get("levels") or [None] * (i + 1))[i]) for i in idx],
            "view": [rnd(v) for v in x.get("view") or []] or None,
            "steps": [{"label": s.get("label"), "days": s.get("days"), "ys": cut(s.get("ys") or [])} for s in (x.get("steps") or []) if isinstance(s, dict)]}


def _together(raw) -> list[dict]:
    """C29: each ticker with two or more open trades as one graph, over all accounts and per account."""
    return [{**pick(x, "id", "ticker", "for", "status", "model", "why", "ids"), **pick(x.get("trade"), "name", "account", "underlying", "spot", "margin", "pnl_now", "total_pct", "first_exp", "basis"), **_drawn(x), "unquoted": len((x.get("trade") or {}).get("unquoted") or []),
             "parts": [pick(p, "id", "name", "account", "pnl_now", "first_exp") | {"greeks": pick(p.get("greeks"), "dollar_delta_1pct", "theta", "wvega")} for p in x.get("parts") or []],
             "left_out": [pick(p, "id", "name", "account", "why") for p in x.get("left_out") or []]}
            for x in ok(raw, "risk/together/all").get("groups") or [] if isinstance(x, dict)]


def _trades(raw):
    whole = {str(p.get("id")): p for p in ok(raw, "plan").get("trades") or [] if isinstance(p, dict)}
    odds, told, ahead = (ok(raw, k).get("trades") or {} for k in ("plan/odds", "story/open", "ahead"))
    out_, read = {str(x.get("id")): x for x in ok(raw, "exits").get("trades") or [] if isinstance(x, dict)}, ok(raw, "exits").get("read") or {}
    plans = {p.get("id"): p for p in ok(raw, "risk/plans").get("plans") or [] if isinstance(p, dict)}
    out = []
    for x in ok(raw, "risk/trades").get("trades") or []:
        if not isinstance(x, dict):
            continue
        t = x.get("trade") or {}
        p = plans.get(t.get("id") or x.get("id")) or {}
        out.append({
            "id": t.get("id") or x.get("id"), "status": x.get("status"), "model": x.get("model"),
            **pick(t, "name", "account", "underlying", "strategy", "spot", "margin", "pnl_now", "one_pnl", "total_pct",
                   "day_chg", "day_pct", "entered", "dit_now", "entry_dte", "first_exp", "basis", "marked", "per_day"),
            "unquoted": len(t.get("unquoted") or []),
            **_drawn(x),
            "worst": slim(x.get("worst")),
            "plan": pick(p.get("plan"), *PLAN_KEYS) if p else None,
        })
        i = str(out[-1]["id"])
        w = whole.get(i) or {}
        out[-1] |= {"do": pick(w.get("do"), "tone", "label", "why", "rank"), "whole": _whole(w.get("plan")), "why_no_plan": w.get("why_no_plan"),
                    "odds": pick(odds.get(i), "odds", "why", "target", "stop"), "story": _told(told.get(i)), "ideas": _ideas(ahead.get(i)),
                    "waiting": _waiting(out_.get(i) or {}, read)}
    unpriced = [pick(u, "id", "name", "account", "strategy", "entered", "dit", "why")
                for u in ok(raw, "risk/plans").get("unpriced") or []]
    return out, unpriced


def _own_alerts(raw) -> dict | None:
    """His own alerts, to read: what each one waits for and how it stands. None when the hub didn't say."""
    d = ok(raw, "own-alerts")
    if not d:
        return None
    return {"look": pick(d.get("look"), "last_look", "why"), "rows": [
        {**pick(a, "id", "symbol", "account", "trade", "trade_name", "say", "hold", "any_time", "note", "status", "since", "met_at", "met", "gone", "spot", "marks"),
         "rows": [pick(r, "kind", "op", "value", "leg", "now", "say", "state", "text") for r in a.get("rows") or []],
         "plan": pick(a["plan"], "name", "lots", "legs", "changed") if a.get("plan") else None}
        for a in d.get("alerts") or [] if a.get("status") != "done"][:40]}


def _book(raw):
    b = ok(raw, "risk/book")
    if not b:
        return {}
    wi = b.get("what_if") or {}
    # `total.dated` is the curve on the asked date, and the plain route asks for today: the second line needs its own request
    wk = ok(raw, "risk/book?days=7").get("total") or {}
    return {"week": {"days": 7, "dated": slim(wk.get("dated"))} if wk.get("dated") else None,
            **pick(b, "xs", "pnl_now", "delta_1pct", "theta", "vega", "wvega", "worst", "n_trades", "greeks_guessed", "as_of", "source", "model"), "left_out": len(b.get("skipped") or []), "vega_by_expiry": slim(b.get("vega_by_expiry")),
            "total": slim(b.get("total")), "accounts": slim(b.get("accounts")),
            "what_if": pick(wi, "status", "sd_pct", "horizon_days", "vix", "spx", "sds", "spx_levels", "ivs", "grid", "accounts")}


def _capital(raw):
    c = ok(raw, "risk/capital")
    return pick(c, "margin", "theta_day", "book_pace", "gap_day", "by_strategy", "by_account", "by_ticker", "by_expiry", "buckets")


def _decision(raw):
    d = ok(raw, "decision")
    g = d.get("gates_now") or {}
    return {"verdict": pick(d.get("verdict"), "state", "tone", "label", "why", "size", "open"),
            "vol": pick(d.get("vol"), "vix", "vix3m", "vix9d", "term", "front", "src", "asof", "said"),
            "families": [pick(f, "family", "label", "size", "state", "why", "flips", "by_sym", "warn", "warn_tone") for f in d.get("families") or []],
            "cards": [pick(c, "id", "label", "group", "state", "why", "size", "what", "score", "warn", "warn_tone") for c in d.get("cards") or []],
            "gates": {"limits": slim(g.get("limits")), "ts": pick(g.get("ts"), "name", "ok", "warn", "value", "rule", "flips"),
                      "front": pick(g.get("front_gate"), "name", "ok", "warn", "value", "rule", "flips")},
            "readiness": pick(d.get("readiness"), "size", "why", "risk", "base", "date"),
            "window": pick(d.get("window"), "phase", "et", "melbourne", "open", "last_hour")}


def _session(raw):
    s = ok(raw, "session/check")
    ch = s.get("charts") or {}
    return {"checks": [pick(c, "id", "label", "state", "value", "sub", "blocks", "asof", "because") for c in s.get("checks") or []],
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
    return {"score": pick(h.get("score"), "level", "why", "pct24", "pct48", "feeds_down"), "macro": macro,
            "earnings": [pick(e, "sym", "name", "when", "zones", "session", "weight", "top") for e in (h.get("earnings") or [])[:20]],
            "futures": [pick(f, "sym", "index", "last", "chg", "spark", "implied", "cash", "alert", "at") for f in ov.get("futures") or []],
            "vx": slim(ov.get("vx")), "movers": [pick(m, "sym", "weight", "move", "alert") for m in (ov.get("movers") or [])[:10]],
            "stress": {**pick(st, "n", "of", "level", "pct", "date"),
                       "signals": [pick(x, "id", "group", "name", "on", "reading", "rule") for x in st.get("signals") or []],
                       "hist": slim(st.get("hist"))}}


def _smile(v):
    """The volatility page (E7): by strike today, before and usual; the last 80 recorded days of each reading."""
    return {**pick(v, "symbol", "tenor", "days", "usual_days", "imported", "taken", "why", "late", "today", "x", "past", "band", "read"),
            "hist": [pick(h, "date", "off", "old", "spot", "skew", "tail", "call", "atm") for h in (v.get("hist") or [])[-80:]]}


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
        "smile": {s: _smile(ok(raw, f"market/smile?symbol={s}")) for s in ("SPX", "RUT")},
        "readiness": pick(rd, "size", "why", "risk", "base", "inputs", "strategies", "ivts_band", "trends", "flips", "label", "date", "sitout"),
        "expected": {s: {**pick(v, "spot", "day_sd"),
                         "expiries": [pick(e, "expiry", "dte", "sd", "sd2", "iv", "straddle", "held") for e in (v.get("expiries") or [])[:4]]}
                     for s, v in (ex.get("symbols") or {}).items() if isinstance(v, dict)},
        "expected_ts": ex.get("ts"),
    }


def _wall(raw):
    """What Market's eight tiles need besides the sections above (C35): SPY with its two averages, the sectors, his watchlist, the macro ETFs' trend."""
    b = ok(raw, "market/ohlcv?symbol=AMEX:SPY&count=340").get("bars") or {}
    d, c = b.get("d") or [], b.get("c") or []

    def mean(i, n):
        w = c[i - n + 1:i + 1] if i >= n - 1 else []
        return rnd(sum(w) / n) if len(w) == n and all(isinstance(x, (int, float)) for x in w) else None
    days = every(list(range(max(0, len(d) - 130), len(d))), 65)
    sec = ok(raw, "market/sectors")
    return {"spy": [[d[i], rnd(c[i]), mean(i, 50), mean(i, 200)] for i in days],
            "sectors": {**pick(sec, "risk_on", "beat", "live", "above50", "rut_sectors_rs"), "date": ((sec.get("ratio") or {}).get("dates") or [None])[-1],
                        "rows": [pick(r, "sym", "name", "rs", "rsRank", "rsThenRank", "na") for r in sec.get("rows") or []]},
            "watch": [{**pick(r, "sym", "close", "bb", "rs"), "stfs": pick(r.get("stfs"), "active", "near", "breaking", "kind_label")} for r in ok(raw, "market/watchlist").get("watch") or []],
            "macro": [pick(r, "ticker", "status") for r in ok(raw, "stocks/macro").get("rows") or []]}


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
        ideas.append({**pick(r, "ticker", "state", "tier", "close", "close_kind", "spot", "spot_at", "chart_to", "date", "chart_score", "signal", "iv", "held", "verdict",
                             "verdict_why", "skip_why", "ma20", "ma50", "ma200", "rsi14", "support"),
                      "reasons": (r.get("reasons") or [])[:3] if isinstance(r.get("reasons"), list) else r.get("reasons"),
                      "best": pick(best, "name", "summary", "kind", "expiry", "dte", "net_mid", "max_loss", "max_profit", "rr", "liquidity", "marks")})
    return {"held": held, "held_counts": slim(hp.get("counts")), "held_basis": hp.get("basis"), "held_at": hp.get("saved_at"),
            "trades_why": hp.get("trades_why"), "marks_at": hp.get("marks_at"),
            "ideas": ideas, "idea_counts": slim(ide.get("counts")), "ideas_at": ide.get("at"),
            # why a "Take" may be too old to count (builtWords in built.ts says it in words, as on the PC)
            "ideas_run": pick(ide, "built_at", "stale", "restored", "today_missing", "last_bar", "sessions_behind", "last_session", "charts_old"),
            "regime": pick(ide.get("regime"), "label", "tone", "lean", "points")}


def _dips(raw):
    """The index dips (stocks/dips.py), to look at only. `due` is the open an order is for: the phone judges by it whether that has passed."""
    d = ok(raw, "stocks/bounce?live=false").get("dips") or {}
    rows = []
    for r in d.get("rows") or []:
        c = r.get("chart") or {}
        t = (c.get("t") or [])[-40:]
        rows.append({**pick(r, "ticker", "status", "why", "as_of", "action", "price", "due", "passed", "strict", "size_pct", "tests", "accounts", "trade", "stats"),
                     "chart": {"t": t, **{k: slim((c.get(k) or [])[-40:]) for k in ("c", "sma200", "rsi2")},
                               **{k: [x for x in c.get(k) or [] if x[0] in t] for k in ("buys", "adds", "sells")}} if t else None})
    return {"rows": rows, "size": slim(d.get("size")), **pick(d, "orders_pct", "after_pct")} if rows else None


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
            "drawdown": slim(sb.get("drawdown")),
            "fall": {a: pick(x, "level", "state", "asof") for a, x in (sb.get("fall") or {}).items()}}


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


def _strategies(raw):
    """Ideas > Strategies on the phone: the text, the example's payoff on about 40 points, and its plan in titles."""
    out = []
    for r in ok(raw, "strategies").get("rows") or []:
        ex = r.get("example") or {}
        g, f, p = ex.get("graph") or {}, ex.get("figures") or {}, ex.get("plan") or {}
        levels, at_expiry = g.get("levels") or [], g.get("expiry") or []
        view = g.get("view") or [min(levels, default=0), max(levels, default=0)]      # a small picture: the opening view only, every strike included
        keep = [i for i in thin(levels, view, [x["strike"] for x in ex.get("legs") or []], 41) if view[0] - 1e-6 <= levels[i] <= view[1] + 1e-6]
        out.append({**pick(r, "id", "group", "name", "say", "wants", "status_label", "tone", "good", "bad", "wrong", "fix"), "edge": pick(r.get("edge"), "value", "lo", "hi", "label", "how"),
                    "xs": [rnd(levels[i]) for i in keep], "ys": [rnd(at_expiry[i]) for i in keep], "on": ex.get("ticker"),
                    "legs": [pick(x, "qty", "strike", "right", "dte") for x in ex.get("legs") or []], **pick(f, "dte", "max_loss", "max_gain", "estimated"),
                    "exits": [x.get("title") for x in p.get("exits") or []], "spot": p.get("spot")})
    return out


def _trade_plans(raw):
    """Every trade plan in dot points, and the flashcards made from them (strategies/plans.py). Text of the hub's own, nothing of his."""
    x = ok(raw, "strategies").get("plans") or {}
    return {"groups": x.get("groups") or [], "rows": [{k: v for k, v in r.items() if k != "open"} for r in x.get("rows") or []]}


def _turn(raw):
    """Did the market turn (C37): the step, what to close in which order, the hedge for the rest. Example trades never go along."""
    x = ok(raw, "risk/switch")
    if not x:
        return {}
    b = x.get("book") or {}
    line = lambda r: pick(r, "id", "key", "name", "account", "underlying", "kind", "pnl", "dte", "label", "why", "group")  # noqa: E731
    lines = lambda k: [line(r) for r in b.get(k) or []]  # noqa: E731
    h = b.get("hedge") or {}
    book = {"status": "missing", "why": DEMO if b.get("demo") else b.get("why")} if b.get("demo") or b.get("status") != "ok" else {
        "status": "ok", "as_of": b.get("as_of"), "groups": [{**pick(g, "id", "title", "say"), "rows": [line(r) for r in g.get("rows") or []]} for g in b.get("groups") or []],
        "look": lines("look"), "unread": lines("unread"), "leave": lines("leave"), "hedge": {**pick(h, "status", "why"), "rows": slim(h.get("rows"))}}
    return {"switch": slim(x.get("switch")), "choices": slim(x.get("choices")), "book": book}


def _leaders(raw):
    """Ideas > Leaders: the 20 with a year of prices each, and how the rule did against the S&P 500 fund."""
    x = ok(raw, "stocks/leaders")
    if x.get("status") != "ok":
        return {}
    ev, rows, charts = x.get("evidence") or {}, x.get("rows") or {}, x.get("charts") or {}
    g = ev.get("growth") or {}
    return {**pick(x, "pick_day", "next_pick", "bars_to", "due", "note", "came", "left", "got", "asked", "at"), "keep": (x.get("rules") or {}).get("keep"),
            "rows": [{**pick(rows[t], "t", "name", "sector", "rank", "rank_now", "gain", "since", "since_gain", "new", "price", "avg", "sk", "traits"),
                      "spark": [rnd(v) for v in every((charts.get(t) or [])[-52:], 40)]} for t in x.get("basket") or [] if t in rows],
            "test": {"compare": [pick(c, "key", "label", "2010-now") for c in ev.get("compare") or []], "fund": slim(ev.get("fund")), "stays": pick(ev.get("stays"), "n", "win", "months"),
                     "t": ev.get("t_since_2010"), "live_note": ev.get("live_note"), "growth": {k: every(g.get(k), 90) for k in ("m", "leaders", "spy", "sk")}}}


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


def _alerts(raw):
    a = ok(raw, "alerts/tradingview")
    rows = a.get("alerts") or a.get("rows") or []
    return [pick(x, "received", "ticker", "symbol", "title", "message", "price", "kind", "at") for x in rows[:20] if isinstance(x, dict)]


def _stress(raw):
    """The whole book at each move and volatility change, per trade so the phone can add up an account; and the past days."""
    s, p = ok(raw, "risk/stress"), ok(raw, "risk/stress/past")
    day = ("date", "label", "move", "vix", "pnl", "by")
    past = {**pick(p, "n", "from", "to", "in20", "in100", "tail", "lost", "median", "nav", "n_trades", "crash", "beta_guessed"), "skipped": [pick(x, "name", "account", "why") for x in p.get("skipped") or []], "hist": p.get("hist"), "worst": [pick(x, *day) for x in (p.get("worst") or [])[:8]],
            "named": [pick(x, *day) for x in p.get("named") or []]} if p.get("status") == "ok" else {"why": p.get("why")}
    return {**pick(s, "why", "moves", "rows", "measured_to", "navs", "beta_guessed"), "trades": [{**pick(t, "id", "name", "account", "underlying", "soft"), "cells": t.get("cells")} for t in s.get("trades") or []],
            "skipped": [pick(x, "name", "account", "why") for x in s.get("skipped") or []], "past": past}


def _exposure(raw):
    """How long or short the book is at every move, per holding, with one unit of each hedge: the phone does the PC's own sums (hedge.ts)."""
    x = ok(raw, "risk/exposure")
    t = x.get("triggers") or {}
    tr = t.get("trend") or {}
    return {**pick(x, "why", "status", "spx", "spy", "put_why", "margin", "share_margin", "beta_guessed", "level", "later_days"), "moves": x.get("moves") or [], "put": x.get("put"),
            "items": [{**pick(i, "id", "name", "account", "underlying", "beta", "corr", "soft"), "pnl": i.get("pnl"), "slope": i.get("slope"), "later": i.get("later")} for i in x.get("items") or []],
            "accounts": [pick(a, "id", "smsf", "nav", "excess") for a in x.get("accounts") or []], "skipped": [pick(s, "name", "account", "why", "size") for s in x.get("skipped") or []],
            "triggers": {"trend": {**pick(tr, "why", "on", "since", "avg", "line", "back", "px", "asof"), "hist": [[p[0], rnd(p[1]), rnd(p[2])] for p in (tr.get("hist") or [])[::-1][:120:2][::-1]]},
                         "curve": pick(t.get("curve"), "why", "on", "term", "asof", "src")}}


def _outcomes(raw):
    """The spread of results for a week and a month, with what each trade does to the bad end (C22)."""
    keys = ("in20", "low", "mid", "high", "top", "bad", "full", "won")
    week = ok(raw, "risk/outcomes")

    def one(x):
        if x.get("status") != "ok":
            return {"status": "missing", "why": x.get("why")}
        return {**pick(x, "status", "span", "n", "from", "to", "vix", "beta_guessed"), "views": {a: {**pick(v, *keys), "hist": v.get("hist"), "by": v.get("by"), "parts": pick(v.get("parts"), "price", "time", "vol"), "market": pick(v.get("market"), "move", "vix", "down")}
                                                                                      for a, v in (x.get("views") or {}).items()},
                "ends": [i["id"] for i in x.get("items") or [] if i.get("ends")]}      # a month has more of them than a week
    return {"week": one(week), "month": one(ok(raw, "risk/outcomes?span=month")), "navs": pick(week, "navs").get("navs") or {},
            "items": [pick(i, "id", "name", "account", "underlying", "strategy", "soft", "ends") for i in week.get("items") or []], "skipped": [pick(s, "name", "account", "why") for s in week.get("skipped") or []]}


def _hedges(raw):
    """The hedges tried on a month's cases, every size (C23): the phone picks the size for a budget with the PC's own sums."""
    x = ok(raw, "risk/hedges")
    if x.get("status") != "ok":
        return {"status": "missing", "why": x.get("why")}
    days = [d for d in x.get("risk_days") or [] if d in (0, 30)]      # the risk graph now and in a month: the PC has the days between

    def risk(r):
        return [r["risk"][x["risk_days"].index(d)] for d in days] if r.get("risk") else None
    return {**pick(x, "status", "span", "n", "iv_day", "spx", "soft", "beta_guessed"), "moves": x.get("moves"), "risk_moves": x.get("risk_moves"), "risk_days": days, "tools": [{**pick(t, "id", "name", "say", "why", "iv_expiry", "price", "idle", "margin", "need"), **({"legs": t["legs"]} if t.get("legs") else {}), "curve": t.get("curve"), "risk": risk(t)} for t in x.get("tools") or []],
            "accounts": {a: {**pick(v, "place", "smsf", "bad", "mid", "theta", "nav", "excess", "budget", "down", "full", "tight", "ends", "soft", "guessed"), "curve": v.get("curve"), "risk": risk(v), "sizes": v.get("sizes")} for a, v in (x.get("accounts") or {}).items()},
            "skipped": [pick(s, "name", "account", "why") for s in x.get("skipped") or []]}


def _closing(raw):
    """How much of its best result each closed trade kept (I10), the newest 150."""
    x = ok(raw, "story/closing")
    rows = x.get("trades") or []
    return {**pick(x, "status", "why"), "n": len(rows), "trades": [pick(r, "key", "name", "ticker", "account", "strategy", "to", "pnl", "max", "approx", "kept", "days", "used", "stay", "stay_approx", "expired") for r in rows[:150]]}


def _log(raw):
    """What the new layout's Log needs beside the closed trades (C36): the newest 150 with their lessons, the tests that said no, and what ONE and IBKR
    disagree about. In the hub's own shape, so desk/logLogic.ts makes the same rows on the phone as on the PC."""
    j, r = ok(raw, "review/journal"), ok(raw, "positions").get("result") or {}
    jr, recon = j.get("journal") or {}, r.get("recon")
    closed = sorted((t for t in jr.get("trades") or [] if isinstance(t, dict) and t.get("close")), key=lambda t: str(t["close"]), reverse=True)[:150]
    have = {t.get("key") for t in closed}
    book = [b for b in jr.get("book") or [] if have & set(b.get("keys") or [b.get("key")])]
    dec = {b.get("decision") for b in book}
    one = None
    if recon:
        one = {"accounts": {a: [pick(f, "label", "status", "ibkr_qty", "one_qty", "ibkr_px", "one_px", "actionable", "acknowledged", "expected") for f in fs if f.get("actionable")]
                            for a, fs in (recon.get("accounts") or {}).items()},
               "unsettled_trades": [pick(t, "account", "ibkr_account", "trade_id", "trade_name", "pnl_settled") for t in recon.get("unsettled_trades") or []],
               "ghost_trades": [pick(t, "account", "ibkr_account", "trade_id", "trade_name") for t in recon.get("ghost_trades") or []]}
    return {"journal": {"trades": [pick(t, "key", "name", "ticker", "close", "exit_us", "dit", "pnl") for t in closed], "book": [pick(b, "key", "keys", "acct", "decision", "followed") for b in book],
                        "manual": {"journal_reviews": [pick(x, "decision", "lesson", "cause") for x in (jr.get("manual") or {}).get("journal_reviews") or [] if x.get("decision") in dec]}},
            "due": {"due": [pick(x, "decision", "why") for x in (j.get("due") or {}).get("due") or []]},
            "not_used": [pick(x, "name", "result", "label", "number", "why", "say") for x in ok(raw, "strategies").get("not_used") or []],
            "recon": one, "read": r.get("captured_at"), "one_at": (r.get("one") or {}).get("modified_at"), "one_error": r.get("one_error")}


def _falling(raw):
    """The falling-market tools (stocks/falling.py), to look at only."""
    x = ok(raw, "stocks/falling")
    s, p = x.get("slice") or {}, x.get("put") or {}
    if not x.get("trend"):
        return None
    return {"trend": pick(x["trend"], "side", "since", "as_of", "price", "average", "flips_at", "rsi2", "why"), "cfg": pick(x.get("cfg"), "fund_pct", "drift_pct", "put_risk_pct"), "book": pick(x.get("book"), "as_of", "old"),
            "slice": {"funds": [pick(f, "ticker", "say", "price", "as_of", "year_pct", "why") for f in s.get("funds") or []], "chart": s.get("chart"),
                      "accounts": [pick(a, "name", "held_usd", "target_usd", "act", "orders", "why") for a in s.get("accounts") or []], "test": s.get("test")},
            "put": {**pick(p, "state", "why"), "plan": p.get("plan"), "accounts": [pick(a, "name", "n", "usd", "why") for a in p.get("accounts") or []], "test": p.get("test")}}


def _fund_trend(raw):
    """The six-fund monthly trend (stocks/trend6.py), to look at only."""
    x = ok(raw, "stocks/trend-funds")
    if not x.get("decided"):
        return None
    return {**pick(x, "status", "why", "decided", "trade_on", "next", "cash_pct", "months", "test"), "cfg": pick(x.get("cfg"), "fund_pct"), "book": pick(x.get("book"), "as_of", "old"),
            "rows": [pick(r, "ticker", "say", "on", "ret_pct", "hurdle_pct", "vol_pct", "weight_pct", "as_of") for r in x.get("rows") or []],
            "accounts": [pick(a, "name", "target_usd", "rows", "need_usd", "why") for a in x.get("accounts") or []]}


def _limits(raw):
    """His limits, the ones he is trying, and what each open trade adds: the phone does the same sums as the PC's Limits page."""
    x = ok(raw, "risk/limits")
    c = x.get("config") or {}
    return {**pick(c, "values", "move"), "trial": (c.get("trial") or {}).get("values"), "pending": [pick(p, "key", "new", "effective") for p in c.get("pending") or []],
            "accounts": [pick(a, "label", "checked", "reason", "left_out", "nav_usd", "alerts", "stops") for a in x.get("accounts") or []],
            "each": [pick(e, "id", "name", "account", "underlying", "strategy", "margin", "bad", "bad_how", "lost", "by_share", "open_ended", "worst", "moves", "guessed") for e in x.get("each") or []],
            "budget": [pick(e, "id", "name", "account", "sleeve", "usd", "how") for e in x.get("budget") or []],
            "waiting": [pick(e, "id", "account", "usd") for e in x.get("waiting") or []], "left_out": [pick(e, "name", "account", "why") for e in x.get("left_out") or []]}


def _greeks(raw):
    """What the book makes when the S&P rises 1%, in a day and per point of volatility, per account and per name: the PC's own figures on Book, Now (BUG-208)."""
    x = ok(raw, "stage/after")
    return {"views": [{**pick(v, "id", "left"), "now": pick(v.get("now"), "delta", "theta", "vega"), "names": v.get("names") or []} for v in x.get("views") or []]} if x.get("status") == "ok" else None


SECTIONS = {"greeks": _greeks, "together": _together, "own_alerts": _own_alerts, "outcomes": _outcomes, "hedges": _hedges, "closing": _closing, "log": _log, "stress": _stress, "exposure": _exposure, "limits": _limits, "hub": _hub, "freshness": _freshness, "pnl": _pnl, "risk": _risk, "book": _book, "capital": _capital,
            "decision": _decision, "session": _session, "heads": _heads, "market": _market, "wall": _wall, "index": _index,
            "stocks": _stocks, "review": _review, "alerts": _alerts, "breadth": _breadth, "cross": _cross,
            "strategies": _strategies, "trade_plans": _trade_plans, "turn": _turn, "leaders": _leaders, "evidence": _evidence, "dips": _dips, "falling": _falling, "fund_trend": _fund_trend}


def shape(raw: dict, inbox: list[dict] | None = None) -> dict:
    # the last gate, whatever happened before it: a view that says demo goes out as missing, with that reason
    raw = {k: {"missing": DEMO if k in TWS_FED or k == "positions" else DEMO_RUN} if is_demo(v) else v for k, v in raw.items()}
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
