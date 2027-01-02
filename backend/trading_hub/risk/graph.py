"""C5 per-trade risk graph and C6 book vs % move (with the book what-if grid).

Curves are total trade P&L (US$) against the underlying's % move: today (T+0), on a chosen date
(T+N, frozen at the trade's first expiry) and at the first expiry. RUT moves `beta` x the move.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from . import greeklines, volmove
from .model import DAY, YEAR_S, follow as follow_, greeks, ok, pnl_at, prep, shift_by_expiry, shifted, spread, value
from .stress import beta_for

N_POINTS = 81  # from: od web/risk.js:530
IN_VIEW, OUTSIDE = 141, 18          # points of a graph he can zoom: inside its opening view, and on each side of it
EMS, EM_CAP = 1.5, 0.35             # the opening view shows 1.5 expected moves to the first expiry, at most 35% each way
WIDEST = 0.95                       # a price can't fall further than to (almost) nothing
WORST_IN = 0.10                     # the "Worst" column looks this far each way, whatever the graph shows
WI_IV = ((-3, "IV −3 pts"), (0, "IV unchanged"), (5, "IV +5 pts"), (10, "IV +10 pts"))  # from: od web/risk.js:388
WI_SD = (-2, -1, 0, 1, 2)
ALL = "ALL"


def xs_pct(rng: float, n: int = N_POINTS) -> list[float]:
    """Moves as fractions, -rng..+rng (rng a fraction, e.g. 0.1)."""
    # from: od web/risk.js:530
    return [-rng + 2 * rng * i / (n - 1) for i in range(n)]


def axis(lo: float, hi: float, marks=()) -> list[float]:
    """Prices as fractions of the price now, for a graph that opens on -lo..+hi and can be zoomed out to at least half and one and a half
    times the price. Close together inside the view, wide apart outside it, with a point on every strike: that is where a line bends."""
    a, b = min(WIDEST, max(0.5, 2 * lo)), max(0.5, 2 * hi)
    even = lambda p, q, n: [p + (q - p) * i / (n - 1) for i in range(n)]  # noqa: E731
    pts = {round(x, 9) for x in (*even(-a, -lo, OUTSIDE), *even(-lo, hi, IN_VIEW), *even(hi, b, OUTSIDE), 0.0)}
    return sorted(pts | {round(m, 9) for m in marks if -a < m < b})


def frame(trades: list[dict], now: datetime) -> tuple[list[float], tuple[float, float]]:
    """(axis, (left, right)) that shows prepped trades on one underlying in full, all as fractions of the price now: every strike with
    room beside it, the breakevens at the first expiry, and what the price can do by then. (A breakeven far beyond both is left for zooming
    out: showing it would squeeze the rest.)"""
    lo = hi = 0.03
    ks = {lg["strike"] / t["spot"] - 1 for t in trades for lg in t["legs"]}
    room = max(0.15 * (max(ks) - min(ks)), 0.02)
    ends = [min(ks) - room, max(ks) + room]
    for t in trades:
        years = max((t["first_exp"].timestamp() - now.timestamp()) / YEAR_S, 1 / 365)
        em = min(EMS * sum(lg["vol"] for lg in t["legs"]) / len(t["legs"]) * math.sqrt(years), EM_CAP)
        ends += [-em, em]
        far = sorted({x / 50 for x in range(-30, 51)} | ks)      # -60% to +100% in steps of 2%: enough to find where it turns
        ys = [pnl_at(t, t["spot"] * (1 + x), t["first_exp"]) for x in far]
        for a, b, ya, yb in zip(far, far[1:], ys, ys[1:]):
            be = a - ya * (b - a) / (yb - ya) if (ya < 0) != (yb < 0) else None
            if be is not None and min(-2 * em, min(ks) - room) <= be <= max(2 * em, max(ks) + room):
                ends.append(be + math.copysign(0.02, be))
    lo, hi = max(lo, -min(ends)), max(hi, max(ends))
    lo, hi = min(max(lo, 0.35 * hi), 0.9), max(hi, 0.35 * lo)      # never all on one side: a diagonal days from its expiry still shows some upside
    return axis(lo, hi, {*ks, -WORST_IN * trades[0]["beta"], WORST_IN * trades[0]["beta"]}), (lo, hi)


def thin(levels: list[float], view: list[float] | None, strikes, n: int, outside: int = 8) -> list[int]:
    """Which points of a graph to send to the phone: n across the view, a few on each side of it, and every strike."""
    if not levels:
        return []
    lo, hi = view or (levels[0], levels[-1])
    a = next((i for i, x in enumerate(levels) if x >= lo - 1e-6), 0)
    b = next((i for i in range(len(levels) - 1, -1, -1) if levels[i] <= hi + 1e-6), len(levels) - 1)
    pick = lambda p, q, m: {round(p + (q - p) * i / (m - 1)) for i in range(m)}  # noqa: E731
    out = pick(a, b, n) | (pick(0, a, outside) if a else set()) | (pick(b, len(levels) - 1, outside) if b < len(levels) - 1 else set())
    return sorted(out | {min(range(len(levels)), key=lambda i: abs(levels[i] - k)) for k in strikes if levels[0] <= k <= levels[-1]})


def curves(t: dict, xs: list[float], now: datetime, days: float = 0, dv: float = 0.0) -> dict:
    """{today, dated, expiry}: P&L at each move for one prepped trade."""
    # from: od web/risk.js:96
    at = now + timedelta(days=days)
    exp, s, b = t["first_exp"], t["spot"], t["beta"]
    return {"today": [pnl_at(t, s * (1 + x * b), now, dv) for x in xs],
            "dated": [pnl_at(t, s * (1 + x * b), min(at, exp), dv) for x in xs],
            "expiry": [pnl_at(t, s * (1 + x * b), exp, dv) for x in xs]}


def steps(t: dict, xs: list[float], now: datetime, dv: float = 0.0, n: int = 5, within: float | None = None) -> list[dict]:
    """n curves from today to the first expiry, evenly spaced in whole days: T+0, ..., expiry."""
    exp, s, b = t["first_exp"], t["spot"], t["beta"]
    left = max((exp - now).total_seconds() / 86400, 0.0)
    days = sorted({round(left * i / (n - 1)) for i in range(n - 1)}) + [None]
    out = []
    for d in days:
        at = exp if d is None else min(now + timedelta(days=d), exp)
        ys = [pnl_at(t, s * (1 + x * b), at, dv) for x in xs]
        out.append({"label": "Expiry" if d is None else f"T+{d}", "days": round(left, 1) if d is None else d,
                    "ys": ys, "worst": _worst(ys, xs, within)})
    return out


def _worst(ys: list[float], xs: list[float], within: float | None = None) -> dict:
    i = min((k for k in range(len(ys)) if within is None or abs(xs[k]) <= within + 1e-9), key=lambda k: ys[k])
    return {"pnl": ys[i], "move": xs[i]}


def trade_graph(trade: dict, now: datetime, days: float = 0, dv: float = 0.0, rng: float | None = 0.1,
                n: int = N_POINTS, over: tuple | None = None, term: bool = False, follow: bool = False) -> dict:
    """C5: one trade's risk graph, Greeks and worst case (all model-priced).

    `rng` None: the whole trade, for a graph that can be zoomed. `view` is then the pair of prices it opens on and the curves run on
    well past it; `worst` still looks 10% each way. A number: the plain -rng..+rng. `over`: a `frame` shared with another graph.
    `term`: `dv` is in points of 30-day volatility and longer options move less, as in the stress test; else every leg moves by all of it. `follow`: an index
    trade's volatility also moves with the price, as measured (`volmove`), so a fall here costs what it does on the Stress test."""
    t = prep(trade, now)
    if not t["priced"]:
        return {"id": t.get("id"), "status": "missing", "why": t["unpriced_why"], "trade": _public(t, now)}
    return _draw(t, now, days, dv, rng, n, over, term, follow)


