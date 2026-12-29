"""The modeler (24 Dec 2026): any ticker, its options from TWS, up to four trades side by side, and an open trade with changes on top.

Read-only: it reads prices and works out figures. The chosen trade goes to Stage like every other one, through /api/stage, which looks
the prices up again in what was read here (ticket_prices).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException

from trading_hub import state, tickets
from trading_hub.api import manage as MG  # noqa: N812
from trading_hub.api import stage as ST  # noqa: N812
from trading_hub.core import calendar, clock, respcache, security
from trading_hub.modeler import chain as C
from trading_hub.modeler import figures as F
from trading_hub.modeler import finder
from trading_hub.modeler import look as L
from trading_hub.modeler import repairs as R
from trading_hub.modeler import shapes as S
from trading_hub.risk import model as M  # noqa: N812
from trading_hub.stocks import roll
from trading_hub.stocks import service as SV  # noqa: N812

router = APIRouter(prefix="/api/modeler", tags=["modeler"])
log = logging.getLogger(__name__)
TICKER = re.compile(r"^[A-Z][A-Z0-9]{0,5}(\.[A-Z])?$")
READ_S = 45
KEEP = 12              # tickers kept in memory, the newest ones
MAX_SCENARIOS, MAX_LEGS = 4, 8
VERDICT_S = 60         # the verdict and the limits of one trade are kept this long: a slider must not work them out again
_locks: dict[str, asyncio.Lock] = {}
_verdicts: dict[tuple, tuple[float, dict]] = {}


def _book(st) -> dict:
    return MG._data(st) or {}


def _now(book: dict) -> datetime:
    return MG._now(book) if book else clock.now_et()


def _chains(st) -> dict:
    return st.extras.setdefault("stocks", {}).setdefault("models", {})


def _ticker(x) -> str:
    t = C.norm(x)
    if not TICKER.match(t):
        raise HTTPException(422, "Type a ticker, such as AAPL, SPY, SPX or RUT")
    return t


def _demo_spot(book: dict, t: str) -> tuple[float, float]:
    held = next((x for x in book.get("trades") or [] if C.norm(x.get("underlying")) == t and x.get("spot")), None)
    return (held["spot"], MG._iv(held)) if held else (book.get("spx") or 6000.0, 0.16) if t == "SPX" else ((book.get("spx") or 6000.0) / 10, 0.16) if t == "SPY" else (100.0, 0.30)


async def _open(st, book: dict, t: str, S_: dict, now: datetime) -> dict:
    """A first reading: TWS, else Yahoo with the reason TWS didn't do it."""
    from trading_hub.stocks import data as D  # noqa: N812
    if book.get("demo"):
        return C.open_demo(t, *_demo_spot(book, t), now)
    why = "TWS is not connected"
    if D.reader_from_state(st, asyncio.get_running_loop()) is not None:
        try:
            return await asyncio.wait_for(C.open_tws(st.tws, t, S_, now), READ_S)
        except Exception as exc:  # noqa: BLE001 - Yahoo is asked next, and the screen says why
            log.warning("modeler: %s from TWS failed", t, exc_info=True)
            why = "TWS did not answer in time" if isinstance(exc, asyncio.TimeoutError) else f"TWS: {exc}"
    try:
        return {**await asyncio.to_thread(C.open_yahoo, t, now), "why_not_tws": why}
    except Exception as exc:  # noqa: BLE001 - both failed: the page says so instead of an empty screen
        log.warning("modeler: %s from Yahoo failed", t, exc_info=True)
        raise HTTPException(502, f"No options found for {t}. {why}. Yahoo: {exc if isinstance(exc, LookupError) else type(exc).__name__}") from exc


async def _add(st, chain: dict, wants: list[tuple], strips: list[str], S_: dict, now: datetime) -> None:
    """Read contracts and whole strips into the chain, from the place it came from."""
    strips = [e for e in strips if e in chain["listed"]]
    if chain["source"] == "yahoo":
        es = sorted({*strips, *(e for e, *_ in wants if e in chain["listed"])})
        if es:
            await asyncio.to_thread(C.add_yahoo, chain, es, S_, now)
        for w in wants:
            chain["quotes"].setdefault(w, C._stamp(C._none(), "", now))
    ask = list(dict.fromkeys([*wants, *(w for e in strips for w in C.wants_of(chain, e, now))]))
    if chain["source"] == "demo":
        C.add_demo(chain, ask, S_, now)
    elif chain["source"] == "tws" and ask:
        try:
            await asyncio.wait_for(C.add_tws(st.tws, chain, ask, S_, now), READ_S)
        except Exception as exc:  # noqa: BLE001
            log.warning("modeler: more %s strikes from TWS failed", chain["ticker"], exc_info=True)
            raise HTTPException(502, "TWS did not answer in time: try again" if isinstance(exc, asyncio.TimeoutError) else f"TWS: {exc}") from exc
    for e in strips:
        chain["strips"][e] = sorted({w[1] for w in C.wants_of(chain, e, now)})


