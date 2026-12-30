"""Risk tab API, trades and what-ifs (C3: C5-C10). Read-only except plans and limits (POST + token).

Nothing here talks to TWS or an order path; every figure is model-priced from `risk.inputs`.
The file is `risk_trades.py`, not `risk.py`, so C2 (Risk book + P&L) can own its own router.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from trading_hub import state
from trading_hub.core import security
from trading_hub.risk import badday, budget, capital, exposure, feed, gap, graph, greeklines, hedgefind, inputs, ivratio, limits, outcomes, plans, stress
from trading_hub.risk.model import ok

router = APIRouter(prefix="/api/risk", tags=["risk"])


def _now(data: dict | None = None) -> datetime:
    """Pricing time. A demo snapshot is priced at its own as_of (its marks are from then), so a synthetic
    book stays meaningful whatever the clock says; live inputs are priced now."""
    if data and data.get("demo") and data.get("as_of"):
        return datetime.fromisoformat(data["as_of"])
    return datetime.now(timezone.utc)


def _inputs() -> tuple[object, dict | None]:
    st = state.get()
    try:
        return st, inputs.current(st)
    except (OSError, ValueError) as exc:
        raise HTTPException(500, f"risk inputs unreadable: {exc}") from exc


def _meta(st, data: dict | None) -> dict:
    return {"freshness": st.fresh.status("risk_marks"), "as_of": (data or {}).get("as_of"),
            "source": (data or {}).get("source"), "demo": bool((data or {}).get("demo")), "model": True,
            # live feed coverage: ONE legs with no IBKR mark, ONE accounts with no alias (left out)
            "unmatched_legs": (data or {}).get("unmatched_legs") or 0,
            "unmapped_one_accounts": (data or {}).get("unmapped_one_accounts") or [],
            # trades whose ONE name names no strategy card: no card plan, not in the A14 rule check
            "unclassified_trades": (data or {}).get("unclassified_trades") or 0}


def _missing(st) -> dict:
    return {"status": "missing", "why": "no option marks yet: the Risk inputs have not been read", **_meta(st, None)}


def _live(st, data: dict, ids) -> tuple[datetime, list[dict], dict]:
    """(now, the open trades with those in `ids` on live prices, {live, live_at} of them): C30, for the graph on screen."""
    from trading_hub.live import book
    now = _now(data)
    return (now, *book.trades(data, st.extras.get("live") if ids else None, ids, now))


def _account(a: str | None) -> str | None:
    return None if not a or a.upper() == graph.ALL else a


@router.get("/trades")
def get_trades(days: float = Query(0, ge=0, le=400), dv: float = Query(0, ge=-30, le=60),
               rng: float | None = Query(None, gt=0, le=50, alias="range"), account: str | None = None, follow: bool = True) -> dict:
    """C5: every open trade's risk graph (T+0, T+days, first expiry) and Greeks. dv in points of 30-day volatility (longer options move less); range in %, or the whole trade."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    now, a = _now(data), _account(account)
    rows = [graph.trade_graph(t, now, days, dv / 100, rng and rng / 100, term=True, follow=follow) for t in data["trades"] if not a or t["account"] == a]
    return {"status": "ok", "trades": rows, **_meta(st, data)}


