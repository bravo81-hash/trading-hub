"""The Desk page's option strategies for ONE stock, side by side (folded in from the old Stocks page, 22 Dec 2026).

Ten structures (ZEBRA, wheel, collar, PMCC, double calendar, ...) built at the Desk playbooks' deltas on that ticker's
TWS chain, or on a Black-Scholes chain that is badged MODELLED and can never be staged. Opened from a ticker's drawer
on Stocks, beside the hub's own structures. These are study rules, not tested by the hub, except where `basis` says so.
Which structure leads is the hub's own router (options_structures.plan); the VIX gates are the decision snapshot's.
Read-only: a candidate reaches Stage only through tickets.create.
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta

from trading_hub.core import clock, pricing, quotes, smsf
from trading_hub.core.quotes import breakevens, terminal

log = logging.getLogger(__name__)
MULT = 100
STRATEGIES = {
    "bull_call": "Bull Call Debit Spread", "bull_zebra": "Bullish ZEBRA", "diagonal": "Call Diagonal (PMCC)",
    "lazy": "ITM Lazy PMCC", "csp": "Cash-Secured Put / Wheel", "collar": "Collar", "jade": "Jade Lizard",
    "calfly": "Double Calendar / Flyagonal", "bear_zebra": "Bearish ZEBRA", "back_ratio": "Call Back-Ratio Hedge",
}
# the hub router's keys (options_structures.plan) that have a Desk version here
FROM_HUB = {"bull_call": "bull_call", "zebra": "bull_zebra", "diagonal": "diagonal", "itm_diag": "lazy", "jade": "jade"}
HUB_RULE = ("bull_call", "jade")   # also built and gated by the hub; the others are reference playbooks
CALFLY_VIX_MAX = 17.0              # Desk playbook: a double calendar wants VIX under 17 and VIX/VIX3M under 0.90


# ------------------------------------------------------------------------------------------------ payoff
def _years(expiry: str, now: datetime) -> float:
    e = str(expiry)
    d = datetime.strptime(e[:8], "%Y%m%d").date() if "-" not in e else date.fromisoformat(e[:10])
    return pricing.years_to_expiry(d, now)


def payoff(legs: list[dict], spot: float, entry: float, now: datetime | None = None, shares: int = 0,
           share_cost: float | None = None, rng: float | None = None) -> dict:
    """T+0 and expiration P&L for arbitrary legs (qty signed, per share prices). entry = net debit (+) / credit (-).
    shares: long shares in the structure (collar), share_cost defaults to spot. Model prices (Black-Scholes)."""
    now = clock.now_et(now)
    if not legs and not shares:
        return {"status": "missing", "why": "no legs"}
    ivs = [lg.get("iv") for lg in legs if lg.get("iv")]
    base_iv = (sum(ivs) / len(ivs)) if ivs else 0.3
    width = rng or min(0.35, max(0.12, 2.2 * base_iv * math.sqrt(max(_years(min(str(lg["expiry"]) for lg in legs), now), 7 / 365)))) if legs else 0.25
    n = 121
    cost = share_cost if share_cost is not None else spot
    exact = terminal(legs, entry * MULT, shares, cost)
    marks = [float(lg["strike"]) for lg in legs] + ((exact or {}).get("breakevens") or [])   # always inside the graph
    x_lo = max(0.01, min([spot * (1 - width)] + [m * 0.98 for m in marks]))
    x_hi = max([spot * (1 + width)] + [min(m, spot * 3) * 1.02 for m in marks])
    xs = [x_lo + (x_hi - x_lo) * i / (n - 1) for i in range(n)]
    first = min((_years(lg["expiry"], now) for lg in legs), default=30 / 365)
    t0, ex = [], []
    for S in xs:
        v_now = 0.0
        v_exp = 0.0
        for lg in legs:
            T = _years(lg["expiry"], now)
            iv = lg.get("iv") or base_iv
            v_now += lg["qty"] * pricing.bs_price(S, lg["strike"], T, 0.04, 0.0, iv, lg["right"])
            Trem = max(T - first, 0.0)
            if Trem <= 1.5 / 365:
                v_exp += lg["qty"] * (max(S - lg["strike"], 0.0) if lg["right"] == "C" else max(lg["strike"] - S, 0.0))
            else:
                v_exp += lg["qty"] * pricing.bs_price(S, lg["strike"], Trem, 0.04, 0.0, iv, lg["right"])
        sh = shares * (S - cost)
        t0.append((v_now - entry) * MULT + sh)
        ex.append((v_exp - entry) * MULT + sh)
    g = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    for lg in legs:
        gg = pricing.bs_greeks(spot, lg["strike"], _years(lg["expiry"], now), 0.04, 0.0, lg.get("iv") or base_iv, lg["right"])
        for k in g:
            g[k] += lg["qty"] * gg[k] * MULT
    g["delta"] += shares
    return {"status": "ok", "model": True, "spot": round(spot, 2), "x": [round(v, 2) for v in xs],
            "t0": [round(v, 2) for v in t0], "expiry": [round(v, 2) for v in ex], "steps": [],
            "breakevens": breakevens(xs, ex), "breakevens_t0": breakevens(xs, t0),
            "max_profit": round(max(ex), 2), "max_loss": round(min(ex), 2),
            "unbounded_up": bool(ex[-1] > ex[-2] + 1e-6 and (ex[-1] - ex[-2]) > 0.5 * (xs[-1] - xs[-2]) * MULT * 0.5),
            "greeks": {k: round(v, 4) for k, v in g.items()},
            "calendar": len({str(lg["expiry"]) for lg in legs}) > 1, **(exact or {})}


# ------------------------------------------------------------------------------------------------ legs
def _third_friday(y: int, m: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(4 - d.weekday()) % 7)
    return d + timedelta(days=14)


def _friday_after(today: date, days: int) -> date:
    d = today + timedelta(days=days)
    while d.weekday() != 4:
        d += timedelta(days=1)
    return d


def _monthly_after(today: date, days: int) -> date:
    target = today + timedelta(days=days)
    tf = _third_friday(target.year, target.month)
    if tf < target:
        y, m = (target.year + (target.month == 12), target.month % 12 + 1)
        tf = _third_friday(y, m)
    return tf


def _k_for_delta(S, T, sig, target, right, step):
    from trading_hub.stocks.options_structures import _strike_for_delta
    k, d = _strike_for_delta(S, T, 0.04, sig, target, step)
    return k, d


def _step(spot: float) -> float:
    return 0.5 if spot < 25 else 1.0 if spot < 100 else 2.5 if spot < 250 else 5.0 if spot < 600 else 10.0


def legs_for(key: str, spot: float, sig: float, today: date) -> tuple[list[dict], int, str]:
    """Desk Planner legs (HTML v17) at Black-Scholes deltas. Returns (legs, shares, note)."""
    step = _step(spot)

    def leg(qty, right, delta, dte):
        exp = _monthly_after(today, dte)
        T = max((exp - today).days, 1) / 365
        # _strike_for_delta works on CALL delta: a put with |delta| d sits where the call delta is 1 - d
        k, d = _k_for_delta(spot, T, sig, delta if right == "C" else 1 - delta, right, step)
        if right == "P":
            d = d - 1
        px = pricing.bs_price(spot, k, T, 0.04, 0.0, sig, right)
        return {"qty": qty, "right": right, "strike": float(k), "expiry": exp.strftime("%Y%m%d"),
                "dte": (exp - today).days, "iv": sig, "mid": round(px, 2), "delta": round(d, 2)}

    if key == "bull_zebra":
        return [leg(2, "C", 0.70, 35), leg(-1, "C", 0.50, 35)], 0, "2x ~70-delta ITM call / sell 1x ~50-delta call, ~35 DTE"
    if key == "bear_zebra":
        return [leg(2, "P", 0.70, 35), leg(-1, "P", 0.50, 35)], 0, "2x ~70-delta ITM put / sell 1x ~50-delta put, ~35 DTE"
    if key == "bull_call":
        return [leg(1, "C", 0.60, 40), leg(-1, "C", 0.30, 40)], 0, "Buy ~60-delta call / sell ~30-delta call, ~40 DTE"
    if key in ("lazy", "diagonal"):
        leaps_dte = 300 if key == "lazy" else 90
        a = leg(1, "C", 0.80, leaps_dte)
        short_dte = 7 if key == "lazy" else 30
        exp = today + timedelta(days=short_dte)
        while exp.weekday() != 4:
            exp += timedelta(days=1)
        T = max((exp - today).days, 1) / 365
        k, d = _k_for_delta(spot, T, sig, 0.67 if key == "lazy" else 0.30, "C", step)
        b = {"qty": -1, "right": "C", "strike": float(k), "expiry": exp.strftime("%Y%m%d"), "dte": (exp - today).days,
             "iv": sig, "mid": round(pricing.bs_price(spot, k, T, 0.04, 0.0, sig, "C"), 2), "delta": round(d, 2)}
        return [a, b], 0, ("Buy ~80-delta LEAPS call / sell weekly ~67-delta ITM call" if key == "lazy"
                           else "Buy ~80-delta ~90 DTE call / sell ~30-delta ~30 DTE call")
    if key == "csp":
        return [leg(-1, "P", 0.20, 30)], 0, "Sell ~20-delta put, ~30 DTE (cash-secured)"
    if key == "collar":
        return [leg(1, "P", 0.30, 180), leg(-1, "C", 0.25, 180)], 100, "100 shares + buy ~30-delta put + sell ~25-delta call, ~6 months"
    if key == "jade":
        p = leg(-1, "P", 0.25, 45)
        c1 = leg(-1, "C", 0.25, 45)
        c2 = dict(c1, qty=1, strike=float(c1["strike"] + max(step, round(spot * 0.05 / step) * step)))
        T = c1["dte"] / 365
        c2["mid"] = round(pricing.bs_price(spot, c2["strike"], T, 0.04, 0.0, sig, "C"), 2)
        return [p, c1, c2], 0, "Sell a ~25-delta put and a ~25-delta call spread; credit above the call width, 39-60 DTE"
    if key == "calfly":
        a = leg(-1, "C", 0.30, 14)
        a["expiry"] = _friday_after(today, 14).strftime("%Y%m%d")
        a["dte"] = (_friday_after(today, 14) - today).days
        a["mid"] = round(pricing.bs_price(spot, a["strike"], a["dte"] / 365, 0.04, 0.0, sig, "C"), 2)
        b = leg(1, "C", 0.30, 28)
        b["strike"] = a["strike"]
        T = b["dte"] / 365
        b["mid"] = round(pricing.bs_price(spot, b["strike"], T, 0.04, 0.0, sig, "C"), 2)
        p1 = leg(-1, "P", 0.30, 14)
        p1.update(expiry=a["expiry"], dte=a["dte"])   # keep the ~30-delta PUT strike (a real double calendar)
        p1["mid"] = round(pricing.bs_price(spot, p1["strike"], p1["dte"] / 365, 0.04, 0.0, sig, "P"), 2)
        p2 = leg(1, "P", 0.30, 28)
        p2["strike"] = p1["strike"]
        p2["mid"] = round(pricing.bs_price(spot, p2["strike"], p2["dte"] / 365, 0.04, 0.0, sig, "P"), 2)
        return [a, b, p1, p2], 0, "Double calendar: sell ~14 DTE / buy ~28 DTE at the ~30-delta call and put strikes"
    if key == "back_ratio":
        return [leg(-1, "C", 0.40, 28), leg(2, "C", 0.20, 28)], 0, "Sell 1x ~40-delta call / buy 2x ~20-delta calls, 28 DTE"
    raise ValueError(f"unknown strategy {key}")


def _chain_mid(chain: dict, lg: dict) -> dict | None:
    exp = str(lg["expiry"])
    iso = f"{exp[:4]}-{exp[4:6]}-{exp[6:8]}"
    exps = chain.get("expiries") or {}
    best = None
    for k in exps:
        if best is None or abs((date.fromisoformat(k[:10]) - date.fromisoformat(iso)).days) < abs((date.fromisoformat(best[:10]) - date.fromisoformat(iso)).days):
            best = k
    if best is None:
        return None
    side = "calls" if lg["right"] == "C" else "puts"
    rows = (exps[best] or {}).get(side) or []
    if not rows:
        return None
    row = min(rows, key=lambda r: abs(float(r["strike"]) - float(lg["strike"])))
    return {"expiry": best.replace("-", "")[:8], "strike": float(row["strike"]), "mid": row.get("mid"),
            "bid": row.get("bid"), "ask": row.get("ask"), "iv": row.get("iv"), "delta": row.get("delta"),
            "stale": bool(row.get("stale"))}


def chain_settings(S: dict, OD) -> dict:
    """Chain settings for the Desk profile: the PV buckets plus the ITM diagonal's short (14-21 DTE) and LEAPS buckets
    and a ~10-21 DTE bucket for the Double Calendar's front legs, so every Desk strategy finds its own expiry."""
    S2 = OD.with_itm_buckets(S)
    b = dict(OD.cfg(S2).get("expiry_buckets") or {"near": [24, 45], "mid": [55, 95], "far": [110, 150]})
    b.setdefault("desk_short", [10, 21])
    return {**S2, "options": {**OD.cfg(S2), "expiry_buckets": b}}


