"""F2: F49, the far-OTM put tent. Ported from OD `desk/f49.py` (shape and card unchanged).

A put broken-wing butterfly 1/-2/1 whose shorts sit one at-the-money straddle below the index (about 0.8 sd), at the
Friday expiry nearest 49 days. The wings are in straddle units too: upper long UP_X above the shorts, lower long LOW_X below.

The card is what was tested on 9 Nov 2026, nothing more: +7% target, exit on a close below the shorts, out at 14 DTE,
never adjusted, Friday entries, at most CAP ids a ticker, the A14 readiness size. That test (SPX, 2009-2026, skew refitted
on 18 recorded days) made +4.6% a year with a 10.5% drawdown: heuristic, the edge is thin. Priced off the fetched chain's
own quotes. Read-only: a reference, not an order.
"""
from __future__ import annotations

import numpy as np

from trading_hub.review import a14_scoring as rules
from trading_hub.review.backtest import put_price

from . import a14

SHORT_X, UP_X, LOW_X = 1.0, 0.2375, 0.3575  # in straddles: shorts below spot, upper long above the shorts, lower long below
SHORTS = (0.9, 1.0, 1.1)  # the candidates shown: a little nearer, the rule, a little further
TARGET, TIME_DTE, CAP = 7.0, 7, 4  # time stop 14 -> 7 DTE: 7 beat 14 in both halves (research/exits_bt, 5 Dec 2026)
WORST_NAV = 7.5  # an id's worst case at full size, % of NAV: the size the test used (the A14 rule's)
W = np.array([1.0, -2.0, 1.0])


# from: OD desk/f49.py:23
def straddle(sb: dict, expiry: str):
    """(strike, price): the call and put mids at the strike nearest the forward."""
    rows = [r for r in sb["rows"] if r["expiry"] == expiry and r.get("mid")]
    F = next((r["fwd"] for r in rows if r.get("fwd")), sb["spot"])
    both: dict = {}
    for r in rows:
        both.setdefault(r["strike"], {})[r["right"]] = r["mid"]
    ks = [k for k, v in both.items() if "C" in v and "P" in v]
    if not ks:
        return None, None
    k = min(ks, key=lambda x: abs(x - F))
    return k, both[k]["C"] + both[k]["P"]


# from: OD desk/f49.py:37
def candidate(sym, sb, sm, expiry, em, x):
    """One tent with its shorts x straddles below spot, priced on the chain's quotes (the smile where a quote is missing)."""
    S, ks = sb["spot"], sm["strikes"]

    def near(v):
        return min(ks, key=lambda k: abs(k - v))
    short = near(S - x * em)
    upper, lower = near(short + UP_X * em), near(short - LOW_X * em)
    reach = short - LOW_X * em >= ks[0] - 1e-9
    if not (lower < short < upper) or short - lower < upper - short:
        return None
    K, F, T = np.array([upper, short, lower], float), sm["F"], sm["T"]
    ivs = a14.iv_at(sm, K)
    q = {r["strike"]: r for r in sb["rows"] if r["expiry"] == expiry and r["right"] == "P"}
    model = put_price(F, K, T, ivs)
    mids = [q.get(k, {}).get("mid") for k in K]
    quoted = all(m for m in mids)
    px = np.array(mids, float) if quoted else model
    credit = -float((px * W).sum())
    nat = None
    if all(q.get(k, {}).get("bid") and q.get(k, {}).get("ask") for k in K):
        nat = -(q[upper]["ask"] - 2 * q[short]["bid"] + q[lower]["ask"])  # longs at the ask, shorts at the bid
    U, L = upper - short, short - lower
    if max(L - U - credit, -credit) < a14.MIN_RISK:
        return None   # priced as free money: a bad quote or smile, never a trade to size
    risk = max(L - U - credit, -credit) * 100
    off = float((model * W).sum()) + credit  # the quotes against the smile model, so the curves start at 0

    def val(f, t, bump=0.0):
        return float((put_price(f, K, max(t, 1e-6), ivs + bump) * W).sum())

    def pnl(f, t, bump=0.0):
        return (val(f, t, bump) - val(F, T)) * 100
    h, fs = F * 5e-4, F * short / S
    t14 = TIME_DTE / 365
    xs = sorted({float(v) for v in np.linspace(lower - 1.5 * L, S * 1.04, 61)} | {float(upper), float(short), float(lower)})
    return {"sym": sym, "x": x, "expiry": expiry, "dte": sm["dte"], "upper": upper, "short": short, "lower": lower, "U": U, "L": L,
            "below_pct": round(100 * (short / S - 1), 2), "credit": round(credit, 2),
            "credit_nat": None if nat is None else round(nat, 2), "quoted": quoted, "model_gap": round(off, 2), "risk": round(risk),
            "credit_pct": round(100 * credit * 100 / risk, 1), "delta": round((val(F + h, T) - val(F - h, T)) / (2 * h) * 100, 2),
            "theta": round((val(F, T - 1 / 365) - val(F, T)) * 100, 1), "vega": round((val(F, T, 0.01) - val(F, T)) * 100, 1),
            "at_shorts": {"now": round(pnl(fs, T)), "wk2": round(pnl(fs, T - 14 / 365)), "wk2_iv5": round(pnl(fs, T - 14 / 365, 0.05)),
                          "d14": round(pnl(fs, t14))},
            "target_usd": round(risk * TARGET / 100), "reach": reach,
            "curve": {"xs": [round(v, 1) for v in xs], "now": [round(pnl(F * v / S, T)) for v in xs],
                      "d14": [round(pnl(F * v / S, t14)) for v in xs],
                      "exp": [round((float((np.maximum(K - v, 0) * W).sum()) + credit) * 100) for v in xs]},
            "legs": a14.legs(sm["cls"] or sym, expiry, K)}


