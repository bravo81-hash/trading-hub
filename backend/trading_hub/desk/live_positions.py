"""Visual Lab live-positions bridge (19 Dec 2026). Read-only.

Turns the hub's cached PositionsCache (Risk inputs priced by the risk model, plus the Manage plans) into the
shape the Desk HTML Visual Lab draws. It never talks to TWS, never fetches a chain and never touches staging:
it only reads what the positions / risk loops already stored. Account names are the hub's aliases (MGN / SMSF);
anything that looks like a raw IBKR account ID is masked before it leaves.
"""
from __future__ import annotations

import logging
import math
import re
from datetime import date
from functools import reduce

from trading_hub.risk.inputs import ACCOUNT_ID

log = logging.getLogger(__name__)



def _safe_alias(a) -> str | None:
    if a is None:
        return None
    s = str(a)
    return ACCOUNT_ID.sub("[account]", s)


def _safe_text(s) -> str | None:
    if s is None:
        return None
    return ACCOUNT_ID.sub("[account]", str(s))


def _num(x):
    try:
        if x is None:
            return None
        f = float(x)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def lots_of(legs: list[dict]) -> int:
    """Normalised lot count: the GCD of the absolute leg quantities, so +1/-2/+1 = 1 lot and +2/-4/+2 = 2."""
    qs = []
    for lg in legs or []:
        q = _num(lg.get("qty"))
        if q:
            qs.append(abs(int(round(q))))
    qs = [q for q in qs if q > 0]
    if not qs:
        return 1
    return max(1, reduce(math.gcd, qs))


def _dte(expiry, today: date) -> int | None:
    if not expiry:
        return None
    try:
        return (date.fromisoformat(str(expiry)[:10]) - today).days
    except ValueError:
        return None