async def _chain(st, book: dict, t: str, now: datetime, fresh: bool = False) -> dict:
    """The kept reading of this ticker, or a new one: asked for, none yet, TWS back after Yahoo, or from before the last close."""
    from trading_hub.stocks import data as D  # noqa: N812
    box, S_ = _chains(st), SV.settings_for(st.settings)
    ch = box.get(t)
    tws = D.reader_from_state(st, asyncio.get_running_loop()) is not None
    if ch is None or fresh or (ch["source"] == "demo") != bool(book.get("demo")) or (ch["source"] == "yahoo" and tws) or (
            ch["source"] != "demo" and clock.chain_age(ch["fetched_at"], now)["stale"]):
        ch = await _open(st, book, t, S_, now)
        box.pop(t, None)
        box[t] = ch
        for old in list(box)[:-KEEP]:
            box.pop(old)
        await _add(st, ch, [], [C.near(ch["listed"], d, clock.us_date(now)) for d in C.OPEN_AT["index" if C.is_index(t) else "stock"]], S_, now)
    return ch


def _legs(raw) -> list[dict]:
    out = []
    for x in raw or []:
        try:
            q, k = int(x["qty"]), C.key(date.fromisoformat(str(x["expiry"])).isoformat(), x["strike"], x["right"])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(422, f"bad leg: {x!r}") from exc
        if q == 0 or abs(q) > tickets.MAX_LOTS or k[1] <= 0 or k[2] not in ("C", "P"):
            raise HTTPException(422, f"bad leg: {x!r}")
        out.append({"qty": q, "expiry": k[0], "strike": k[1], "right": k[2]})
    if len(out) > MAX_LEGS:
        raise HTTPException(422, f"at most {MAX_LEGS} legs")
    return F.net(out)


def _head(st, chain: dict, now: datetime) -> dict:
    """What the page knows about the ticker itself."""
    today = clock.us_date(now)
    ev = MG._events(st, chain["ticker"].replace(".", "-"))
    exps = [{"expiry": e, "dte": C.dte(e, today), "monthly": C.monthly(e), "iv": C.atm_iv(chain, e), "read": e in chain["strips"]} for e in chain["listed"]]
    classes: dict = {}
    for v in chain["listed"].values():
        classes[v["cls"]] = sorted({*classes.get(v["cls"], []), *v["strikes"]})
    if chain["source"] == "yahoo":      # Yahoo lists strikes per expiry, and only once that expiry is read
        classes = {}
    return {"ticker": chain["ticker"], "index": C.is_index(chain["ticker"]), "spot": chain["spot"], "live": chain["live"], "source": chain["source"],
            "why_not_tws": chain.get("why_not_tws"), "fetched_at": chain["fetched_at"], "iv": chain["iv"], "expiries": exps,
            "strikes": {e: v["strikes"] if chain["source"] == "yahoo" else v["cls"] for e, v in chain["listed"].items()}, "classes": classes,
            "events": {"earnings": ev.get("earnings"), "earnings_unknown": bool(ev.get("earnings_unknown")) and not C.is_index(chain["ticker"]), "dividend": ev.get("dividend")},
            "open_market": calendar.is_rth(now, index_options=C.is_index(chain["ticker"]))}


def _ladder(chain: dict, expiry: str) -> list[dict]:
    """The strikes read for one expiry, calls and puts, highest first."""
    ks = sorted({k for e, k, _ in chain["quotes"] if e == expiry}, reverse=True)
    if len(ks) > 21:       # Yahoo sends every strike: the usual ones are enough to look at
        keep = set(C.strip(ks, chain["spot"], chain["iv"] or 0.3, 35)) | set(sorted(ks, key=lambda k: abs(k - chain["spot"]))[:9])
        ks = [k for k in ks if k in keep]
    side = lambda k, r: {f: (chain["quotes"].get((expiry, k, r)) or {}).get(f) for f in ("bid", "ask", "mid", "delta", "iv")}  # noqa: E731
    return [{"strike": k, "C": side(k, "C"), "P": side(k, "P")} for k in ks]