@router.get("/together")
def get_together(ids: str = Query(min_length=1, max_length=4000), days: float = Query(0, ge=0, le=400), dv: float = Query(0, ge=-30, le=60), follow: bool = True, live: bool = False) -> dict:
    """C29: the open trades with these ids (a comma between them, one ticker) as one risk graph, and what each adds."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    want = list(dict.fromkeys(x for x in ids.split(",") if x))
    now, trades, stamp = _live(st, data, want if live else [])
    have = {str(t.get("id")): t for t in trades}
    gone = [{"id": i, "name": None, "account": None, "why": "it is no longer open"} for i in want if i not in have]
    rows = [have[i] for i in want if i in have]
    if not rows:
        raise HTTPException(404, "none of those trades is open")
    try:
        got = graph.together(rows, now, days, dv / 100, follow)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {**got, "left_out": [*got["left_out"], *gone], **_meta(st, data), **stamp, "status": got["status"]}


@router.get("/mixed")
def get_mixed(ids: str = Query(min_length=1, max_length=4000), days: float = Query(0, ge=0, le=400), dv: float = Query(0, ge=-30, le=60), follow: bool = True, live: bool = False) -> dict:
    """C31: the open trades with these ids (a comma between them, any tickers) as one graph over the market's move, and what each adds."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    want = list(dict.fromkeys(x for x in ids.split(",") if x))
    now, trades, stamp = _live(st, data, want if live else [])
    have = {str(t.get("id")): t for t in trades}
    rows = [have[i] for i in want if i in have]
    if not rows:
        raise HTTPException(404, "none of those trades is open")
    got = graph.mixed(rows, now, days, dv / 100, _betas(st, data), follow)
    gone = [{"id": i, "name": None, "account": None, "why": "it is no longer open"} for i in want if i not in have]
    return {**got, "left_out": [*got["left_out"], *gone], **_meta(st, data), **stamp, "status": got["status"]}


@router.get("/together/all")
def get_together_all() -> dict:
    """C29 for the phone, which only looks: every ticker with two or more open trades as one graph, over all accounts and in each account that holds two or more of them."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    now, by = _now(data), {}
    for t in data["trades"]:
        by.setdefault((t["underlying"], graph.ALL), []).append(t)
        by.setdefault((t["underlying"], t["account"]), []).append(t)
    groups = [{"ticker": u, "for": a, **graph.together(ts, now, follow=True, each=False)} for (u, a), ts in sorted(by.items())
              if len(ts) > 1 and (a == graph.ALL or len(ts) < len(by[(u, graph.ALL)]))]      # an account that holds them all is the same picture as ALL
    return {"status": "ok", "groups": groups, **_meta(st, data)}


@router.post("/greek-lines", dependencies=[Depends(security.require_token)])
def post_greek_lines(body: dict = Body(...)) -> dict:
    """C18: {legs: [{qty, strike, right, exp_at, vol}], levels, spot, days} of a graph on screen to its Greeks at every price. Keeps nothing."""
    try:
        legs = [{"qty": float(x["qty"]), "strike": float(x["strike"]), "right": str(x["right"]), "vol": float(x["vol"]), "exp_at": datetime.fromisoformat(x["exp_at"]), **({"from": float(body["spot"])} if body.get("follow") is True else {})} for x in body["legs"]]
        levels, days, spot = [float(x) for x in body["levels"]], [float(x) for x in body["days"]], float(body["spot"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, "that graph has no option prices to work from") from exc
    numbers = [*levels, *days, spot, *(x[k] for x in legs for k in ("qty", "strike", "vol"))]
    if not legs or len(legs) > 200 or not 2 <= len(levels) <= 600 or not 1 <= len(days) <= 8 or not all(ok(x) for x in numbers) or spot <= 0 or any(x["strike"] <= 0 or x["right"] not in ("C", "P") or x["exp_at"].tzinfo is None for x in legs):
        raise HTTPException(422, "that graph has no option prices to work from")
    return {"status": "ok", "lines": greeklines.lines(legs, levels, spot, [min(max(d, 0), 1500) for d in days], _now(_inputs()[1]))}


@router.get("/trades/{trade_id}")
def get_trade(trade_id: str, days: float = Query(0, ge=0, le=400), dv: float = Query(0, ge=-30, le=60),
              rng: float | None = Query(None, gt=0, le=50, alias="range"), follow: bool = True, live: bool = False) -> dict:
    st, data = _inputs()
    if not data:
        return _missing(st)
    now, trades, stamp = _live(st, data, [trade_id] if live else [])
    t = next((t for t in trades if str(t.get("id")) == trade_id), None)
    if t is None:
        raise HTTPException(404, "no open trade with that id")
    return {**graph.trade_graph(t, now, days, dv / 100, rng and rng / 100, term=True, follow=follow), **_meta(st, data), **stamp}


@router.get("/ivratio")
def get_ivratio(account: str | None = None, id: str | None = None) -> dict:
    """8 Dec: front/back IV ratio for each held time spread, since entry (recorded SPX/RUT surfaces) and now (leg marks)."""
    from trading_hub.api.market import store as mstore
    from trading_hub.core import clock
    st, data = _inputs()
    if not data:
        return _missing(st)
    rows = ivratio.all_trades(data, mstore(), _account(account), clock.now_et(_now(data)).date().isoformat())
    if id is not None:
        rows = [r for r in rows if str(r.get("id")) == id]
    return {"status": "ok", "trades": rows, "flat": ivratio.FLAT, **_meta(st, data)}


@router.get("/book")
def get_book(days: float = Query(0, ge=0, le=400), dv: float = Query(0, ge=-30, le=60),
             rng: float = Query(10, gt=0, le=50, alias="range"), account: str | None = None,
             beta: float | None = Query(None, gt=0, le=5), horizon: float = Query(1, gt=0, le=90), follow: bool = True) -> dict:
    """C6: book vs % move (per account and ALL) and the σ what-if grid over `horizon` days."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    now, a = _now(data), _account(account)
    return {**graph.book_move(data["trades"], now, days, dv / 100, rng / 100, a, beta, term=True, follow=follow),
            "what_if": graph.what_if(data["trades"], now, data.get("vix"), data.get("spx"), horizon,
                                     data.get("margins"), a, beta), **_meta(st, data)}