def _exp8(lg: dict) -> str:
    return str(lg["expiry"]).replace("-", "")[:8]


def structure_problem(key: str, legs: list[dict]) -> str | None:
    """Why a built Desk strategy is not the trade it claims to be, else None (18 Dec 2026: MU legs all snapped to 900).
    Duplicate (expiry, strike, right) legs cancel or repeat; calendars / diagonals need front < back expiry; same-expiry
    spreads, ZEBRAs, ratios and lizards need distinct, correctly ordered strikes."""
    if not legs:
        return "no legs"
    seen = set()
    for lg in legs:
        k = (_exp8(lg), float(lg["strike"]), str(lg["right"]).upper()[:1])
        if k in seen:
            return (f"two legs share the same contract ({k[1]:g}{k[2]} {k[0]}): they would cancel or repeat, "
                    "because the chain had no separate strike / expiry for this leg")
        seen.add(k)

    def pick(right, sign, qty=None):
        return [lg for lg in legs if lg["right"] == right and (lg["qty"] > 0) == (sign > 0) and (qty is None or abs(lg["qty"]) == qty)]

    exps = {_exp8(lg) for lg in legs}
    if key in ("calfly", "lazy", "diagonal"):
        shorts, longs = [lg for lg in legs if lg["qty"] < 0], [lg for lg in legs if lg["qty"] > 0]
        if not shorts or not longs or max(_exp8(lg) for lg in shorts) >= min(_exp8(lg) for lg in longs):
            return "the front (short) and back (long) legs are not on different expiries (front must expire before back)"
        if key == "calfly":
            for r in ("C", "P"):
                sh, lo = pick(r, -1), pick(r, +1)
                if len(sh) != 1 or len(lo) != 1:
                    return "a double calendar needs one short and one long on each of the call and put side"
        return None
    if len(exps) != 1 and key != "collar":
        return "legs that should share one expiry landed on different expiries"
    if key in ("bull_call", "bull_zebra"):
        L, Sh = pick("C", +1), pick("C", -1)
        if len(L) != 1 or len(Sh) != 1 or not float(L[0]["strike"]) < float(Sh[0]["strike"]):
            return "the long call must sit below the short call"
    elif key == "bear_zebra":
        L, Sh = pick("P", +1), pick("P", -1)
        if len(L) != 1 or len(Sh) != 1 or not float(L[0]["strike"]) > float(Sh[0]["strike"]):
            return "the long puts must sit above the short put"
    elif key == "back_ratio":
        Sh, L = pick("C", -1), pick("C", +1)
        if len(L) != 1 or len(Sh) != 1 or not float(Sh[0]["strike"]) < float(L[0]["strike"]):
            return "the sold call (~40 delta) must sit below the two bought calls (~20 delta)"
    elif key == "jade":
        Sc, Lc, P = pick("C", -1), pick("C", +1), pick("P", -1)
        if len(Sc) != 1 or len(Lc) != 1 or len(P) != 1 or not float(Sc[0]["strike"]) < float(Lc[0]["strike"]):
            return "the Jade Lizard needs a short call below a long call, plus a short put"
    elif key == "collar":
        P, C = pick("P", +1), pick("C", -1)
        if len(P) != 1 or len(C) != 1 or not float(P[0]["strike"]) < float(C[0]["strike"]):
            return "the protective put must sit below the covered call"
    return None