def _draw(t: dict, now: datetime, days: float, dv: float, rng: float | None, n: int, over: tuple | None, term: bool, follow: bool) -> dict:
    """`trade_graph` of a trade that is prepped and priced."""
    ties = follow and t["underlying"] in volmove.MEASURED
    if ties:
        t = {**t, "legs": follow_(t["legs"], t["underlying"], t["spot"])}
    if rng is None:
        at_, (lo, hi) = over or frame([t], now)
        xs, view, within = [x / t["beta"] for x in at_], [t["spot"] * (1 - lo), t["spot"] * (1 + hi)], WORST_IN
    else:
        xs, view, within = xs_pct(rng, n), None, None
    u, dv_ = ({**t, "legs": shifted(t["legs"], dv, now)}, 0.0) if term else (t, dv)
    c, st = curves(u, xs, now, days, dv_), steps(u, xs, now, dv_, within=within)
    if view:      # to the cent: twice the points should not mean twice the reading
        c, st = {k: [round(y, 2) for y in v] for k, v in c.items()}, [{**s, "ys": [round(y, 2) for y in s["ys"]]} for s in st]
        xs = [round(x, 8) for x in xs]
    return {"id": t.get("id"), "status": "ok", "model": True, "xs": xs, "spot": t["spot"], "steps": st, "follow": ties,
            "levels": [round(t["spot"] * (1 + x * t["beta"]), 4) for x in xs], **({"view": view} if view else {}), **c,
            "worst": {k: _worst(c[k], xs, within) for k in ("today", "dated", "expiry")},
            "at": min(now + timedelta(days=days), t["first_exp"]).isoformat(),
            **({"vol_shift": shift_by_expiry(t["legs"], dv, now)} if term and dv else {}),
            "greeks": greeks(u if term else t, now), "sd": spread(t["legs"], t["spot"], t["first_exp"], now), "trade": _public(t, now)}