async def _board(st, t: str) -> dict:
    """The hub's board rows for an index: never an error here, a strategy without one says so on its button."""
    if not C.is_index(t):
        return {}
    from trading_hub import snapshot
    try:
        return S.board_rows((await asyncio.to_thread(snapshot.for_account, st, None))["board"], t)
    except Exception:  # noqa: BLE001
        log.warning("modeler: no board for %s", t, exc_info=True)
        return {}


@router.post("/open", dependencies=[Depends(security.require_token)])
async def post_open(body: dict = Body(...)) -> dict:
    """Read a ticker: price, expiries, the usual strikes of two of them, earnings and dividend, and what he can start from."""
    st = state.get()
    book, t = _book(st), _ticker(body.get("ticker"))
    now = _now(book)
    async with _locks.setdefault(t, asyncio.Lock()):
        jobs = [_chain(st, book, t, now, body.get("fresh") is True), _board(st, t)]
        if not book.get("demo") and not C.is_index(t):
            jobs.append(MG._read_events(st, t.replace(".", "-")))
        chain, best = (await asyncio.gather(*jobs))[:2]
    held = [{"id": str(x.get("id")), "name": x.get("name"), "account": x.get("account"), "strategy": x.get("strategy")} for x in book.get("trades") or []
            if C.norm(x.get("underlying")) == t and x.get("legs")]
    return SV.jsonable({"status": "ok", "demo": bool(book.get("demo")), "head": _head(st, chain, now), "menu": S.menu(t, best), "held": held})


@router.post("/ladder", dependencies=[Depends(security.require_token)])
async def post_ladder(body: dict = Body(...)) -> dict:
    """One expiry's calls and puts, read if they haven't been."""
    st = state.get()
    book, t, e = _book(st), _ticker(body.get("ticker")), str(body.get("expiry") or "")
    now = _now(book)
    async with _locks.setdefault(t, asyncio.Lock()):
        chain = await _chain(st, book, t, now)
        if e not in chain["listed"]:
            raise HTTPException(422, f"{t} has no {e} expiry")
        due = C.old(chain, C.wants_of(chain, e, now), now) if e in chain["strips"] else True
        if due:
            await _add(st, chain, [], [e], SV.settings_for(st.settings), now)
    return SV.jsonable({"status": "ok", "expiry": e, "rows": _ladder(chain, e), "head": _head(st, chain, now)})


@router.post("/build", dependencies=[Depends(security.require_token)])
async def post_build(body: dict = Body(...)) -> dict:
    """The legs of a ready-made structure on this ticker, one lot."""
    st = state.get()
    book, t, shape = _book(st), _ticker(body.get("ticker")), str(body.get("shape") or "")
    now, S_ = _now(book), SV.settings_for(st.settings)
    if C.is_index(t) and shape in S.BOARD:
        row = (await _board(st, t)).get(shape)
        if row is None:
            raise HTTPException(409, f"The board has no {S.BOARD[shape][0]} on {t} now. Read its options on Today first")
    try:
        if C.is_index(t) and shape in S.BOARD:
            async with _locks.setdefault(t, asyncio.Lock()):
                return SV.jsonable({"status": "ok", "shape": shape, "legs": S.from_board(row, await _chain(st, book, t, now))})
        async with _locks.setdefault(t, asyncio.Lock()):
            chain = await _chain(st, book, t, now)
            need = [e for e in dict.fromkeys(S.expiries(chain, shape, now).values()) if e not in chain["strips"]]
            if need:
                await _add(st, chain, [], need, S_, now)
            legs = S.build(chain, shape, now)
    except S.NoShape as exc:
        raise HTTPException(409, f"{str(exc)[0].upper()}{str(exc)[1:]}") from exc
    return SV.jsonable({"status": "ok", "shape": shape, "legs": legs})


@router.post("/look", dependencies=[Depends(security.require_token)])
async def post_look(body: dict = Body(...)) -> dict:
    """The ticker's daily chart, where it stands, and which strategies fit. A ticker the hub has no fresh bars for is downloaded first."""
    st = state.get()
    book, t = _book(st), _ticker(body.get("ticker"))
    now = _now(book)
    async with _locks.setdefault(t, asyncio.Lock()):
        chain = await _chain(st, book, t, now)
    return SV.jsonable({"status": "ok", "ticker": t, "spot": chain["spot"], **await asyncio.to_thread(_look, st, chain, now, body.get("account"))})