# ------------------------------------------------------------------------------------------------ one ticker
def gate(key: str, gates: dict | None, vol: dict | None) -> dict | None:
    """The VIX rule a strategy carries, read on the decision snapshot: {status: pass | block | missing, text}. None = no rule."""
    from trading_hub.index import board as B
    from trading_hub.stocks import regime_gate
    if key == "jade":
        v = regime_gate.verdict(gates)
        return {"status": v["status"], "text": v["text"]}
    if key == "calfly":
        vix, term = (vol or {}).get("vix"), (vol or {}).get("term")
        rule = f"needs VIX under {CALFLY_VIX_MAX:.0f} and VIX/VIX3M under {B.TS_MAX:.2f} (Desk playbook)"
        if vix is None or term is None:
            return {"status": "missing", "text": f"VIX or VIX3M missing: {rule}. Shown, not passed."}
        ok = vix < CALFLY_VIX_MAX and term < B.TS_MAX
        return {"status": "pass" if ok else "block", "text": f"VIX {vix:.1f}, VIX/VIX3M {term:.3f}: {rule}."}
    return None


def saved_iv(st, ticker: str) -> dict | None:
    """The newest saved ATM IV of a ticker ({iv: percent, date}), or None."""
    with st.lock:
        r = st.con.execute("SELECT atm_iv, date FROM iv_hist WHERE ticker=? AND atm_iv IS NOT NULL ORDER BY date DESC LIMIT 1",
                           (ticker,)).fetchone()
    return {"iv": float(r[0]), "date": r[1]} if r else None