def together(trades: list[dict], now: datetime, days: float = 0, dv: float = 0.0, follow: bool = False, each: bool = True) -> dict:
    """C29: several open trades on one ticker as one graph, as OptionNet Explorer combines them: at every price and date the sum of what each
    trade makes there. The curves end at the first expiry among them, since past it a guess about the expired options would be needed.
    A trade without a price is left out and named in `left_out`, never counted as zero. `parts`: each trade's share of it, over the same prices.

    All of them are looked at from one price, that of a trade on live prices if there is one: their marks can be read at different times. `dv` is in points of 30-day volatility."""
    if len({t.get("underlying") for t in trades}) > 1:
        raise ValueError("those trades are on different tickers")
    T = [prep(t, now) for t in trades]
    spot = next((t["spot"] for t in sorted(T, key=lambda t: t["basis"] != "live") if t["priced"]), None)
    T = [prep({**raw, "spot": spot}, now) if t["priced"] and t["spot"] != spot else t for raw, t in zip(trades, T)]
    left = [{"id": t.get("id"), "name": t.get("name"), "account": t.get("account"), "why": t["unpriced_why"]} for t in T if not t["priced"]]
    T = [t for t in T if t["priced"]]
    key = "together:" + ",".join(str(t.get("id")) for t in T)
    if not T:
        return {"id": key, "status": "missing", "why": "none of these trades has a price", "left_out": left, "parts": []}
    whole = _one(T, key)
    g = _draw(whole, now, days, dv, None, N_POINTS, None, True, follow)
    g["trade"]["legs"] = _net(g["trade"]["legs"])
    parts = []
    for t in T:
        gk = greeks({**t, "legs": shifted(t["legs"], dv, now)}, now)
        ends = {}
        if each:      # its own curve today and on the last date of the whole: they add up to it
            u = {**t, "legs": shifted(follow_(t["legs"], t["underlying"], spot) if g["follow"] else t["legs"], dv, now)}
            ends = {k: [round(pnl_at(u, x, at), 2) for x in g["levels"]] for k, at in (("today", now), ("expiry", whole["first_exp"]))}
        parts.append({"id": t.get("id"), "name": t.get("name"), "account": t.get("account"), "pnl_now": t["pnl_now"], "margin": t.get("margin"), "first_exp": t["first_exp"].isoformat(),
                      "greeks": {k: gk[k] for k in ("delta", "gamma", "theta", "vega", "wvega", "dollar_delta_1pct")}, **ends})
    return {**g, "ids": [str(t.get("id")) for t in T], "parts": parts, "left_out": left}


