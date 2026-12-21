"""Stocks ideas (4 Dec redesign): the scan and the options structurer joined into one ranked list.

One row per ticker the structurer screened, carrying what the scan said (signal, setup, spark), the structurer's chart
state and IV read, the best structure it built (already priced from the chain) and the others, and a verdict:
- Take: a structure was built, its liquidity passes, no earnings inside it, the account may hold it;
- Watch: a structure was built but one of those checks fails;
- Skip: no structure (the structurer's own reason).
Ranked by verdict, then the structurer's chart score. Nothing here builds or places orders.
"""
from __future__ import annotations

from datetime import datetime

from trading_hub.core import clock
from trading_hub.index import board
from trading_hub.risk import graph as G

ORDER = {"Take": 0, "Watch": 1, "Held": 2, "Skip": 3}


EXTRA_ONLY = {"big_lizard"}


def _card_public(c: dict) -> dict:
    keep = ("key", "name", "summary", "kind", "expiry", "dte", "net_mid", "nat", "max_profit", "max_loss", "rr", "breakevens",
            "liquidity", "liquidity_note", "earnings", "earnings_span", "earnings_short", "smsf", "smsf_note", "ok", "reason",
            "notes", "rules", "greeks", "estimated", "width")
    out = {k: c.get(k) for k in keep}
    out["legs"] = [{k: lg.get(k) for k in ("qty", "right", "strike", "expiry", "dte", "mid", "iv", "delta")} for lg in c.get("legs") or []]
    out["payoff"] = c.get("payoff")
    out["caution"] = (c.get("extra") or {}).get("verdict")     # 6 Dec 2026: e.g. the Big Lizard's "not recommended" verdict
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


def _verdict(card: dict | None, held: bool) -> tuple[str, list[str]]:
    if card is None:
        return ("Held" if held else "Skip"), []
    why = []
    if card.get("liquidity") not in (None, "PASS"):
        why.append(f"liquidity {str(card.get('liquidity')).lower()}")
    if card.get("earnings_span") or card.get("earnings_short"):
        why.append("earnings inside the trade")
    if card.get("smsf") == "Blocked":
        why.append("not allowed in this account")
    if card.get("ok") is False:
        why.append(card.get("reason") or "a check failed")
    if held:
        return "Held", why
    return ("Watch" if why else "Take"), why


def build(scan_box: dict | None, st_out: dict | None, scan_view: dict | None = None, tws_iv=None) -> dict:
    """tws_iv(ticker) -> {iv_percentile, iv_rank, samples} from IBKR's 1-year IV bars (Risk's iv_daily), or None."""
    if not st_out:
        return {"status": "missing", "why": "No ideas yet: press Find ideas (runs the scan, then builds structures)."}
    picks = {p["ticker"]: p for p in ((scan_view or {}).get("picks") or [])}
    rows = []
    for r in st_out.get("rows") or []:
        cs = r.get("cs") or {}
        t = cs.get("ticker")
        cards = [c for c in (r.get("top") or []) if c]
        # 6 Dec 2026: the Big Lizard is an extra card with a "not recommended" verdict, never the suggested trade
        best = cards[0] if cards and cards[0].get("key") not in EXTRA_ONLY else None
        held = bool(r.get("held"))
        verdict, why = _verdict(best, held)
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
            "chart_score": cs.get("score"), "reasons": cs.get("reasons") or [], "ma20": cs.get("ma20"), "ma50": cs.get("ma50"),
            "ma200": cs.get("ma200"), "support": cs.get("support"), "rsi14": cs.get("rsi14"), "adx14": cs.get("adx14"),
            "signal": {"side": p.get("side"), "setup": p.get("setup_name"), "one_line": p.get("one_line"), "grade": p.get("grade"),
                       "invalidation": p.get("invalidation_level"), "spark": p.get("spark")} if p else None,
            "iv": _iv(r.get("iv") or {}, tws_iv(t) if tws_iv else None),
            "held": held, "held_public": r.get("held_public"),
            "best": _card_public(best) if best else None, "alts": [_card_public(c) for c in (cards[1:] if best else cards)],
            "verdict": verdict, "verdict_why": why, "skip_why": skip_why,
            "spot": (r.get("chain") or {}).get("spot") or cs.get("close"), "chain_source": (r.get("chain") or {}).get("source"),
        })
    rows.sort(key=lambda x: (ORDER[x["verdict"]], -(x["chart_score"] or -1e9)))
    counts = {v: sum(1 for x in rows if x["verdict"] == v) for v in ORDER}
    return {"status": "ok" if rows else "missing", "why": None if rows else "The structurer screened no tickers.",
            "rows": rows, "counts": counts, "at": st_out.get("at"), "account": st_out.get("account"),
            "demo": bool(st_out.get("demo")), "data_source": st_out.get("data_source"),
            "scan_at": (scan_view or {}).get("at"), "regime": (scan_view or {}).get("regime"),
            "n_scanned": (scan_view or {}).get("n_tickers"), "basis": "Verdicts are rules on the built structure "
            "(liquidity, earnings, account); the chart states and setups are heuristic unless marked validated."}


def graph(st_out: dict | None, ticker: str, i: int = 0, now: datetime | None = None) -> dict:
    """5-step risk graph (T+0 … first expiry) of one built structure, priced at its legs' mids and IVs."""
    row = next((r for r in (st_out or {}).get("rows") or [] if (r.get("cs") or {}).get("ticker") == ticker), None)
    cards = [c for c in ((row or {}).get("top") or []) if c]
    if not row or not 0 <= i < len(cards):
        return {"status": "missing", "why": "That structure is not in the last structurer run: press Find ideas again."}
    c = cards[i]
    spot = c.get("spot") or (row.get("chain") or {}).get("spot")
    t = board.trade_of(f"{ticker} {c.get('name')}", ticker, spot, c.get("legs") or [])
    return G.trade_graph(t, clock.now_et(now), rng=0.15)