@router.get("/gap")
def get_gap(beta: float = Query(gap.RUT_BETA, gt=0, le=5)) -> dict:
    """C7: gap what-if at the next open, per account, both IV modes, plus the ±2σ overnight figure."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    now = _now(data)
    return {"status": "ok", "futures_why": data.get("futures_why"),
            **gap.gap_grid(data["trades"], now, data.get("futures"), beta, data.get("smiles")),  # "missing" wins
            "overnight": gap.overnight_risk(data["trades"], data.get("vix"), now, beta, data.get("smiles")), **_meta(st, data)}


def _links(st, data: dict, also: str | None = None) -> dict[str, tuple[float, float]]:
    """{stock: (its beta to SPX, its correlation with it) over the last year}, from the daily closes the hub has. Read once per day.
    `also`: a ticker he doesn't hold yet."""
    from trading_hub.core import clock
    from trading_hub.review import service as RS  # noqa: N812
    from trading_hub.review import store as review_store
    from trading_hub.story.service import _live_closes
    day, names = clock.us_date().isoformat(), {t["underlying"] for part in stress.whole(data) for t in part} | ({also} if also else set()) - {"SPX", "SPY", "XSP"}
    kept = st.extras.get("stress_betas")
    if not kept or kept[0] != day:
        kept = st.extras["stress_betas"] = (day, {})
    new = names - set(kept[1])
    if new:
        db = review_store.from_state(st)
        spx, read = {str(d)[:10]: float(v) for d, v in RS.series_from(db)("SPX").items()}, _live_closes(st, db)
        kept[1].update({u: stress.link_of(read(u), spx) for u in new})
    return {u: b for u, b in kept[1].items() if b is not None}


def _betas(st, data: dict) -> dict[str, float]:
    return {u: b for u, (b, _corr) in _links(st, data).items()}


@router.get("/stress")
def get_stress(days: int = Query(0, ge=0, le=60)) -> dict:
    """C13: every open trade at each market move and volatility change, `days` from now, so the page can add up any account."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    trades, held = stress.whole(data)
    return {**stress.grid(trades, _now(data), _betas(st, data), data.get("margins"), held, data.get("held_out"), days), **_meta(st, data)}


@router.get("/exposure")
def get_exposure() -> dict:
    """C19: how long or short every holding is as the S&P moves, what one unit of each hedge does, and the hedge triggers."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    return {**exposure.build(data, _now(data), _links(st, data), feed.smile_day(st, "SPX")), "triggers": exposure.lights(st, _now(data)), "level": exposure.level_of(st), **_meta(st, data)}


