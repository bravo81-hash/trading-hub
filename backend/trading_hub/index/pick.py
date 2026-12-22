"""F8: today's pick. Which structure (put calendar = time spread, or A14 put BWB = single expiry) on which index
(SPX or RUT) has the better edge right now. Ported from OD `desk/pick.py`.

Both structures are priced from the same TWS chain (the A14 scanner's), with the same smile, exit horizon and odds
(lognormal at the chosen vol), so their expected returns are comparable (model). On top of that come your own rules and
record: calendars need VIX/VIX3M below 0.90 and the H4 gates; A14 reads the index against its 20-day average and your
A14 results in each case (C7 journal). The model edge is ranked per day held.

Inputs are passed in (chain blob, journal rows, evidence trades, backtest result, VIX9D/VIX), so this module reads nothing.
"""
from __future__ import annotations

import math

import numpy as np

from trading_hub.review.backtest import put_price

from . import a14

IVTS_LINE = 0.834  # your own calendar record is still split here (context only)
CAL_MAX_IVTS = 0.90  # calendar gate from the backtest


# from: OD desk/a14.py:411 (stats; rows from the C7 journal instead of a second ONE read)
def a14_stats(rows: list[dict], trends: dict) -> dict:
    """Closed A14 trades: return per day by entry DTE, and by trend at entry (above/below the 20-day average)."""
    closed = [r for r in rows or [] if r.get("strategy") == "A14" and not r.get("open") and r.get("ret") is not None]
    by_b: dict = {}
    by_t: dict = {"above": [], "below": []}
    for t in closed:
        dit = max(t.get("dit") or 1, 1)
        b = a14.bucket(t.get("dte0"))
        if b:
            by_b.setdefault(b, []).append((t["ret"], dit))
        if t.get("vs20") is not None:
            by_t["above" if t["vs20"] > 0 else "below"].append(t["ret"])
    out_b = {b: {"n": len(v), "ret": sum(r for r, _ in v) / len(v), "dit": sum(d for _, d in v) / len(v),
                 "per_day": sum(r / d for r, d in v) / len(v)} for b, v in by_b.items()}
    out_t = {k: {"n": len(v), "ret": sum(v) / len(v) if v else None} for k, v in by_t.items()}
    return {"by_dte": out_b, "by_trend": out_t, "n": len(closed), "now": trends}


def typical_hold(stats: dict) -> dict:
    """Average days held of your closed A14s per entry-DTE bucket (two or more trades)."""
    return {b: v["dit"] for b, v in (stats.get("by_dte") or {}).items() if v["n"] >= 2}


