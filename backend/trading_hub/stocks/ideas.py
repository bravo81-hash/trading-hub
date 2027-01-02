"""Stocks ideas (4 Dec redesign): the scan and the options structurer joined into one ranked list.

One row per ticker the structurer screened, carrying what the scan said (signal, setup, spark), the structurer's chart
state and IV read, the best structure it built (already priced from the chain) and the others, and a verdict:
- Take: a structure was built, its liquidity passes, no earnings inside it, the account may hold it;
- Watch: a structure was built but one of those checks fails, a red mark is on it (`marks`, C37), or the chart behind it is old (BUG-214);
- Skip: no structure (the structurer's own reason).
Ranked by verdict, then the structurer's chart score. Nothing here builds or places orders.
"""
from __future__ import annotations

from datetime import date, datetime

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.index import board
from trading_hub.risk import graph as G

ORDER = {"Take": 0, "Watch": 1, "Held": 2, "Skip": 3}


EXTRA_ONLY = {"csp"}     # 22 Dec 2026: sized on cash, not on risk, so it is offered beside the suggested trade, never as it


def _card_public(c: dict) -> dict:
    keep = ("key", "name", "summary", "kind", "expiry", "dte", "net_mid", "nat", "max_profit", "max_loss", "rr", "breakevens",
            "liquidity", "liquidity_note", "earnings", "earnings_span", "earnings_short", "smsf", "smsf_note", "ok", "reason",
            "notes", "rules", "greeks", "estimated", "width")
    out = {k: c.get(k) for k in keep}
    out["legs"] = [{k: lg.get(k) for k in ("qty", "right", "strike", "expiry", "dte", "mid", "iv", "delta")} for lg in c.get("legs") or []]
    out["payoff"] = c.get("payoff")
    return out


def _iv(own: dict, tws: dict | None) -> dict:
    """IV percentile first (rank as a second number). The structurer's own saved days when it has 20+, else IBKR's
    1-year IV history when the Risk cycle fetched it for this ticker; otherwise missing, with why."""
    out = {k: own.get(k) for k in ("iv", "hv20", "hv60", "ratio", "pctile", "rank", "n_hist", "regime", "basis")}
    if out.get("pctile") is not None:
        out["pct_source"] = f"{out.get('n_hist')} saved days"
    elif tws and tws.get("iv_percentile") is not None:
        out.update(pctile=tws["iv_percentile"], rank=tws.get("iv_rank"), n_hist=tws.get("samples"), pct_source="IBKR 1-year IV")
    else:
        out["pct_source"] = None
        out["pct_why"] = "no IV history yet: the IV sweep saves a day at a time (20 needed), or hold it for IBKR's 1-year IV"
    return out


def chart_old(r: dict) -> str | None:
    """Why a row's chart is too old to pass on, or None (BUG-214): it stops before the day its options were read. The scan's own age is judged by its
    newest candle (built_freshness), so one stock whose bars stopped a week ago hid behind the others."""
    d, read = _chart_day(r), _read_day(r)
    if not d or not read:      # not known is never a pass (BUG-231)
        return "the day its chart stops isn't known" if not d else "when its option prices were read isn't known"
    if d >= read:
        return None
    n = nyse.trading_days_between(d, read)
    return f"its chart stops at {d.day} {d:%b}, {n} session{'' if n == 1 else 's'} before its option prices: the setup may be gone"


WIDE = 3.0          # % of a leg's mid: the bid-ask that took the whole edge of ZEBRAs and call diagonals in the test
TIME_VALUE = 0.5    # % of the share price a ZEBRA may pay for time (judgement)


