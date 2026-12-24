"""Warnings on positions already held (12 Dec 2026, Bhavik's pick #3 from the Options Live Trading Desk review).

Three checks, warnings only: they change no Session or Index verdict, size, gate or held status.

- `roll_gate`: a proposed roll is worth it only if its credit adds at least 1% a month on the capital at risk:
  roll credit ÷ risk per share ÷ months added. Below that: "roll doesn't pay; close or hold".
- `earnings_flag`: an earnings date falls on or before a short leg's expiry.
- `exdiv_flag`: a short call whose extrinsic value is below the dividend + $0.05 with an ex-date before it expires can be
  assigned early (the call owner exercises to collect the dividend).

Inputs are data the hub already has: IBKR marks from the last risk cycle, earnings and dividends from the last structurer
run (or the dividend cache). Nothing here fetches. Missing data stays missing, never a silent "fine".
The 1%/month threshold and the $0.05 buffer are judgement (from the strategy playbooks), not backtested.
"""
from __future__ import annotations

import json
from datetime import date

ROLL_MIN_PCT_MONTH = 1.0
EXDIV_BUFFER = 0.05
DAYS_PER_MONTH = 365.25 / 12
TAG = "judgement (playbook rule, not backtested)"


def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _d(x) -> date | None:
    try:
        return date.fromisoformat(str(x)[:10])
    except (TypeError, ValueError):
        return None


def months_between(old_expiry, new_expiry) -> float | None:
    a, b = _d(old_expiry), _d(new_expiry)
    if a is None or b is None or b <= a:
        return None
    return (b - a).days / DAYS_PER_MONTH


def roll_gate(credit, risk_per_share, months_added, min_pct: float = ROLL_MIN_PCT_MONTH) -> dict:
    """{'status': ok | fail | missing, 'pct_month', 'text'}. credit and risk are per share; months_added > 0."""
    c, r, m = _f(credit), _f(risk_per_share), _f(months_added)
    if c is None or r is None or m is None or r <= 0 or m <= 0:
        why = ("no later expiry to roll to" if m is None or (m is not None and m <= 0) else
               "capital at risk unknown (fill prices not in the positions data)" if r is None or r <= 0 else
               "roll credit unknown (a leg has no quote)")
        return {"status": "missing", "pct_month": None, "text": f"Roll gate not checked: {why}.", "tag": TAG}
    pct = c / r / m * 100
    if c <= 0:
        text = (f"Roll is a {abs(c):.2f} debit: roll doesn't pay; close or hold.")
        return {"status": "fail", "pct_month": round(pct, 2), "text": text, "tag": TAG}
    ok = pct >= min_pct
    text = (f"Roll credit {c:.2f} on {r:.2f} at risk over {m:.1f} months = {pct:.2f}% a month "
            + (f"(≥ {min_pct:g}%): roll pays." if ok else f"(< {min_pct:g}%): roll doesn't pay; close or hold."))
    return {"status": "ok" if ok else "fail", "pct_month": round(pct, 2), "text": text, "tag": TAG}


def earnings_flag(earnings, expiry, today: date, leg_text: str) -> dict | None:
    """Warn when earnings fall between today and the short leg's expiry (inclusive)."""
    e, x = _d(earnings), _d(expiry)
    if e is None or x is None or e < today or e > x:
        return None
    return {"kind": "earnings_before_expiry", "level": "warn", "date": str(e), "expiry": str(x),
            "text": f"Earnings {e} fall before the short {leg_text} expires ({x}): close or roll the short before the report, "
                    "or hold it knowingly.", "tag": TAG}