def mixed(trades: list[dict], now: datetime, days: float = 0, dv: float = 0.0, betas: dict | None = None, follow: bool = False, rng: float = 0.1) -> dict:
    """C31: open trades on any tickers as one graph. They share no price, so the axis is the S&P's move: each ticker moves `beta` times as far (`betas`, over the
    last year; RUT falls back to the usual figure, another one without a year of prices goes one for one and is named in `guessed`). The curves end at the first expiry among them. A trade without a price
    is left out and named, never counted as zero. `parts`: what each trade makes at every move today, so its share of a fall can be read off. `dv`: points of 30-day volatility."""
    T = [prep(t, now) for t in trades]
    left = [{"id": t.get("id"), "name": t.get("name"), "account": t.get("account"), "why": t["unpriced_why"]} for t in T if not t["priced"]]
    T = [t for t in T if t["priced"]]
    if not T:
        return {"status": "missing", "why": "none of these trades has a price", "left_out": left, "parts": []}
    known, xs, end = betas or {}, xs_pct(rng, 81), min(t["first_exp"] for t in T)
    set_ = lambda t: beta_for(t["underlying"], known)  # noqa: E731   the one rule of the hub (BUG-223: SH went up with the market here)
    beta = lambda t: known.get("RUT", t["beta"]) if t["underlying"] == "RUT" else b if (b := set_(t)) is not None else t["beta"]  # noqa: E731
    U = [{**t, "legs": shifted(follow_(t["legs"], t["underlying"], t["spot"]) if follow and t["underlying"] in volmove.MEASURED else t["legs"], dv, now)} for t in T]  # noqa: N806
    ys = lambda t, at: [round(pnl_at(t, max(t["spot"] * (1 + x * beta(t)), 0.01), at), 2) for x in xs]  # noqa: E731
    total = lambda at: [round(sum(v), 2) for v in zip(*(ys(t, at) for t in U))]  # noqa: E731
    left_days = max((end - now).total_seconds() / 86400, 0.0)
    marks = sorted({round(left_days * i / 4) for i in range(4)}) + [None]
    parts = []
    for t, u in zip(T, U):
        g = greeks({**t, "legs": shifted(t["legs"], dv, now)}, now)
        parts.append({"id": t.get("id"), "name": t.get("name"), "account": t.get("account"), "underlying": t["underlying"], "pnl_now": t["pnl_now"], "beta": beta(t),
                      "delta_1pct": g["dollar_delta_1pct"] * beta(t), "theta": g["theta"], "wvega": g["wvega"], "today": ys(u, now)})
    add = lambda k: sum(p[k] for p in parts)  # noqa: E731
    shown = sorted({d for d in marks if d is not None} | ({min(days, left_days)} if days else set()))
    return {"status": "ok", "model": True, "xs": [round(x, 6) for x in xs], "first_exp": end.isoformat(), "days_left": round(left_days, 1),
            "steps": [{"label": "Expiry" if d is None else f"T+{d}", "days": round(left_days, 1) if d is None else d, "ys": total(end if d is None else min(now + timedelta(days=d), end))} for d in marks],
            "dated": total(min(now + timedelta(days=days), end)), "pnl_now": add("pnl_now"), "delta_1pct": add("delta_1pct"), "theta": add("theta"), "wvega": add("wvega"),
            "greek_lines": _mixed_greeks(U, xs, shown, end, now, beta), "parts": parts, "left_out": left, "guessed": sorted({t["underlying"] for t in T if set_(t) is None})}