def _on_chain(lg: dict, chain: dict, today: date) -> bool:
    """Move a model leg to the nearest listed contract and its quote. False: no price there, so the leg stays a model."""
    q = _chain_mid(chain, lg)
    if not q or not q.get("mid"):
        return False
    iv = q.get("iv")
    lg.update(expiry=q["expiry"], strike=q["strike"], mid=round(float(q["mid"]), 2), src="TWS", bid=q.get("bid"),
              ask=q.get("ask"), stale=q.get("stale"), iv=(iv / 100 if iv and iv > 3 else iv) or lg["iv"],
              dte=(datetime.strptime(q["expiry"], "%Y%m%d").date() - today).days)
    if q.get("delta") is not None:
        lg["delta"] = round(float(q["delta"]), 2)
    return True


def profile(st, ticker: str, strategy: str | None = None, account: str | None = None, loop=None) -> dict:
    """Every Desk strategy built for one ticker: its TWS chain when connected, else a Black-Scholes chain badged MODELLED.
    `loop` is the app's event loop (the one TWS runs on): this runs in a worker thread, which has no loop of its own."""
    from trading_hub import snapshot
    from trading_hub.desk import book
    from trading_hub.index import conflicts
    from trading_hub.index.service import store_of
    from trading_hub.stocks import options_data as OD
    from trading_hub.stocks import options_screen as OS
    from trading_hub.stocks import options_structures as OB
    from trading_hub.stocks import quick_screen as QS
    from trading_hub.stocks.service import settings_for
    ticker = ticker.upper()
    if strategy is not None and strategy not in STRATEGIES:
        return {"status": "missing", "why": f"unknown strategy {strategy}", "ticker": ticker}
    S = settings_for(st.settings)
    df = QS.saved_bars(store_of(st), S, [ticker], (st.extras.get("stocks") or {}).get("scan")).get(ticker)
    if df is None:
        return {"status": "missing", "why": f"No saved daily bars for {ticker}: run Find ideas, or Update bars on the Quick screen if it is on a list", "ticker": ticker}
    try:
        snap = snapshot.get(st)
        gates, vol = snap.gates, snap.vol
    except Exception:  # noqa: BLE001 - the gates then read missing, never a pass
        log.exception("desk study: decision snapshot unavailable")
        gates, vol = None, {}
    cs = OS.classify(ticker, df, S, None, vol.get("vix"))
    if cs is None:
        return {"status": "missing", "why": f"Too few daily bars for {ticker}", "ticker": ticker}
    spot, spot_src = float(cs.close), f"{'saved before the close of' if df.attrs['before_close'] else 'close'} {cs.date}"
    iv = saved_iv(st, ticker)
    sig = ((iv or {}).get("iv") or cs.hv20 or 30.0) / 100
    chain, live, why_model = None, False, "TWS is not connected"
    if loop is not None and book.tws_connected(st):
        from trading_hub.stocks import data as D
        try:
            reader = D.reader_from_state(st, loop)
            if reader:
                chain = OD.tws_chain(ticker, chain_settings(S, OD), reader, spot, hv=cs.hv20 or sig * 100)
                live = True
                if chain.get("spot"):   # strikes and deltas belong to the price now, not to the last saved close
                    spot, spot_src = float(chain["spot"]), chain.get("spot_src") or spot_src
            else:
                why_model = "no TWS chain reader"
        except Exception as e:  # noqa: BLE001 - said on the badge
            chain, live, why_model = None, False, f"live chain failed: {type(e).__name__}: {e}"
    badge = {"kind": "live", "text": "Live TWS chain for this ticker"} if live else {
        "kind": "model", "text": f"MODELLED prices ({why_model}): Black-Scholes on "
                                 + (f"the saved IV of {iv['date']}" if iv else "20-day realised volatility" if cs.hv20 else "a 30% guess")
                                 + f", {sig * 100:.0f}%. Can't be staged."}
    today, acct = clock.us_date(), (account or "MGN").upper()
    reg = OD.iv_regime((iv or {}).get("iv"), cs.hv20, [], S, hv60=cs.hv60).get("regime")
    lead = [FROM_HUB[k] for k in OB.plan(cs.state, reg, cs.tier) if k in FROM_HUB]
    rows = [r for r in (_build(k, ticker, spot, sig, today, chain, live, acct, st, gates, vol, conflicts)
                        for k in [*lead, *(k for k in STRATEGIES if k not in lead)]) if r]
    return {"status": "ok", "ticker": ticker, "spot": round(spot, 2), "spot_src": spot_src, "chart_state": cs.state,
            "reasons": (cs.reasons or [])[:3], "iv_regime": reg, "badge": badge, "account": acct, "lead": lead,
            "selected": strategy or (lead[0] if lead else None) or rows[0]["key"], "strategies": rows,
            "basis": "Study rules from the Desk playbooks (heuristic). The hub tests only the bull call spread and the jade "
                     "lizard, and only on a model; the rest are reference."}