@router.post("/exposure/level", dependencies=[Depends(security.require_token)])
def post_exposure_level(body: dict = Body(...)) -> dict:
    """His own line for "too long": times net value, at SPX 5% lower. Null goes back to the hub's."""
    v = body.get("value")
    if v is not None and (not ok(v) or not 0.1 <= v <= 10):
        raise HTTPException(422, "Type a number from 0.1 to 10")
    return {"status": "ok", "level": exposure.level_of(state.get(), v, save=True)}


@router.get("/stress/past")
def get_stress_past(span: str = Query("day", pattern="^(day|week)$"), account: str | None = None) -> dict:
    """C13: every past market day (or week) since the VIX began, replayed on today's trades."""
    from trading_hub.review import service as RS  # noqa: N812
    from trading_hub.review import store as review_store
    st, data = _inputs()
    if not data:
        return _missing(st)
    series = RS.series_from(review_store.from_state(st))
    spx, vix, rut = ({str(d)[:10]: float(v) for d, v in series(s).items() if v == v} for s in ("SPX", "VIX", "RUT"))
    trades, held = stress.whole(data)
    return {**stress.past(trades, _now(data), spx, vix, rut, _betas(st, data), _account(account), span, data.get("margins"), held, data.get("held_out")), **_meta(st, data)}


def _history(st) -> list[dict[str, float]]:
    """Every daily close the hub has of SPX, VIX and RUT."""
    from trading_hub.review import service as RS  # noqa: N812
    from trading_hub.review import store as review_store
    series = RS.series_from(review_store.from_state(st))
    return [{str(d)[:10]: float(v) for d, v in series(s).items() if v == v} for s in ("SPX", "VIX", "RUT")]


@router.get("/outcomes")
def get_outcomes(span: str = Query("week", pattern="^(day|week|month)$")) -> dict:
    """C22: the spread of results of the whole book over a day, a week or a month, and what each holding does to the bad end."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    return {**outcomes.build(data, _now(data), *_history(st), _betas(st, data), span), **_meta(st, data)}


@router.get("/hedges")
def get_hedges(span: str = Query("month", pattern="^(day|week|month)$")) -> dict:
    """C23: puts, put spreads and futures tried on those same cases, at every size: what each costs a day and how much smaller the bad end gets."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    return {**hedgefind.build(data, _now(data), *_history(st), _betas(st, data), span, feed.smile_day(st, "SPX")), **_meta(st, data)}


@router.get("/plans")
def get_plans() -> dict:
    """C8: plan per open trade (card defaults with your saved values on top), most urgent first."""
    st, data = _inputs()
    store = plans.PlanStore(st.con, st.lock)
    if not data:
        return {**_missing(st), "saved": store.all()}
    return {"status": "ok", "plans": plans.plans(data["trades"], _now(data), store.all(), data.get("stats")),
            "unpriced": plans.unpriced(data["trades"], _now(data)),
            "cards": plans.CARDS, "rule": plans.RULE, "saved": store.all(), **_meta(st, data)}


@router.post("/plans/{key}", dependencies=[Depends(security.require_token)])
def post_plan(key: str, values: dict = Body(...)) -> dict:
    """Save your plan values for one trade (fields left out keep their value; null = back to the card)."""
    res = plans.PlanStore(state.get().con, state.get().lock).save(key, values)
    if "error" in res:
        raise HTTPException(400, res["error"])
    return {"status": "ok", "saved": res}


@router.post("/plans/{key}/delete", dependencies=[Depends(security.require_token)])
def delete_plan(key: str) -> dict:
    return {"status": "ok", "deleted": plans.PlanStore(state.get().con, state.get().lock).delete(key)}