def _bars(st, t: str, S_: dict, now: datetime):
    """This ticker's daily bars and, when there are none, why."""
    from trading_hub.index.service import store_of
    from trading_hub.stocks import data as D  # noqa: N812
    from trading_hub.stocks import exits
    store, scan = store_of(st), (st.extras.get("stocks") or {}).get("scan")
    if C.is_index(t):
        got = [b for sym in L.INDEX_BARS[t] if (b := exits._bars_from_store(store, sym)) is not None and len(b)]
        return max(got, key=lambda b: (b.index[-1], len(b)), default=None), "no daily bars saved for this index yet: Refresh reads them"
    sym = t.replace(".", "-")
    df, why = exits.bars_for(sym, scan, S_, store, now), "no daily bars from any source"
    if df is None or not D.is_current(df, now):
        try:
            D.fetch_yfinance(S_, [sym])
            df = exits.bars_for(sym, scan, S_, store, now)
        except Exception as exc:  # noqa: BLE001 - older bars are still drawn, with their own date
            log.warning("modeler: daily bars of %s failed", t, exc_info=True)
            why = f"Yahoo's daily bars: {type(exc).__name__}"
    return df, why


def _aside(st, t: str, keys, account) -> dict[str, str]:
    """{shape: why} of the new trades Stage would tell him to stand aside from today."""
    from trading_hub import snapshot
    acct, out, snap = ST._mine({"account": account})["account"], {}, None
    for k in keys:
        try:
            snap = snap or snapshot.get(st)         # one reading for all of them
            w = snapshot.entry_warning(st, "index" if C.is_index(t) else "stocks", t, k, None if acct in (None, "ALL") else acct, snap)
        except Exception:  # noqa: BLE001 - Stage asks again and says why it can't tell
            log.warning("modeler: no verdict for %s %s", t, k, exc_info=True)
            continue
        if w and w.get("level") == "stand_aside":
            out[k] = w["text"]
    return out


def _look(st, chain: dict, now: datetime, account=None) -> dict:
    t, S_ = chain["ticker"], SV.settings_for(st.settings)
    demo = chain["source"] == "demo"
    df, why = (L.demo_bars(t, chain["spot"], chain["iv"] or .3, now), None) if demo else _bars(st, t, S_, now)
    chart = L.bars_view(df) if df is not None and len(df) >= 30 else {"bars": [], "ma": {}, "why": why}
    if C.is_index(t):
        try:
            from trading_hub.api import index as IX  # noqa: N812
            fams = IX.get_strategy_map(None).get("families") or []
        except Exception:  # noqa: BLE001 - the chart is still worth showing
            log.warning("modeler: no index map for %s", t, exc_info=True)
            fams = []
        out = L.index(t, df, fams)
    else:
        out = L.stock(t, df, chain["iv"], chain["source"], S_, now) if df is not None else {"state": None, "facts": [], "fits": {}, "basis": why}
    out = L.without(out, _aside(st, t, out["fits"], account))
    return {**chart, **(out if C.is_index(t) else L.earnings(out, MG._events(st, t.replace(".", "-")), {k: _soonest(chain, k, now) for k in out["fits"]}, clock.us_date(now)))}


def _soonest(chain: dict, shape: str, now: datetime) -> str | None:
    """The first expiry of a ready-made structure on this chain."""
    try:
        return min(S.expiries(chain, shape, now).values())
    except S.NoShape:
        return None


@router.post("/repairs", dependencies=[Depends(security.require_token)])
async def post_repairs(body: dict = Body(...)) -> dict:
    """Ideas for an open stock trade: {ideas: [{key, name, say, when, legs, net}], why}. Their legs go on top of the trade in /figures."""
    st = state.get()
    book = _book(st)
    _ch, out, why = await repairs_of(st, book, MG._find(book, str(body.get("base") or "")), _now(book))
    return SV.jsonable({"status": "ok", "ideas": out, "why": why})