def strategy_key(strategy, name, legs: list[dict]) -> str:
    """One of pmcc, zebra, lizard, 111, bwb, calendar, wheel, exdiv (or other)."""
    text = f"{strategy or ''} | {name or ''}".upper()
    legs = legs or []
    calls = [l for l in legs if str(l.get("right") or "").upper().startswith("C")]
    puts = [l for l in legs if str(l.get("right") or "").upper().startswith("P")]
    q = lambda l: _num(l.get("qty")) or 0.0

    # 1-1-1 / 1-1-2 trap: one long put above one short put, plus 1 or 2 further-OTM short puts
    trap_struct = False
    if len(puts) == 3 and not calls and sum(1 for l in puts if q(l) > 0) == 1:
        lp = [l for l in puts if q(l) > 0][0]
        sp = sorted([l for l in puts if q(l) < 0], key=lambda l: -float(l.get("strike") or 0))
        if len(sp) == 2 and float(lp.get("strike") or 0) > float(sp[0].get("strike") or 0):
            trap_struct = True
    if re.search(r"1-1-[12]|\b11[12]\b|TRAP", text) or trap_struct:
        return "111"
    if "EXDIV" in text.replace("-", "").replace(" ", "") or "DIVIDEND" in text:
        return "exdiv"
    if "ZEBRA" in text:
        return "zebra"
    # ZEBRA by structure: 2 long / 1 short, same right, same expiry
    if len(legs) == 2 and len({str(l.get("expiry"))[:10] for l in legs}) == 1 and (len(calls) == 2 or len(puts) == 2):
        lg = [l for l in legs if q(l) > 0]
        sh = [l for l in legs if q(l) < 0]
        # longs must sit in the money of the short (calls below it, puts above it): the same 2:1 shape with
        # the longs further out of the money is a back-ratio, not a ZEBRA
        k = lambda l: float(l.get("strike") or 0)
        itm = lg and sh and ((len(calls) == 2 and k(lg[0]) < k(sh[0])) or (len(puts) == 2 and k(lg[0]) > k(sh[0])))
        if itm and abs(q(lg[0])) == 2 * abs(q(sh[0])):
            return "zebra"
    if "LIZARD" in text:
        return "lizard"
    if "BWB" in text or re.search(r"\bA14\b|\bF49\b", text):
        return "bwb"
    # BWB by structure: +1 / -2 / +1 puts (or calls), same expiry
    if len(legs) == 3 and len({str(l.get("expiry"))[:10] for l in legs}) == 1 and (len(puts) == 3 or len(calls) == 3):
        qs = sorted(int(round(q(l))) for l in legs)
        g = lots_of(legs)
        if [x // g for x in qs] == [-2, 1, 1]:
            return "bwb"
    exps = {str(l.get("expiry"))[:10] for l in legs}
    # Put diagonal (different strikes across 2 expiries): neither a calendar nor a call PMCC. Checked before the
    # name so a trade named "Put Diagonal" is not drawn on the call PMCC chart (Grok, 19 Dec 2026).
    if len(puts) == 2 and not calls and len(exps) == 2:
        lp_legs = [p for p in puts if q(p) > 0]
        sp_legs = [p for p in puts if q(p) < 0]
        if len(lp_legs) == 1 and len(sp_legs) == 1 and _num(lp_legs[0].get("strike")) != _num(sp_legs[0].get("strike")):
            return "other"
    if re.search(r"PMCC|DIAGONAL|LAZY", text) and calls:
        return "pmcc"
    if re.search(r"CALENDAR|\bCAL\b|TIMEEDGE|TIME EDGE|FLYAGONAL|DOUBLE CAL|\bTE\b", text):
        return "calendar"
    # PMCC by structure: one long call expiring after one short call
    if len(calls) == 2 and not puts and len(exps) == 2:
        lc = [c for c in calls if q(c) > 0]
        sc = [c for c in calls if q(c) < 0]
        # different strikes = diagonal (PMCC); the same strike is a calendar
        if len(lc) == 1 and len(sc) == 1 and str(lc[0].get("expiry"))[:10] > str(sc[0].get("expiry"))[:10] \
                and _num(lc[0].get("strike")) != _num(sc[0].get("strike")):
            return "pmcc"
    if len(legs) >= 2 and len(exps) >= 2:
        return "calendar"
    if re.search(r"WHEEL|\bCSP\b|COVERED|SHORT PUT", text):
        return "wheel"
    if len(legs) == 1 and q(legs[0]) < 0:
        return "wheel"
    # lizard by structure: short put + short call + long call
    if len(puts) == 1 and q(puts[0]) < 0 and len(calls) == 2 and len([c for c in calls if q(c) < 0]) == 1 \
            and len([c for c in calls if q(c) > 0]) == 1:
        return "lizard"
    return "other"  # e.g. a same-expiry call vertical: not a PMCC, so the Visual Lab won't draw it as one


def _leg_source(lg: dict, raw_lg: dict | None, demo: bool) -> str:
    mark = (raw_lg or {}).get("mark") or {}
    if lg.get("mid") is None and mark.get("mid") is None:
        return "missing"
    if demo or mark.get("quote") == "demo":
        return "demo"
    src = lg.get("price_src") or mark.get("src")
    quote = mark.get("quote")
    if src:
        return str(src)
    if quote and quote != "live":
        return str(quote)
    return "TWS" if lg.get("iv_src") == "TWS" else "saved"


def live_positions(st) -> dict:
    """Payload for GET /api/desk/live-positions. Never raises: any failure is an honest empty answer."""
    from trading_hub import workspaces as W
    from trading_hub.core import clock

    empty = {"status": "empty", "as_of": None, "spot_live": False, "demo": False, "tws_connected": False,
             "source": None, "trades": [], "why": None}
    try:
        tws_up = bool(W.tws_status(st).get("connected"))
    except Exception:  # noqa: BLE001
        tws_up = False
    empty["tws_connected"] = tws_up
    try:
        pos = W.positions(st)
    except Exception as e:  # noqa: BLE001
        log.warning("desk live-positions: positions cache unreadable (%s)", type(e).__name__)
        return {**empty, "why": "Positions could not be read from the hub cache."}
    if not pos or pos.get("status") != "ok" or not pos.get("trades"):
        return {**empty, "why": "No positions loaded yet: connect TWS (read-only) and refresh Positions / Risk."}

    demo = bool(pos.get("demo"))
    today = clock.us_date()
    # Manage rows carry the exact flags and plan text Index / Stocks -> Manage show (same ids).
    rows: dict[str, dict] = {}
    try:
        reg = W.regime(st)
    except Exception:  # noqa: BLE001
        reg = None
    for item in pos.get("trades") or []:
        g = item.get("graph") or {}
        tr = g.get("trade") or {}
        raw = item.get("raw") or {}
        tid = tr.get("id") or raw.get("id")
        if tid is None:
            continue
        und = str(tr.get("underlying") or raw.get("underlying") or "").upper()
        is_index = und in W.INDEX_UNDERLYINGS  # same split as Manage
        legs_pub = tr.get("legs") or []
        raw_legs = raw.get("legs") or []
        raw_by = {}
        for rl in raw_legs:
            raw_by[(float(rl.get("strike") or 0), str(rl.get("right") or "")[:1].upper(), str(rl.get("expiry"))[:10])] = rl
        legs = []
        for lg in legs_pub or raw_legs:
            k = (float(lg.get("strike") or 0), str(lg.get("right") or "")[:1].upper(), str(lg.get("expiry"))[:10])
            rl = raw_by.get(k)
            mark = lg.get("mid") if lg.get("mid") is not None else ((rl or {}).get("mark") or {}).get("mid")
            legs.append({
                "qty": _num(lg.get("qty")), "strike": _num(lg.get("strike")),
                "right": str(lg.get("right") or "")[:1].upper(), "expiry": str(lg.get("expiry") or "")[:10] or None,
                "dte": _dte(lg.get("expiry"), today),
                "entry": _num(lg.get("open_price")), "mark": _num(mark),
                "mark_source": _leg_source({**lg, "mid": mark}, rl, demo),
            })
        dtes = [l["dte"] for l in legs if l["dte"] is not None]
        dte = min(dtes) if dtes else None
        p = (pos.get("plans") or {}).get(tid)
        eff_state, eff_why = "ok", ""
        if reg is not None:
            try:
                eff = W.effective(reg, "index" if is_index else "stocks")
                eff_state = eff["state"] if eff["state"] != "missing" else "ok"
                eff_why = eff["why"]
            except Exception:  # noqa: BLE001
                pass
        try:
            flags = W._flags(p, dte, eff_state, eff_why)
        except Exception:  # noqa: BLE001
            flags = []
        plan = (p or {}).get("plan") or {}
        basis = tr.get("basis")
        spot_live = bool(tws_up and not demo and basis == "live")
        open_net = None
        if legs and all(l["entry"] is not None and l["qty"] is not None for l in legs):
            open_net = round(sum(l["qty"] * l["entry"] for l in legs) * 100, 2)
        mark_net = None
        if legs and all(l["mark"] is not None and l["qty"] is not None for l in legs):
            mark_net = round(sum(l["qty"] * l["mark"] for l in legs) * 100, 2)
        gk = g.get("greeks") or {}
        strategy = tr.get("strategy") or raw.get("strategy")
        name = tr.get("name") or raw.get("name")
        rows[str(tid)] = {
            "trade_id": str(tid), "name": _safe_text(name), "underlying": und,
            "workspace": "index" if is_index else "stocks",
            "account": _safe_alias(tr.get("account") or raw.get("account")),
            "strategy": _safe_text(strategy) or "Unclassified",
            "strategy_key": strategy_key(strategy, name, legs),
            "lots": lots_of(legs),
            "dte": dte, "dit": tr.get("dit_now"),
            "spot": _num(tr.get("spot") if tr.get("spot") is not None else g.get("spot")),
            "spot_live": spot_live, "basis": basis, "demo": demo,
            "open_net": open_net, "mark_net": mark_net,
            "pnl_now": _num(tr.get("pnl_now")), "pnl_pct": _num(tr.get("total_pct")),
            "margin": _num(tr.get("margin")),
            "greeks": {k: (round(v, 4) if (v := _num(gk.get(k))) is not None else None)
                       for k in ("delta", "gamma", "theta", "vega")},
            "flags": [{"kind": f.get("kind"), "tone": f.get("tone"), "text": _safe_text(f.get("text"))} for f in flags],
            "plan_summary": _safe_text(" · ".join(x for x in (plan.get("label"), plan.get("why")) if x)) or None,
            "legs": legs,
        }
    trades = list(rows.values())
    any_live = any(t["spot_live"] for t in trades)
    return {"status": "ok" if trades else "empty", "as_of": pos.get("as_of"), "spot_live": any_live,
            "demo": demo, "tws_connected": tws_up, "source": _safe_text(pos.get("source")),
            "trades": trades, "why": None if trades else "No open trades in the hub's Risk book."}