@router.get("/capital")
def get_capital(account: str | None = None) -> dict:
    """C9: capital use by entry DTE, account, ticker, strategy and expiry, and the slow list."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    return {**capital.capital_use(data["trades"], _now(data), data.get("stats"), _account(account)), **_meta(st, data)}


def _limits_store(st) -> limits.Limits:
    return limits.Limits(st.con, st.lock, st.settings)


@router.get("/limits")
def get_limits() -> dict:
    """C10: limits in force (with pending changes and log), the ones he is trying out, each account checked against the ones
    in force, and what every open trade adds to each (`each`), so the page can answer a typed value at once."""
    st, data = _inputs()
    lm = _limits_store(st)
    now = _now()
    cfg = lm.current(now)
    if not data:
        return {**_missing(st), "config": cfg}
    trades = inputs.everything(data)
    # a move from here needs no history: a trade whose closed part has no known result still counts at what is left of it
    grid = gap.gap_grid([stress.as_held(t) if t.get("changed") else t for t in trades], _now(data), data.get("futures"), gap.RUT_BETA, data.get("smiles"))
    saved = plans.PlanStore(st.con, st.lock).all()
    each = badday.rows(trades, _now(data), data.get("smiles"), cfg["move"], limits.value_for(cfg["values"], "bad:A14"), saved)
    spent, _free = budget.rows(data, limits.value_for(cfg["values"], "bad:A14"), saved)
    from trading_hub.api.stage import waiting_bad
    return {"status": "ok", "config": cfg, "each": each, "budget": spent, "waiting": waiting_bad(st, data, sorted(limits.navs_usd(data.get("margins")))), "left_out": budget.left_out(data),
            "accounts": limits.evaluate(trades, data.get("margins"), grid, cfg["values"], cfg["move"], data.get("behind"), each, spent), **_meta(st, data)}


@router.get("/budget")
def get_budget() -> dict:
    """C24: what every holding of every strategy loses when it goes badly, added up per account against one line."""
    st, data = _inputs()
    if not data:
        return _missing(st)
    from trading_hub.api.stage import waiting_bad
    lm, navs = _limits_store(st), limits.navs_usd(data.get("margins"))
    return {**budget.build(data, lm.current(_now())["values"], lm.trial_values(_now()), navs, plans.PlanStore(st.con, st.lock).all()), "waiting": waiting_bad(st, data, sorted(navs)), **_meta(st, data)}


@router.post("/limits/trial", dependencies=[Depends(security.require_token)])
def post_trial(body: dict = Body(...)) -> dict:
    """Remember the limits he is trying: {"values": {"trade": 3, "stress@MGN": 8, "cap:A14": null}}; empty clears them.
    They judge nothing but the Limits page and one line beside Send to Stage."""
    return _saved(_limits_store(state.get()).set_trial(_typed(body)))


@router.post("/limits/keep", dependencies=[Depends(security.require_token)])
def post_keep(body: dict = Body(...)) -> dict:
    """Put all the values he tried in force, or none of them. Tighter now, looser or removed from the next US session."""
    return _saved(_limits_store(state.get()).keep(_typed(body)))


def _typed(body: dict) -> dict:
    v = body.get("values")
    if v is not None and not isinstance(v, dict):
        raise HTTPException(400, "values must be {limit: number or null}")
    return v or {}


def _saved(res: dict) -> dict:
    if "error" in res:
        raise HTTPException(400, res["error"])
    return {"status": "ok", "config": res}


@router.post("/limits", dependencies=[Depends(security.require_token)])
def post_limit(body: dict = Body(...)) -> dict:
    """Set one limit: {"key": "stress", "value": 12.5} (value null removes it). Tighter applies now,
    looser or removed from the next US session."""
    st = state.get()
    res = _limits_store(st).save(body.get("key"), body.get("value"))
    if "error" in res:
        raise HTTPException(400, res["error"])
    return {"status": "ok", "config": res}