@router.post("/find", dependencies=[Depends(security.require_token)])
async def post_find(body: dict = Body(...)) -> dict:
    """His view to structures: {ticker, target, by, risk, account} to the ones that make most if he is right, at most `risk` at stake."""
    st = state.get()
    book, t = _book(st), _ticker(body.get("ticker"))
    now, S_ = _now(book), SV.settings_for(st.settings)
    today = clock.us_date(now)
    try:
        target, risk, by = float(body["target"]), float(body["risk"]), date.fromisoformat(str(body["by"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, "Type a price, a date and the most you would risk") from exc
    if not today < by <= today + timedelta(days=400):
        raise HTTPException(422, "Pick a date from tomorrow to about a year away")
    if not M.ok(target) or not M.ok(risk) or not 20 <= risk <= 1_000_000:
        raise HTTPException(422, "Type the most you would risk, at least $20")
    async with _locks.setdefault(t, asyncio.Lock()):
        chain = await _chain(st, book, t, now)
        if not C.REACH[0] * chain["spot"] <= target <= C.REACH[1] * chain["spot"]:
            raise HTTPException(422, f"{target:g} is too far from the {chain['spot']:g} {t} trades at now")
        try:
            near, later = finder.expiries(chain, by, now)
            es = [e for e in (near, later) if e]
            strips = [e for e in es if e not in chain["strips"] or C.old(chain, C.wants_of(chain, e, now), now)]
            if chain["source"] == "yahoo" and strips:         # Yahoo's strikes are only known once an expiry is read
                await _add(st, chain, [], strips, S_, now)
                strips = []
            extra = finder.wants(chain, es, target)
            due = [*C.missing(chain, extra), *C.old(chain, extra, now)]
            if strips or due:
                await _add(st, chain, due, strips, S_, now)
            out = await asyncio.to_thread(finder.find, chain, target, by, risk, near, later, now)
        except S.NoShape as exc:
            raise HTTPException(409, f"{str(exc)[0].upper()}{str(exc)[1:]}") from exc
    keys = {r["key"] for r in out["rows"].values()}
    if C.is_index(t):           # a stock is only asked about the account's limits; an index strategy has its own verdict, where the hub trades it
        keys &= set(S.INDEX)
    aside = await asyncio.to_thread(_aside, st, t, sorted(keys), body.get("account"))
    head = _head(st, chain, now)
    for r in out["rows"].values():
        r["late"] = r["late"] if head["source"] == "tws" and head["open_market"] else None      # Yahoo and a shut market are said at the top
        r["card"], r["aside"] = r["card"] and not C.is_index(t), aside.get(r["key"])
        r["events"] = _in_life(st, chain, r["legs"], today)
    return SV.jsonable({"status": "ok", "demo": bool(book.get("demo")), "head": head, **out})


async def repairs_of(st, book: dict, base: dict, now: datetime) -> tuple[dict | None, list[dict], str | None]:
    """(the chain they were read from, the ideas, why there are none)."""
    S_, t, kind = SV.settings_for(st.settings), C.norm(base.get("underlying")), roll.kind_of(base)
    if C.is_index(t):
        return None, [], "An index trade is closed by its card, or rolled whole. It is never reshaped."
    if kind not in R.NEEDS:
        return None, [], "The hub has no ideas for this shape. Change its legs yourself on the Chain tab."
    async with _locks.setdefault(t, asyncio.Lock()):
        chain = await _chain(st, book, t, now)
        at = R.slots(chain, kind, now, base["legs"])
        wants = [C.key(x["expiry"], x["strike"], x["right"]) for x in base["legs"]] + R.same_strike(chain, kind, base["legs"], at)
        # the expiry he holds is read too: one idea sells a second call in it, another buys a lower put
        strips = [e for e in dict.fromkeys([*at.values(), *(x["expiry"] for x in base["legs"] if kind in ("zebra", "short_put"))]) if e not in chain["strips"] or C.old(chain, C.wants_of(chain, e, now), now)]
        due = [*C.missing(chain, wants), *C.old(chain, wants, now)]
        if due or strips:
            await _add(st, chain, due, strips, S_, now)
    out = R.ideas(base["legs"], chain, at, now)
    return chain, out, None if out else "Nothing worth comparing right now: no later expiry has a price for every leg, or none pays a credit"


@router.post("/figures", dependencies=[Depends(security.require_token)])
async def post_figures(body: dict = Body(...)) -> dict:
    """Every scenario's curves and figures, and with `base` (an open trade's id) also that trade as it is and both together.
    {ticker, scenarios: [{id, name, shape, lots, legs}], base, account, days, dv, range}. Legs never read before, or minutes
    old in the session, are read first."""
    st = state.get()
    book, t = _book(st), _ticker(body.get("ticker"))
    now, S_ = _now(book), SV.settings_for(st.settings)
    raw = body.get("scenarios") or []
    if not isinstance(raw, list) or len(raw) > MAX_SCENARIOS:
        raise HTTPException(422, f"at most {MAX_SCENARIOS} trades side by side")
    sc = [{"id": str(x.get("id")), "name": str(x.get("name") or "")[:60], "shape": x.get("shape"), "lots": min(max(int(x.get("lots") or 1), 1), 50), "legs": _legs(x.get("legs"))} for x in raw]
    base = MG._find(book, str(body["base"])) if body.get("base") else None
    if base is not None and C.norm(base.get("underlying")) != t:
        raise HTTPException(422, "that open trade is on another ticker")
    async with _locks.setdefault(t, asyncio.Lock()):
        chain = await _chain(st, book, t, now)
        wants = [C.key(x["expiry"], x["strike"], x["right"]) for g in [*(s["legs"] for s in sc), (base or {}).get("legs") or []] for x in g]
        due = [*C.missing(chain, wants), *C.old(chain, wants, now)]
        if due:
            await _add(st, chain, due, [], S_, now)
    out = await asyncio.to_thread(_figures, st, book, chain, base, sc, body, now)
    return SV.jsonable({"status": "ok", "demo": bool(book.get("demo")), "head": _head(st, chain, now), **out})


def _num(x, lo: float, hi: float, default: float) -> float:
    return min(max(float(x), lo), hi) if M.ok(x) else default


def _base(chain: dict, t: dict, now: datetime) -> tuple[F.Part | None, dict]:
    """The open trade at this reading's prices. A weekly he holds on a day the monthly also trades keeps its IBKR mark: they are two contracts."""
    root = lambda x: str(x.get("root") or t.get("underlying") or "").upper().replace("-", ".").replace(" ", ".")  # noqa: E731
    mine = {C.key(x["expiry"], x["strike"], x["right"]): root(x) for x in t["legs"]}
    quotes = {k: q for k, q in chain["quotes"].items() if k in mine and q["cls"] in (mine[k], "", chain["ticker"] if not C.is_index(chain["ticker"]) else mine[k])}
    return F.held_part(roll.reprice(t, {**chain, "quotes": quotes}), now)


def _figures(st, book: dict, chain: dict, base: dict | None, sc: list[dict], body: dict, now: datetime) -> dict:
    spot, today = chain["spot"], clock.us_date(now)
    held, prepped = _base(chain, base, now) if base else (None, {})
    if base is not None and held is None:
        return {"base": {"id": str(base.get("id")), "name": base.get("name"), "status": "missing", "why": prepped.get("unpriced_why")}, "scenarios": [
            {"id": s["id"], "name": s["name"], "status": "missing", "why": f"the open trade can't be priced: {prepped.get('unpriced_why')}"} for s in sc], "range": None}
    parts = [F.added_part(chain, [{**x, "qty": x["qty"] * s["lots"]} for x in s["legs"]], now, held.legs if held else None) if s["legs"] else "no legs yet" for s in sc]
    if body.get("follow") is not False:      # an index's volatility moves with the price, as on Book's risk graphs
        parts, held = [p if isinstance(p, str) else p.follow(chain["ticker"]) for p in parts], held and held.follow(chain["ticker"])
    good = [p for p in parts if isinstance(p, F.Part)]
    ends = [min([p.first] + ([held.first] if held else [])) for p in good] or ([held.first] if held else [])
    if not ends:
        return {"base": None, "scenarios": [{"id": s["id"], "name": s["name"], "status": "missing", "why": p, "unquoted": F.unquoted(chain, s["legs"])} for s, p in zip(sc, parts)], "range": None}
    days, dv = _num(body.get("days"), 0, 800, 0), _num(body.get("dv"), -0.5, 1.0, 0)
    rng = _num(body.get("range"), 0.02, 0.8, 0) or F.reach(chain, [*(p.legs for p in good), held.legs if held else []], max(ends), now)
    ks = {x["strike"] for q in [*good, *([held] if held else [])] for x in q.legs}
    out = []
    for s, p in zip(sc, parts):
        row = {"id": s["id"], "name": s["name"], "shape": s["shape"], "lots": s["lots"]}
        if isinstance(p, str):
            out.append({**row, "status": "missing", "why": p, "unquoted": F.unquoted(chain, s["legs"])})
            continue
        out.append({**row, "status": "ok", **_one(st, chain, base, held, s, p, now, today, rng, days, dv, body.get("account"), ks)})
    label = {"name": (base or {}).get("name"), "account": (base or {}).get("account"), "underlying": chain["ticker"], "strategy": (base or {}).get("strategy")}
    return {"range": rng, "scenarios": out, "base": None if held is None else {
        "id": str(base.get("id")), "status": "ok", "name": base.get("name"), "account": base.get("account"), "legs": roll.legs_view({**base, "legs": prepped["legs"], "spot": spot}, now),
        "graph": F.graph("existing", [held], held.first, spot, now, rng, days, dv, label, ks), "figures": _facts([held], held.first, chain, now, None)}}


def _facts(parts: list[F.Part], end: datetime, chain: dict, now: datetime, new: list[dict] | None) -> dict:
    """The figures of one view. `new`: the legs being bought and sold, for what they cost."""
    spot = chain["spot"]
    o = F.outcome(parts, end, spot)
    iv = C.atm_iv(chain, clock.us_date(end).isoformat()) or chain["iv"]
    vols = [x["vol"] for p in parts for x in p.legs]
    iv = iv or sum(vols) / len(vols)
    days = max((end - now).total_seconds() / 86400, 0.0)
    em = spot * iv * (days / 365) ** 0.5
    cap, how = F.capital(o["legs"], o["max_loss"], sum(x["qty"] * M.MULT * x["open_price"] for x in new)) if new is not None else (None, "")
    gain = o["max_gain"]
    later = any(x["exp_at"] > end for x in o["legs"])
    return {"max_gain": gain, "max_loss": o["max_loss"], "breakevens": o["breakevens"], "estimated": later, **F.odds(parts, end, spot, iv, now, o["max_loss"]),
            "end": clock.us_date(end).isoformat(), "dte": C.dte(clock.us_date(end).isoformat(), clock.us_date(now)), "iv": iv, "em": em, "greeks": F.greeks(parts, spot, now),
            "flat": sum(p.pnl(spot, end) for p in parts), "capital": cap, "capital_how": how, "roc": 100 * gain / cap if cap and gain is not None else None,
            "roc_month": 100 * gain / cap * 30 / max(days, 1) if cap and gain is not None else None, **({"fill": F.fill(new)} if new is not None else {})}


def _one(st, chain: dict, base: dict | None, held: F.Part | None, s: dict, p: F.Part, now: datetime, today: date, rng: float, days: float, dv: float, account, ks: set) -> dict:
    spot, t = chain["spot"], chain["ticker"]
    end = min(p.first, held.first) if held else p.first
    label = {"name": s["name"], "account": account, "underlying": t, "strategy": s["shape"]}
    facts = _facts([p], end, chain, now, p.legs)
    out = {"legs": [{"qty": x["qty"] / s["lots"], "strike": x["strike"], "right": x["right"], "expiry": x["expiry"], "dte": C.dte(x["expiry"], today), "cls": x["root"], "bid": x["mark"]["bid"],
                     "ask": x["mark"]["ask"], "mid": x["mark"]["mid"], "delta": x["mark"]["delta"], "iv": x["vol"]} for x in p.legs],
           "graph": F.graph(s["id"], [p], end, spot, now, rng, days, dv, label, ks), "figures": facts,
           "table": F.table([held, p] if held else [p], end, spot, now, _step(facts["em"] / spot), dv), "events": _in_life(st, chain, p.legs, today)}
    strat = S.strategy_of(t, s["legs"], s["shape"], spot)
    if held is None:
        out |= {"strategy": strat, "order": _order(chain, s["legs"], None), "stage": _verdict(st, chain, s, strat, facts, account)}
        return out
    both = [held, p]
    order = _order(chain, [{**x, "qty": x["qty"] * s["lots"]} for x in s["legs"]], base["legs"])
    return {**out, "strategy": strat if order["mode"] == "new" else base.get("strategy") or strat, "order": order, "stage": None,
            "combined": {"graph": F.graph(f"{s['id']}+", both, end, spot, now, rng, days, dv, label, ks), "figures": _facts(both, end, chain, now, None)}}


def _step(em_share: float) -> float:
    """The table's price step: half an expected move, on a round percentage."""
    return next((x for x in (.005, .01, .015, .02, .025, .03, .04, .05, .075, .1) if x >= em_share / 2.5), .12)


def _in_life(st, chain: dict, legs: list[dict], today: date) -> dict:
    """Earnings and ex-dividend dates before the last leg expires."""
    if C.is_index(chain["ticker"]):
        return {"earnings": None, "dividend": None, "unknown": False}
    ev, last = MG._events(st, chain["ticker"].replace(".", "-")), max(x["expiry"] for x in legs)
    day = lambda d: str(d)[:10] if d and today.isoformat() <= str(d)[:10] <= last else None  # noqa: E731
    return {"earnings": day(ev.get("earnings")), "dividend": day((ev.get("dividend") or {}).get("date")), "unknown": bool(ev.get("earnings_unknown"))}


def _order(chain: dict, legs: list[dict], held: list[dict] | None) -> dict:
    """How these legs reach Stage: `new` a trade of its own, `close` only takes held legs off, `roll` one order that does both,
    `two` a closing ticket and a new one: an index change that doesn't fit in one order, or that sells more than it buys back."""
    if not held:
        return {"mode": "new", "off": [], "on": legs, "why": None}
    t, key = chain["ticker"], lambda x: C.key(x["expiry"], x["strike"], x["right"])  # noqa: E731
    have = {key(x): float(x["qty"]) for x in held}
    cls = {key(x): F.root_of(x) for x in held if x.get("root")} if C.is_index(t) else {}
    # the SPX monthly and the weekly of one day are two contracts: selling the one doesn't close the other
    same = lambda x: (got := F.root_of({"root": (chain["quotes"].get(key(x)) or {}).get("cls")})) in ("", cls.get(key(x), got))  # noqa: E731
    off = [x for x in legs if have.get(key(x), 0.0) * x["qty"] < 0 and same(x)]
    on = [x for x in legs if x not in off]
    over = next((x for x in off if abs(x["qty"]) > abs(have[C.key(x["expiry"], x["strike"], x["right"])]) + 1e-9), None)
    why = None if over is None else f"you hold {abs(have[C.key(over['expiry'], over['strike'], over['right'])]):g} of the {over['strike']:g}{over['right']}, not {abs(over['qty']):g}"
    if why is None and off and on and not C.is_index(t) and len(legs) > 4:
        why = f"this change has {len(legs)} legs and a roll goes to TWS as one order of at most 4: close the trade first, then open the new one"
    more = any(sum(-x["qty"] for x in on if x["right"] == r and x["qty"] < 0) > sum(x["qty"] for x in off if x["right"] == r and x["qty"] > 0) + 1e-9 for r in "CP")
    two = C.is_index(t) and (len(legs) > 4 or more)
    return {"mode": "new" if not off else "close" if not on else "two" if two else "roll", "off": off, "on": on, "why": why}


def _verdict(st, chain: dict, s: dict, strat: str, facts: dict, account) -> dict | None:
    """The hub's view of this new trade in one account: its verdict and what one lot does to the limits, as Stage will show them."""
    acct = ST._mine({"account": account})["account"]
    if not acct or acct == "ALL":
        return None
    legs = [{**x, "tradingClass": (chain["quotes"].get(C.key(x["expiry"], x["strike"], x["right"])) or {}).get("cls") or chain["ticker"]} for x in s["legs"]]
    key = (respcache.generation(), acct, strat, chain["ticker"], s["lots"], round(facts["max_loss"] or 0, -1), tuple((x["qty"], x["expiry"], x["strike"], x["right"]) for x in legs))
    if (hit := _verdicts.get(key)) and time.monotonic() - hit[0] < VERDICT_S:
        return hit[1]
    body = {"source": "index" if C.is_index(chain["ticker"]) else "stocks", "symbol": chain["ticker"], "strategy": strat, "account": acct, "combos": [{"legs": legs}],
            "max_loss": None if facts["max_loss"] is None else -facts["max_loss"] / s["lots"]}
    mids = {"legs": [{"mid": (chain["quotes"].get(C.key(x["expiry"], x["strike"], x["right"])) or {}).get("mid")} for x in legs]}
    out = {"account": acct, "warning": ST._warning(st, body), "nav": ST._nav(st, acct), "fits": ST._fits(st, body, mids)}
    if len(_verdicts) > 200:
        _verdicts.clear()
    _verdicts[key] = (time.monotonic(), out)
    return out