def _build(k: str, ticker: str, spot: float, sig: float, today: date, chain: dict | None, live: bool, acct: str, st,
           gates: dict | None, vol: dict, conflicts) -> dict | None:
    try:
        legs, shares, note = legs_for(k, spot, sig, today)
    except Exception:  # noqa: BLE001 - one structure that can't be built never hides the others
        log.exception("desk study: %s %s not built", ticker, k)
        return None
    quoted = sum(_on_chain(lg, chain, today) for lg in legs) if live and chain else 0
    for lg in legs:
        lg.setdefault("src", "model")
    problem = structure_problem(k, legs)
    entry = sum(lg["qty"] * (lg["mid"] or 0) for lg in legs)
    prof = payoff(legs, spot, entry, shares=shares, share_cost=spot)
    chk = conflicts.position_check(st.extras.get("positions"), st.settings, acct, ticker)
    found = conflicts.find_conflicts([dict(lg, tradingClass=ticker) for lg in legs], chk, False)
    sm = smsf.check(ticker, legs, st.settings) if acct == "SMSF" else None
    vix_gate = gate(k, gates, vol)   # a failed VIX gate only warns: the ticket can still go (his choice, 22 Dec 2026)
    stop = (problem or (f"SMSF: {sm.get('note')}" if sm and sm.get("status") == "Blocked" else None)
            or next((c.text for c in found if c.blocking), None)
            or ("includes 100 shares: stage the option legs yourself in TWS" if shares else None))
    return {"key": k, "name": STRATEGIES[k], "note": note, "legs": legs, "shares": shares,
            "basis": "hub rule" if k in HUB_RULE else "reference", "net": round(entry, 2), "net_usd": round(entry * MULT, 0),
            "profile": prof, "nat": quotes.at_fill(legs, entry * MULT, None if prof.get("max_loss") is None else -prof["max_loss"],
                                                   prof.get("max_profit"), shares=shares, share_cost=spot),
            "smsf": sm, "conflicts": [c.text for c in found], "clash_status": chk.status, "gate": vix_gate,
            "problem": problem, "stop": stop, "price_source": "LIVE" if live and quoted == len(legs) else "MODELLED"}