# from: OD desk/pick.py:31
def calendars(blob: dict | None, sym, rv=None, exit_days=14, vol_basis="rv20", top=10) -> list[dict]:
    """Put calendars (short front, long back, same strike) on the A14 chain, scored like the BWBs."""
    sb = ((blob or {}).get("symbols") or {}).get(sym)
    if not sb:
        return []
    S0, step = sb["spot"], a14.GRID[sym]["step"]
    sms = a14.smiles(sb)
    exps = sorted((e for e in sms if 7 <= sms[e]["dte"] <= 50), key=lambda e: sms[e]["dte"])
    out = []
    for f in exps:
        fs = sms[f]
        backs = [e for e in sms if fs["dte"] + 6 <= sms[e]["dte"] <= fs["dte"] + 60]
        atm_k = round(fs["F"] / step) * step
        for b in backs:
            bs_ = sms[b]
            for k in (atm_k, atm_k - step, atm_k - 2 * step):
                if k not in fs["strikes"] or k not in bs_["strikes"]:
                    continue
                ivf, ivb = float(a14.iv_at(fs, k)), float(a14.iv_at(bs_, k))
                pf = float(put_price(fs["F"], k, fs["T"], ivf))
                pb = float(put_price(bs_["F"], k, bs_["T"], ivb))
                debit = pb - pf
                if debit <= 0.05:
                    continue
                h = min(exit_days, max(fs["dte"] - 1, 1))
                atm = float(a14.iv_at(fs, fs["F"]))
                sd_h = atm * math.sqrt(h / 365)
                x = np.linspace(-4 * sd_h, 3 * sd_h, 71)
                Fh = fs["F"] * np.exp(x)
                Tf, Tb = max(fs["T"] - h / 365, 1e-6), max(bs_["T"] - h / 365, 1e-6)

                def value(F, dv=0.0, bs_=bs_, fs=fs, k=k, Tb=Tb, Tf=Tf, ivb=ivb, ivf=ivf):
                    return put_price(F * bs_["F"] / fs["F"], k, Tb, ivb + dv) - put_price(F, k, Tf, ivf + dv)

                pnl_h = (value(Fh) - debit) * 100
                sig = {"rv20": rv or atm * 0.8, "iv": atm}.get(vol_basis, atm)
                sig_h = sig * math.sqrt(h / 365)
                w = np.exp(-0.5 * ((x + 0.5 * sig_h ** 2) / sig_h) ** 2)
                w /= w.sum()
                e_h = float(pnl_h @ w)
                risk = debit * 100
                t_now = (float(put_price(bs_["F"], k, bs_["T"] - 1 / 365, ivb) - put_price(fs["F"], k, fs["T"] - 1 / 365, ivf)) - debit) * 100
                vega = (float(put_price(bs_["F"], k, bs_["T"], ivb + 0.01) - put_price(fs["F"], k, fs["T"], ivf + 0.01)) - debit) * 100
                i1 = int(np.argmin(np.abs(x + sd_h)))
                ivdrop = float(((value(Fh, -0.02) - debit) * 100) @ w)
                cls = fs["cls"] or sym
                out.append({"structure": "calendar", "sym": sym, "front": f, "back": b, "fdte": fs["dte"], "bdte": bs_["dte"],
                            "strike": k, "strike_pct": 100 * (k / S0 - 1), "debit": round(debit, 2), "risk": round(risk), "h": h,
                            "exp_h": round(e_h), "exp_risk": 100 * e_h / risk, "exp_day": 100 * e_h / risk / h,
                            "pop_h": float((pnl_h > 0) @ w), "theta": round(t_now, 2), "vega": round(vega, 2),
                            "down1sd_h": round(float(pnl_h[i1])), "iv_drop2": round(ivdrop), "contango": 100 * (ivb - ivf),
                            "label": f"{sym} {int(k)}P {f[4:6]}/{f[6:]} → {b[4:6]}/{b[6:]}",
                            "legs": [{"qty": -1, "right": "P", "strike": float(k), "expiry": f, "tradingClass": cls},
                                     {"qty": 1, "right": "P", "strike": float(k), "expiry": b, "tradingClass": bs_["cls"] or sym}]})
    out.sort(key=lambda c: -c["exp_day"])
    return out[:top]


# from: OD desk/pick.py:89
def bwbs(blob, sym, rv=None, typical=None, exit_days=14, vol_basis="rv20", top=10) -> list[dict]:
    res = a14.scan(blob, rv={sym: rv}, typical=typical, symbols=(sym,), exit_days=exit_days, vol_basis=vol_basis)
    cs = [c for c in res.get("candidates", []) if c["usual"]] or res.get("candidates", [])
    for c in cs:
        c["structure"] = "bwb"
        c["exp_day"] = c["exp_risk"] / max(c["h"], 1)
        c["label"] = f"{sym} {int(c['upper'])}/{int(c['short'])}/{int(c['lower'])} {c['expiry'][4:6]}/{c['expiry'][6:]}"
    cs.sort(key=lambda c: -c["exp_day"])
    return cs[:top]


# from: OD desk/pick.py:100
def calendar_record(evidence_trades: list[dict]) -> dict:
    """Your calendar-family trades split at VIX/VIX3M 0.834."""
    out = {}
    for side, test in (("above", lambda v: v > IVTS_LINE), ("below", lambda v: v <= IVTS_LINE)):
        t = [x for x in evidence_trades or [] if x.get("vix_vix3m") is not None and test(x["vix_vix3m"])]
        out[side] = {"n": len(t), "win": sum(1 for x in t if x["pnl"] > 0) / len(t) if t else None,
                     "pnl": sum(x["pnl"] for x in t), "avg": sum(x["pnl"] for x in t) / len(t) if t else None}
    return out


# from: OD desk/pick.py:110
def cal_band_odds(ivts, backtest: dict | None) -> str:
    """Backtest line for today's VIX/VIX3M step (TimeEdge card exits), or '' when the backtest hasn't run."""
    fine = ((backtest or {}).get("cal") or {}).get("fine") or []
    b = next((x for x in fine if ivts is not None and x["lo"] <= ivts < x["hi"]), None)
    return (f": since 2009, calendars entered at {b['lo']:.2f}–{min(b['hi'], 9):.2f} averaged {b['avg']:+.1f}% of the debit, "
            f"{round(100 * b['win'])}% winners ({b['n']}, model)") if b else ""


def _fmt(v, f):
    return "–" if v is None else format(v, f)