# what a Greek is per: a point of the ticker's price becomes 1% of the market, once for delta and its two cousins, twice for gamma
_PER_MOVE = {"delta": 1, "vanna": 1, "wvanna": 1, "charm": 1, "gamma": 2}


def _mixed_greeks(U: list[dict], xs: list[float], days: list[float], end: datetime, now: datetime, beta) -> list[dict]:  # noqa: N803
    """BUG-242: the Greeks of `mixed` at every move of the market, for each of `days`. Trades on different tickers can only be added up per 1% of the
    market, so delta is US$ for each 1% it moves and gamma how much that changes with the next 1%; theta, vega and the rest are as on one trade."""
    out = [{"days": d} for d in days]
    for t in U:
        b, left = beta(t), max((end - now).total_seconds() / 86400, 0.0)
        got = greeklines.lines(t["legs"], [max(t["spot"] * (1 + x * b), 0.01) for x in xs], t["spot"], [min(d, left) for d in days], now)
        for row, one in zip(out, got):
            for k, ys in one.items():
                if k != "days":
                    f, was = (t["spot"] * b / 100) ** _PER_MOVE.get(k, 0), row.get(k)
                    row[k] = [y * f + (was[i] if was else 0.0) for i, y in enumerate(ys)]
    return [{k: v if k == "days" else [float(f"{y:.5g}") for y in v] for k, v in row.items()} for row in out]


def _one(T: list[dict], key: str) -> dict:  # noqa: N803
    """Prepped trades on one ticker at one price as a single one. What isn't known for every one of them isn't known for the sum."""
    add = lambda k: sum(t[k] for t in T) if all(ok(t.get(k)) for t in T) else None  # noqa: E731
    pct = lambda x, m: 100 * x / m if ok(x) and ok(m) and m else None  # noqa: E731
    accts, kinds, worst_first = _accounts(T), {t.get("strategy") for t in T}, ("partial", "full", "snapshot", "live")
    m, pnl, chg = add("margin"), add("pnl_now"), add("day_chg")
    return {"id": key, "name": f"{len(T)} {T[0]['underlying']} trades" if len(T) > 1 else T[0].get("name"), "account": " + ".join(accts), "underlying": T[0]["underlying"],
            "strategy": kinds.pop() if len(kinds) == 1 else None, "spot": T[0]["spot"], "beta": T[0]["beta"], "priced": True, "legs": [lg for t in T for lg in t["legs"]],
            "model0": add("model0"), "at0": T[0]["at0"], "pnl_now": pnl, "one_pnl": add("one_pnl"), "margin": m, "total_pct": pct(pnl, m), "day_chg": chg, "day_pct": pct(chg, m),
            "first_exp": min(t["first_exp"] for t in T), "last_exp": max(t["last_exp"] for t in T), "marked": all(t["marked"] for t in T),
            "basis": next(b for b in worst_first if any(t["basis"] == b for t in T)), "unquoted": [x for t in T for x in t["unquoted"]], "quotes": sorted({q for t in T for q in t["quotes"]})}


def _net(legs: list[dict]) -> list[dict]:
    """The same contract in two trades as one line, for the list of options and the strikes on the graph. One that nets to nothing is gone, unless all do."""
    out: dict[tuple, dict] = {}
    for lg in legs:
        k = (lg["exp_at"], lg["strike"], lg["right"], lg["root"], lg["vol"])
        if k in out:
            had = out[k]
            out[k] = {**had, "qty": had["qty"] + lg["qty"], "open_price": had["open_price"] if had["open_price"] == lg["open_price"] else None}
        else:
            out[k] = dict(lg)
    rows = sorted(out.values(), key=lambda x: (x["exp_at"], x["strike"], x["right"]))
    return [x for x in rows if x["qty"]] or rows