def exdiv_flag(div: dict | None, strike, expiry, mid, spot, today: date, leg_text: str) -> dict | None:
    """Early-assignment warning for one short call. None when there is no ex-date before expiry."""
    if not div or div.get("status") == "none":
        return None
    x = _d(expiry)
    if div.get("status") == "unknown" or not div.get("ex_div"):
        return {"kind": "exdiv_unknown", "level": "missing", "text": f"Short {leg_text}: next ex-dividend date unknown, so early "
                "assignment can't be checked. Confirm the ex-date before holding it.", "tag": TAG}
    ex = _d(div.get("ex_div"))
    if ex is None or x is None or ex < today or ex > x:
        return None
    amt, k, m, s = _f(div.get("amount")), _f(strike), _f(mid), _f(spot)
    est = " (estimated date)" if div.get("status") == "estimated" else ""
    if amt is None:
        return {"kind": "exdiv_unpriced", "level": "missing", "date": str(ex), "text": f"Ex-dividend {ex}{est} falls before the "
                f"short {leg_text} expires but the dividend amount is unknown: check early-assignment risk by hand.", "tag": TAG}
    if m is None or s is None or k is None:
        return {"kind": "exdiv_unpriced", "level": "missing", "date": str(ex), "text": f"Ex-dividend {ex}{est} ({amt:g}) falls "
                f"before the short {leg_text} expires, but the call has no mark: check its extrinsic value in TWS.", "tag": TAG}
    ext = max(m - max(s - k, 0.0), 0.0)
    if ext >= amt + EXDIV_BUFFER:
        return None
    return {"kind": "exdiv_assign", "level": "warn", "date": str(ex), "extrinsic": round(ext, 2), "dividend": amt,
            "text": f"Early-assignment risk: ex-dividend {ex}{est}, dividend {amt:g}; the short {leg_text} has only {ext:.2f} "
                    f"extrinsic left (< dividend + {EXDIV_BUFFER:.2f}). Roll or close it before the ex-date.", "tag": TAG}


# ------------------------------------------------------------------ inputs from what the hub already holds
def events_from_structurer(out: dict | None) -> dict[str, dict]:
    """{ticker: {'earnings', 'earnings_unknown', 'dividend'}} from the last structurer run's chains."""
    ev: dict[str, dict] = {}
    for r in (out or {}).get("rows") or []:
        t = ((r.get("cs") or {}).get("ticker") or "").upper()
        ch = r.get("chain") or {}
        if t:
            ev[t] = {"earnings": ch.get("earnings"), "earnings_unknown": ch.get("earnings_unknown"), "dividend": ch.get("dividend")}
    return ev