# from: OD desk/pick.py:121 (inputs passed in; a missing reading is shown as unknown, never as a pass)
def today(blob: dict | None, *, ivts: float | None, front: float | None, stats: dict, evidence_trades: list[dict],
          gates: dict, rv: dict, backtest: dict | None = None, exit_days=14, vol_basis="rv20", with_calendars: bool = True) -> dict:
    """``with_calendars``: False while they are paused. ``front``: VIX9D/VIX; ``gates``: {sym: [H4 gates]}; ``rv``: {sym: 20-day realised}; ``stats``: a14_stats()."""
    if not blob:
        return {"error": "No chain yet: press Fetch chain on the A14 scanner (TWS must be connected)."}
    cal_rec = calendar_record(evidence_trades)
    typical = typical_hold(stats)
    cells = []
    for sym in ("SPX", "RUT"):
        tr = (stats.get("now") or {}).get(sym) or {}
        vs = tr.get("vs_sma20")
        up = None if vs is None else vs > 0
        b = bwbs(blob, sym, rv.get(sym), typical, exit_days, vol_basis)
        c = calendars(blob, sym, rv.get(sym), exit_days, vol_basis) if with_calendars else []
        bt = (stats.get("by_trend") or {}).get("above" if up else "below") or {"n": 0, "ret": None}
        calm = ivts is not None and IVTS_LINE < ivts < CAL_MAX_IVTS  # below the 20-day average doesn't count against an A14 here
        rec = f"your A14s averaged {bt['ret']:.1f}% ({bt['n']} trades) entered like this" if bt.get("ret") is not None else "no closed A14s entered like this yet"
        trend_txt = ("trend unknown (no index history)" if up is None
                     else f"{sym} {'above' if up else 'below'} its average ({vs:+.1f}%): {rec}")
        checks_b = [{"ok": None if up is None else (up or calm), "text": f"Short-term trend (20-day): {trend_txt}"
                     + ("" if up in (None, True) else "; with VIX/VIX3M 0.834–0.90 this was among the model's best A14 cells since 2009"
                        if calm else "; outside a normal term structure (0.834–0.90) the model lost on average")}]
        if front is not None:
            hot = front >= 0.90 and ivts is not None and ivts < 0.90
            checks_b.append({"ok": not hot, "text": f"VIX9D/VIX {front:.3f}: " + (
                "front of the curve elevated (0.90+): A14s entered like this did worse in every split since 2011 (model); readiness steps A14 down one"
                if hot else "front of the curve calm (under 0.90)" if front < 0.90 else "at 0.90+, but the term-structure rule already covers it")})
        side = "above" if ivts is not None and ivts > IVTS_LINE else "below"
        checks_c = [{"ok": None if ivts is None else ivts < CAL_MAX_IVTS,
                     "text": f"VIX/VIX3M {_fmt(ivts, '.3f')} {'below' if ivts is not None and ivts < CAL_MAX_IVTS else 'at or above' if ivts is not None else 'vs'} 0.90"
                             f"{cal_band_odds(ivts, backtest)}; your own calendars {'above' if side == 'above' else 'at or below'} 0.834: "
                             f"${cal_rec[side]['pnl']:,.0f} over {cal_rec[side]['n']} trades"}]
        for g in gates.get(sym) or []:
            bad = [f"{c['label']} ({c['value']})" for c in g["checks"] if c["ok"] is not True]
            checks_c.append({"ok": g["pass"], "text": f"{g['name']} rules pass" if g["pass"] else f"{g['name']} rules "
                             f"{'fail' if g['pass'] is False else 'not all known'}: " + "; ".join(bad)})
        for struct, lst, checks in (("bwb", b, checks_b), *([("calendar", c, checks_c)] if with_calendars else [])):
            passed = sum(1 for x in checks if x["ok"] is True)
            cells.append({"sym": sym, "structure": struct, "best": lst[0] if lst else None, "alts": lst[1:4],
                          "checks": checks, "checks_ok": passed == len(checks), "checks_passed": passed, "checks_n": len(checks)})
    ranked = sorted([x for x in cells if x["best"]],
                    key=lambda x: (x["checks_ok"], x["checks_passed"] / max(x["checks_n"], 1), x["best"]["exp_day"]), reverse=True)
    pick = ranked[0] if ranked else None
    for i, x in enumerate(ranked):
        x["rank"] = i + 1
    return {"ivts": ivts, "front": front, "trend": stats.get("now"), "cells": cells,
            "pick": pick and {"sym": pick["sym"], "structure": pick["structure"], "checks_ok": pick["checks_ok"]},
            "chain_ts": blob.get("ts"), "exit_days": exit_days, "vol_basis": vol_basis, "cal_record": cal_rec,
            "a14_trend": stats.get("by_trend"), "model": True}