def _public(t: dict, now: datetime) -> dict:
    keep = ("id", "name", "account", "underlying", "strategy", "spot", "margin", "one_pnl", "pnl_now", "basis",
            "marked", "unquoted", "quotes", "total_pct", "day_chg", "day_pct", "entered", "dit_now", "per_day", "entry_dte", "beta")
    out = {k: t.get(k) for k in keep}
    out["first_exp"] = t["first_exp"].isoformat() if t.get("first_exp") else None
    out["legs"] = [{k: lg.get(k) for k in ("qty", "strike", "right", "expiry", "root", "am_settled", "open_price", "mid",
                                           "vol", "iv_src")} | {"exp_at": lg["exp_at"].isoformat(),
                                                                "price_src": (lg.get("mark") or {}).get("src")}
                   for lg in t["legs"]]
    return out


def _accounts(trades: list[dict]) -> list[str]:
    return sorted({t["account"] for t in trades})


def book_move(trades: list[dict], now: datetime, days: float = 0, dv: float = 0.0, rng: float = 0.1,
              account: str | None = None, rut_beta: float | None = None, n: int = N_POINTS, term: bool = False, follow: bool = False) -> dict:
    """C6: the whole book (and each account) against % market moves, today and on the chosen date. `term`, `follow`: see `trade_graph`."""
    # from: od web/risk.js:528-545 (render: book graph) and :548-556 (strip)
    T, skipped = _book(trades, now, account, rut_beta)
    if follow:
        T = [{**t, "legs": follow_(t["legs"], t["underlying"], t["spot"])} for t in T]
    xs = xs_pct(rng, n)
    per = {}
    for a in _accounts(T):
        cs = [curves({**t, "legs": shifted(t["legs"], dv, now)} if term else t, xs, now, days, 0.0 if term else dv) for t in T if t["account"] == a]
        per[a] = {k: [sum(c[k][i] for c in cs) for i in range(len(xs))] for k in ("today", "dated")}
    total = {k: [sum(per[a][k][i] for a in per) for i in range(len(xs))] for k in ("today", "dated")}
    G = [greeks({**t, "legs": shifted(t["legs"], dv, now)} if term else t, now) for t in T]
    worst_i = min(range(len(xs)), key=lambda i: total["dated"][i]) if T else None
    return {"status": "ok" if T else "missing", "model": True, "xs": xs, "account": account or ALL,
            "total": total, "accounts": per, "n_trades": len(T),
            "unmarked": sum(1 for t in T if not t["marked"]),
            "greeks_guessed": sum(1 for t in T if any(lg["iv_src"] != "TWS" for lg in t["legs"])),      # their Greeks rest on a stand-in volatility
            "pnl_now": sum(t["pnl_now"] for t in T),
            # unknown for any trade = unknown for the book (never counted as 0); `day_chg_missing` says how many
            "day_chg": sum(t["day_chg"] for t in T) if T and all(ok(t["day_chg"]) for t in T) else None,
            "day_chg_missing": sum(1 for t in T if not ok(t["day_chg"])),
            "delta_1pct": sum(g["dollar_delta_1pct"] * t["beta"] for g, t in zip(G, T)),
            "theta": sum(g["theta"] for g in G), "vega": sum(g["vega"] for g in G), "wvega": sum(g["wvega"] for g in G), "vega_by_expiry": _by_expiry(G),
            "worst": {"pnl": total["dated"][worst_i], "move": xs[worst_i]} if T else None,
            "skipped": skipped}