def cached_dividends(settings: dict | None) -> dict[str, dict]:
    """The dividend cache Yahoo lookups already write (cache/meta/dividends.json). Read only, never fetched here."""
    if settings is None:
        return {}
    try:
        from .paths import cache_dir
        raw = json.loads((cache_dir(settings) / "meta" / "dividends.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001  no cache = unknown, reported per leg
        return {}
    return {str(t).upper(): {k: v for k, v in d.items() if k != "day"} for t, d in raw.items() if isinstance(d, dict)}


def marks_by_leg(risk: dict | None) -> dict[tuple, dict]:
    """IBKR option marks from the last risk cycle, keyed (account alias, underlying, right, strike, YYYY-MM-DD)."""
    out: dict[tuple, dict] = {}
    for m in ((risk or {}).get("_feed") or {}).get("marks") or []:
        exp = str(m.get("expiry") or "")
        if len(exp) == 8 and exp.isdigit():
            exp = f"{exp[:4]}-{exp[4:6]}-{exp[6:]}"
        k = (m.get("account") or "", str(m.get("underlying") or "").upper().replace(" ", "-"), (m.get("right") or "")[:1].upper(),
             round(float(m.get("strike") or 0), 4), exp)
        out[k] = m
    return out


def leg_warnings(ticker: str, legs: list[dict], ev: dict | None, div_cache: dict | None, marks: dict, today: date) -> list[dict]:
    """Earnings and ex-dividend warnings for one held ticker's short option legs (one per kind per leg)."""
    shorts = [r for r in legs if r.get("secType") in ("OPT", "FOP") and (_f(r.get("qty")) or 0) < 0 and r.get("expiry")]
    if not shorts:
        return []
    ev = ev or {}
    div = ev.get("dividend") or (div_cache or {}).get(ticker.upper())
    out: list[dict] = []
    seen: set = set()
    unknown_earn = ev.get("earnings_unknown") is True or not ev
    for r in sorted(shorts, key=lambda x: str(x.get("expiry"))):
        k, right, exp = _f(r.get("strike")) or 0.0, (r.get("right") or "")[:1].upper(), str(r.get("expiry"))[:10]
        if _d(exp) is None or _d(exp) < today:
            continue
        text = f"{exp} {k:g}{right}"
        f = earnings_flag(ev.get("earnings"), exp, today, text)
        if f and ("e", exp) not in seen:
            seen.add(("e", exp))
            out.append(f)
        if right == "C":
            m = marks.get((r.get("account") or "", ticker.upper(), "C", round(k, 4), exp)) or {}
            g = exdiv_flag(div, k, exp, m.get("mid"), m.get("spot"), today, text)
            if g and (g["kind"], exp, k) not in seen:
                seen.add((g["kind"], exp, k))
                out.append(g)
    if unknown_earn and not any(f["kind"] == "earnings_before_expiry" for f in out):
        out.append({"kind": "earnings_unknown", "level": "missing",
                    "text": "Earnings date not known for this ticker (not in the last structurer run, or a fund): "
                            "check it before holding a short leg across a report.", "tag": TAG})
    return out


# ------------------------------------------------------------------ roll monitor: the structurer's next short = the proposal
def roll_proposal(src: dict, chain: dict, prop: dict | None, settings: dict | None = None) -> dict:
    """Gate the roll the held ITM-diagonal card proposes: buy back the current short at its mid, sell the card's new short.
    Capital at risk per share = the diagonal's net debit (LEAPS fill − short fill) from the positions data."""
    K, old_e = _f(src.get("short_strike")), src.get("short_expiry")
    if K is None:   # 13 Dec (sync audit #12): no held short strike -> nothing to price; never a crash
        g = roll_gate(None, None, None)
        return {**g, "proposal": None, "text": "Roll gate not checked: the held short call's strike is unknown."}
    cur = None
    for e, v in (chain.get("expiries") or {}).items():
        if e == old_e:
            hit = [r for r in v.get("calls") or [] if K is not None and abs(r["strike"] - K) < 1e-6]
            cur = _f(hit[0]["mid"]) if hit else None
    card = next((s if isinstance(s, dict) else s.to_dict() for s in ((prop or {}).get("top") or [])
                 if (s.get("key") if isinstance(s, dict) else s.key) == "itm_diag"), None)
    new = next((l for l in (card or {}).get("legs") or [] if (l.get("qty") or 0) < 0), None)
    min_pct = float((((settings or {}).get("options") or {}).get("itm_diag") or {}).get("roll_min_pct_month", ROLL_MIN_PCT_MONTH))
    if new is None:
        g = roll_gate(None, None, None, min_pct)
        return {**g, "proposal": None, "text": "Roll gate not checked: the structurer has no new short call for this ticker."}
    n_mid, n_k, n_e = _f(new.get("mid")), _f(new.get("strike")), new.get("expiry")
    lf, sf = _f(src.get("leaps_fill")), _f(src.get("fill"))
    risk = (lf - sf) if lf is not None and sf is not None and lf > sf else None
    credit = (n_mid - cur) if n_mid is not None and cur is not None else None
    months = months_between(old_e, n_e)
    out = roll_gate(credit, risk, months, min_pct)
    out["proposal"] = f"buy back {old_e} {K:g}C" + (f" @ {cur:.2f}" if cur is not None else "") + \
        f", sell {n_e} {'?' if n_k is None else f'{n_k:g}'}C" + (f" @ {n_mid:.2f}" if n_mid is not None else "")
    out["credit"] = None if credit is None else round(credit, 2)
    out["risk"] = None if risk is None else round(risk, 2)
    out["months"] = None if months is None else round(months, 2)
    return out