def marks(r: dict, card: dict | None, market: dict | None = None) -> list[dict]:
    """What speaks against this structure today: [{tone: r | a, text, basis}], the market's own marks first (risk/switch.marks). Red turns a Take
    into Watch; amber is only said. Nothing is refused."""
    if not card:
        return []
    k, legs, spot = card.get("key"), card.get("legs") or [], card.get("spot") or (r.get("chain") or {}).get("spot")
    out = list((market or {}).get(k) or [])
    add = lambda tone, text, basis: out.append({"tone": tone, "text": text, "basis": basis})  # noqa: E731
    if k == "bull_call":
        if card.get("earnings_span"):
            add("r", "Earnings before it expires", "judgement")
        add("a", "Shares on the same signal did better. Only when filled at the middle price", "tested")
    if k in ("zebra", "diagonal"):
        wide = [100 * (lg["ask"] - lg["bid"]) / lg["mid"] if lg.get("mid") and lg.get("bid") and lg.get("ask") else None for lg in legs]
        if any(w is None for w in wide):
            add("a", "A leg has no bid and ask, so its cost isn't known", "missing")
        elif legs and max(wide) > WIDE:
            add("r", f"Bid and ask {max(wide):.1f}% apart on one leg, over {WIDE:g}%", "tested")
    if k == "zebra" and spot and len(legs) == 2 and card.get("net_mid") is not None:
        time = 100 * (card["net_mid"] - sum(lg["qty"] * max(spot - lg["strike"], 0) for lg in legs)) / spot
        if time > TIME_VALUE:
            add("a", f"Pays {time:.1f}% of the share price for time, over {TIME_VALUE:g}%", "judgement")
    if k == "bull_put":
        sup, short = (r.get("cs") or {}).get("support"), next((lg["strike"] for lg in legs if lg["qty"] < 0), None)
        if short is not None and sup and short > sup:
            add("a", f"The short strike {short:g} is above support at {sup:.2f}", "judgement")
    return out


def verdict(r: dict, card: dict | None, demo: bool = False, market: dict | None = None) -> tuple[str, list[str]]:
    """The answer for one structurer row and structure. The one place both the list and the signal log ask."""
    return _verdict(card, bool(r.get("held")), None if demo else chart_old(r), [m["text"] for m in marks(r, card, market) if m["tone"] == "r"])


def _verdict(card: dict | None, held: bool, old: str | None = None, red: list[str] | None = None) -> tuple[str, list[str]]:
    if card is None:
        return ("Held" if held else "Skip"), []
    why = [*([old] if old else []), *(x.rstrip(".") for x in red or [])]
    if card.get("liquidity") not in (None, "PASS"):
        why.append(f"liquidity {str(card.get('liquidity')).lower()}")
    if (card.get("earnings_span") and card.get("key") != "bull_call") or card.get("earnings_short"):
        why.append("earnings inside the trade")
    if card.get("smsf") == "Blocked":
        why.append("not allowed in this account")
    if card.get("ok") is False:
        why.append(card.get("reason") or "a check failed")
    if held:
        return "Held", why
    return ("Watch" if why else "Take"), why


def price_kind(scan_box: dict | None, st_out: dict, r: dict, now: datetime | None = None) -> str | None:
    """What a structurer row's close is now (data.bar_kind). None for demo rows and rows without a date. A row saved before
    23 Dec 2026 has no time of its own: the scan's counts for the names the scan itself had."""
    from . import data as D
    cs = r.get("cs") or {}
    if st_out.get("demo") or not cs.get("date"):
        return None
    t = cs.get("ticker")
    at = r["bars_at"] if "bars_at" in r else D.scan_fetched_at(scan_box, t) if t in ((scan_box or {}).get("analysed") or {}) else None
    return D.bar_kind(cs["date"], at, now)


def _read_day(r: dict) -> date | None:
    """The session the options were read in; None without a time that can be read."""
    try:
        return clock.latest_bar_date(datetime.fromisoformat((r.get("chain") or {}).get("fetched_at")))[0]
    except (TypeError, ValueError):
        return None


def _chart_day(r: dict) -> date | None:
    """The chart's last day; None without one that can be read."""
    try:
        return date.fromisoformat(str((r.get("cs") or {}).get("date") or "")[:10])
    except ValueError:
        return None


def chart_to(r: dict) -> str | None:
    """The chart's last day when it is before the day the options were read, else None."""
    d, read = _chart_day(r), _read_day(r)
    return d.isoformat() if d and read and d < read else None


def spot_of(r: dict) -> dict:
    """The one price a row shows (BUG-213): the stock when its options were read, with that time, or the chart's last close when no options were."""
    cs, ch = r.get("cs") or {}, r.get("chain") or {}
    if not ch.get("spot") or not ch.get("fetched_at"):
        return {"spot": ch.get("spot") or cs.get("close"), "spot_at": None, "chart_to": chart_to(r)}
    return {"spot": ch["spot"], "spot_at": ch["fetched_at"], "chart_to": chart_to(r)}