def _by_expiry(G: list[dict]) -> list[dict]:  # noqa: N803
    """Every trade's vega per expiry, added up by date: raw, and weighted to 30 days. An AM and a PM expiry of one day are one date."""
    out: dict[str, dict] = {}
    for r in (x for g in G for x in g["by_expiry"]):
        o = out.setdefault(r["expiry"], {**r, "vega": 0.0, "wvega": 0.0})
        o["vega"], o["wvega"] = o["vega"] + r["vega"], o["wvega"] + r["wvega"]
    return [out[k] for k in sorted(out)]


def _book(trades: list[dict], now: datetime, account: str | None = None,
          rut_beta: float | None = None) -> tuple[list[dict], list]:
    """Prepped trades for one account (or ALL), and the ids left out for want of a spot or legs."""
    out, skipped = [], []
    for raw in trades:
        if account not in (None, ALL) and raw.get("account") != account:
            continue
        t = prep(raw if rut_beta is None or raw.get("underlying") != "RUT" else {**raw, "beta": rut_beta}, now)
        (out if t["priced"] else skipped).append(t if t["priced"] else f"{t.get('id')} ({t['unpriced_why']})")
    return out, skipped


def what_if(trades: list[dict], now: datetime, vix: float | None, spx: float | None, horizon_days: float = 1,
            margins: dict | None = None, account: str | None = None, rut_beta: float | None = None) -> dict:
    """C6 book what-if: ±1-2σ SPX moves (σ from the VIX over the horizon) by IV shift, and per account
    the worst cell against NAV and excess liquidity. `margins`: {alias: {nav, excess, available, rate, currency}}."""
    # from: od web/risk.js:390 (whatIf)
    T, skipped = _book(trades, now, account, rut_beta)
    if not ok(vix) or not ok(spx) or not T:
        return {"status": "missing", "why": "no VIX or SPX close to size the moves from, or no open trades"}
    sd = vix / 100 * math.sqrt(horizon_days / 365)
    at = now + horizon_days * DAY

    def chg(tt, x, dvv):
        return sum(value(t, t["spot"] * (1 + x * t["beta"]), min(at, t["first_exp"]), dvv) - t["model0"] for t in tt)

    def grid(tt):
        return [[chg(tt, k * sd, pts / 100) for k in WI_SD] for pts, _ in WI_IV]

    G = {id(t): greeks(t, now) for t in T}
    rows = []
    for a in _accounts(T):
        tt = [t for t in T if t["account"] == a]
        m = (margins or {}).get(a) or {}
        worst = min(min(r) for r in grid(tt))
        cur = (m.get("currency") or "USD").upper()
        # account currency per US$: 1 for a USD account; otherwise IBKR's rate or missing (never assumed parity)
        rate = 1.0 if cur == "USD" else (m["rate"] if ok(m.get("rate")) and m["rate"] > 0 else None)
        nav = m.get("nav") if ok(m.get("nav")) and m["nav"] > 0 else None
        rows.append({"account": a,
                     "spx_delta": sum(G[id(t)]["dollar_delta_1pct"] * t["beta"] for t in tt) / (0.01 * spx),
                     "worst": worst, "nav_pct": 100 * worst * rate / nav if nav and rate else None,
                     "excess": m.get("excess"), "available": m.get("available"), "currency": cur,
                     "excess_after": m["excess"] + worst * rate if ok(m.get("excess")) and rate else None,
                     "rate_missing": rate is None,
                     # trades of this account left out for want of a price: its row covers only the rest
                     "unpriced": sum(1 for x in trades if x.get("account") == a) - len(tt)})
    # the grid covers only priced trades: `partial` names the ones left out, so it is never read as the whole book
    return {"status": "ok", "model": True, "partial": skipped, "sd_pct": 100 * sd, "horizon_days": horizon_days, "vix": vix, "spx": spx,
            "sds": list(WI_SD), "spx_levels": [spx * (1 + k * sd) for k in WI_SD],
            "ivs": [{"pts": p, "label": lab} for p, lab in WI_IV], "grid": grid(T), "accounts": rows}
