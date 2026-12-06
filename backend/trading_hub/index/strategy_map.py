"""Strategy map, index side (6 Dec 2026, Bhavik picked the mock). Axes are the two volatility gates the backtest kept
(docs/research/INDEX_BACKTESTS.md s5): VIX/VIX3M (every family, under board.TS_MAX) and VIX9D/VIX (A14, under
board.FRONT_MAX). SKEW under board.SKEW_WARN is an amber warning only. Two-expiry structures (calendars, fly + call
diagonal) are listed as untested: the model can't price them reliably. Missing data is missing, never a pass. Read-only.
"""
from __future__ import annotations

from trading_hub.core import smsf

from . import a14
from . import board as B
from . import service as S

TRAIL = 4

# (family, label, needs term gate, needs front gate, tag)
GATED = [("a14", "A14 put BWB", True, True, "best edge"), ("f49", "F49 put fly", True, False, None),
         ("put_bwb", "Put BWB", True, False, "+10% / 21 DTE")]
UNTESTED = [("put_cal", "Put calendar"), ("call_cal", "Call calendar"), ("fly", "Fly + call diagonal")]


def _ratio(a, b):
    return round(a / b, 3) if a and b else None


def _trail(store) -> list[dict]:
    """The last TRAIL daily closes before today (oldest first), both ratios from the same dates."""
    try:
        v, v3, v9 = store.dseries("VIX"), store.dseries("VIX3M"), store.dseries("VIX9D")
    except Exception:  # noqa: BLE001
        return []
    idx = v.index.intersection(v3.index).intersection(v9.index)
    out = []
    for d in list(idx)[-(TRAIL + 1):-1]:
        out.append({"date": d.strftime("%Y-%m-%d"), "term": _ratio(float(v[d]), float(v3[d])), "front": _ratio(float(v9[d]), float(v[d]))})
    return out


def build(st, account: str | None = None) -> dict:
    store = S.store_of(st)
    blob = a14.load_chain(store)
    (v, src), (v3, _), (v9, _) = B._vol(store, blob, "VIX"), B._vol(store, blob, "VIX3M"), B._vol(store, blob, "VIX9D")
    sk = B._last(store, "SKEW")
    term, front = _ratio(v, v3), _ratio(v9, v)
    t_ok = None if term is None else term < B.TS_MAX
    f_ok = None if front is None else front < B.FRONT_MAX
    acct = S.account_mode(st, account)
    fams = []
    for fam, label, need_t, need_f, tag in GATED:
        oks = [t_ok] + ([f_ok] if need_f else [])
        fits = None if any(o is None for o in oks) else all(oks)
        fams.append({"family": fam, "label": label, "tag": tag, "zone": "both" if need_f else "term", "fits": fits,
                     "locked": False, "why": "both gates" if need_f else f"VIX/VIX3M under {B.TS_MAX}"})
    untested = []
    for fam, label in UNTESTED:
        calls = fam in ("call_cal", "fly")     # a short call that expires before the long call: blocked on cash indexes
        locked = acct == "SMSF" and calls
        untested.append({"family": fam, "label": label, "locked": locked,
                         "why": (smsf.CASH_INDEX_NOTE if locked else "untested: the model can't price two expiries reliably")})
    return {"status": "ok" if term is not None and front is not None else "missing",
            "why": None if term is not None and front is not None else "no VIX / VIX3M / VIX9D levels yet: run a market update",
            "account": acct, "source": src,
            "now": {"term": term, "front": front, "vix": v, "skew": sk},
            "gates": [{"name": "VIX/VIX3M", "value": term, "limit": B.TS_MAX, "ok": t_ok},
                      {"name": "VIX9D/VIX", "value": front, "limit": B.FRONT_MAX, "ok": f_ok},
                      {"name": "SKEW", "value": sk, "limit": B.SKEW_WARN, "ok": None, "warn": sk is not None and sk < B.SKEW_WARN}],
            "limits": {"term": B.TS_MAX, "front": B.FRONT_MAX, "skew": B.SKEW_WARN},
            "families": fams, "untested": untested, "trail": _trail(store),
            "basis": "Gates validated by the 2009-26 backtest (held out of sample); SKEW is a warning only."}