# from: OD desk/f49.py:75
def scan(blob: dict | None, sizes: dict, nav: float | None) -> dict:
    """{ticker: {expiry, straddle, cands, note}} off the fetched chain. sizes: readiness size per ticker; nav: smaller NAV, US$."""
    out = {}
    for sym in ("SPX", "RUT"):
        sb = ((blob or {}).get("symbols") or {}).get(sym)
        if not sb:
            out[sym] = {"note": "No chain fetched for this ticker."}
            continue
        sms = a14.smiles(sb)
        e = a14.expiry_for(sms)
        if not e:
            out[sym] = {"note": f"No Friday expiry in {rules.DTE_LO}–{rules.DTE_HI} DTE on the fetched chain."}
            continue
        k, em = straddle(sb, e)
        if not em:
            out[sym] = {"note": "No at-the-money call and put quotes on that expiry: fetch the chain with the market open."}
            continue
        size = sizes.get(sym)
        cands = [c for c in (candidate(sym, sb, sms[e], e, em, x) for x in SHORTS) if c]
        for c in cands:
            full = int(nav * WORST_NAV / 100 / c["risk"]) if nav and c["risk"] > 0 else None
            c["lots_full"] = full
            c["lots"] = (None if full is None or size is None
                         else int(nav * WORST_NAV / 100 * a14.STEP_SIZE.get(size, 0.0) / c["risk"]))
            c["rule"] = c["x"] == SHORT_X
        short_reach = [c for c in cands if not c["reach"]]
        out[sym] = {"spot": sb["spot"], "expiry": e, "dte": sms[e]["dte"], "straddle": round(em, 2), "straddle_k": k,
                    "em_pct": round(100 * em / sb["spot"], 2), "size": size, "cands": cands,
                    "note": ("The fetched chain stops above the lower long: fetch the chain again." if short_reach or not cands else None)}
    return out


def card() -> dict:
    return {"target": TARGET, "time_dte": TIME_DTE, "cap": CAP, "worst_nav": WORST_NAV, "short_x": SHORT_X, "up_x": UP_X,
            "low_x": LOW_X, "entry_dte": rules.ENTRY_DTE, "dte_lo": rules.DTE_LO, "dte_hi": rules.DTE_HI,
            "validated": False, "basis": "one backtest (SPX 2009-2026, skew fitted on 18 recorded days): heuristic"}