def build(scan_box: dict | None, st_out: dict | None, scan_view: dict | None = None, tws_iv=None, now: datetime | None = None, market: dict | None = None) -> dict:
    """`market`: risk/switch.marks of today. tws_iv(ticker) -> {iv_percentile, iv_rank, samples} from IBKR's 1-year IV bars (Risk's iv_daily), or None."""
    if not st_out:
        return {"status": "missing", "why": "No ideas yet: press Find ideas (runs the scan, then builds structures)."}
    picks = {p["ticker"]: p for p in ((scan_view or {}).get("picks") or [])}
    rows = []
    for r in st_out.get("rows") or []:
        cs = r.get("cs") or {}
        t = cs.get("ticker")
        cards = [c for c in (r.get("top") or []) if c]
        best = cards[0] if cards and cards[0].get("key") not in EXTRA_ONLY else None
        held = bool(r.get("held"))
        says, why = verdict(r, best, bool(st_out.get("demo")), market)
        p = picks.get(t) or {}
        skip_why = None
        if not best:
            nt = r.get("no_trade") or r.get("skipped")
            if isinstance(nt, (list, tuple)) and len(nt) == 2 and all(isinstance(x, str) for x in nt):
                skip_why = nt[1]
            elif isinstance(nt, str):
                skip_why = nt
            elif isinstance(nt, dict):
                skip_why = nt.get("reason")
            elif nt:
                skip_why = "; ".join(str(x.get("reason", x)) if isinstance(x, dict) else str(x) for x in list(nt)[:2])
            skip_why = skip_why or "no structure fits this chart"
        rows.append({
            "ticker": t, "state": cs.get("state"), "tier": cs.get("tier"), "close": cs.get("close"), "date": cs.get("date"),
            "close_kind": price_kind(scan_box, st_out, r, now),
            "chart_score": cs.get("score"), "reasons": cs.get("reasons") or [], "ma20": cs.get("ma20"), "ma50": cs.get("ma50"),
            "ma200": cs.get("ma200"), "support": cs.get("support"), "rsi14": cs.get("rsi14"), "adx14": cs.get("adx14"),
            "signal": {"side": p.get("side"), "setup": p.get("setup_name"), "one_line": p.get("one_line"), "grade": p.get("grade"),
                       "invalidation": p.get("invalidation_level"), "spark": p.get("spark")} if p else None,
            "iv": _iv(r.get("iv") or {}, tws_iv(t) if tws_iv else None),
            "held": held, "held_public": r.get("held_public"),
            "best": _card_public(best) | {"marks": marks(r, best, market)} if best else None, "alts": [_card_public(c) | {"marks": marks(r, c, market)} for c in (cards[1:] if best else cards)],
            "verdict": says, "verdict_why": why, "skip_why": skip_why,
            **spot_of(r), "chain_source": (r.get("chain") or {}).get("source"),
        })
    rows.sort(key=lambda x: (ORDER[x["verdict"]], -(x["chart_score"] or -1e9)))
    counts = {v: sum(1 for x in rows if x["verdict"] == v) for v in ORDER}
    return {"status": "ok" if rows else "missing", "why": None if rows else "The structurer screened no tickers.",
            "rows": rows, "counts": counts, "not_closes": sum(1 for x in rows if x["close_kind"] in ("early", "undated")), "at": st_out.get("at"), "account": st_out.get("account"),
            "demo": bool(st_out.get("demo")), "data_source": st_out.get("data_source"),
            "scan_at": (scan_view or {}).get("at"), "regime": (scan_view or {}).get("regime"),
            "n_scanned": (scan_view or {}).get("n_tickers"), "basis": "Verdicts are rules on the built structure "
            "(liquidity, earnings, account) and on the age of its chart; the chart states and setups are heuristic unless marked validated."}


def graph(st_out: dict | None, ticker: str, i: int = 0, now: datetime | None = None) -> dict:
    """5-step risk graph (T+0 … first expiry) of one built structure, priced at its legs' mids and IVs."""
    row = next((r for r in (st_out or {}).get("rows") or [] if (r.get("cs") or {}).get("ticker") == ticker), None)
    cards = [c for c in ((row or {}).get("top") or []) if c]
    if not row or not 0 <= i < len(cards):
        return {"status": "missing", "why": "That structure is not in the last structurer run: press Find ideas again."}
    c = cards[i]
    spot = c.get("spot") or (row.get("chain") or {}).get("spot")
    t = board.trade_of(f"{ticker} {c.get('name')}", ticker, spot, c.get("legs") or [])
    return G.trade_graph(t, clock.now_et(now), rng=None)
