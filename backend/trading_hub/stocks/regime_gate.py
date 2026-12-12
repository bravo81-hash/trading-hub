"""Jade Lizard on Stocks behind the shared regime gates (12 Dec 2026, new-strategies Step 2 PR 1).

The jade lizard is a premium-selling stock structure. Its SPX model proxy (docs/research/new-strategies.md, strategy 1)
only earned its edge behind the hub's own term-structure gates: VIX/VIX3M under 0.90 and VIX9D/VIX under 0.96. Raw IV
rank alone made it worse. So the card follows the decision snapshot's gates (one verdict, PR #92) and computes no
regime, VIX or size of its own.

Applied when a structurer run is SHOWN (not when it is built), so an 18-minute-old run still reads today's snapshot:
- both gates pass   -> the card stays, tagged "pass";
- a gate fails      -> the card leaves the shown cards and is listed under skipped with the failing gate;
- a gate is missing -> the card stays, tagged "missing" (never shown as a pass).
Heuristic for stocks: there is no stock option history to test it on.
"""
from __future__ import annotations

import copy

GATED = ("jade",)
BASIS = "SPX model proxy behind the hub's gates (no stock option history: heuristic for stocks)"


def verdict(gates: dict | None) -> dict:
    """{status: pass | block | missing, text, gates: [...]} from the snapshot's gates (its `ts` and `front` entries)."""
    g = gates or {}
    rows = [x for x in (g.get("ts"), g.get("front")) if isinstance(x, dict)]
    if len(rows) < 2:
        return {"status": "missing", "gates": rows,
                "text": "Regime gates not available (no decision snapshot): shown, not passed."}
    bad = [x for x in rows if x.get("ok") is False]
    miss = [x for x in rows if x.get("ok") is None]

    def one(x):
        v = x.get("value")
        return f"{x.get('name')} {'n/a' if v is None else f'{v:.3f}'} ({x.get('rule')})"
    if bad:
        return {"status": "block", "gates": rows, "text": "Regime gate fails: " + "; ".join(one(x) for x in bad)
                + (f". Clears at {bad[0]['flips']}" if bad[0].get("flips") else "") + "."}
    if miss:
        return {"status": "missing", "gates": rows, "text": "Regime gate missing: " + "; ".join(one(x) for x in miss)
                + ". Shown, not passed."}
    return {"status": "pass", "gates": rows, "text": "Regime gates pass: " + "; ".join(one(x) for x in rows) + "."}


def apply(out: dict | None, gates: dict | None) -> dict | None:
    """A copy of a structurer run with every gated card stamped (card['regime_gate']) or moved to skipped."""
    if not out or not any(c.get("key") in GATED for r in out.get("rows") or [] for c in (r.get("top") or []) if c):
        return out
    v = verdict(gates)
    res = dict(out)
    rows = []
    for r in out.get("rows") or []:
        top = [c for c in (r.get("top") or []) if c]
        if not any(c.get("key") in GATED for c in top):
            rows.append(r)
            continue
        keep, skipped = [], list(r.get("skipped") or [])
        for c in top:
            if c.get("key") not in GATED:
                keep.append(c)
            elif v["status"] == "block":
                skipped.append((c.get("name"), v["text"]))
            else:
                c = copy.copy(c)
                c["regime_gate"] = {**v, "basis": BASIS}
                keep.append(c)
        r = {**r, "top": keep, "skipped": skipped}
        if not keep and not r.get("no_trade"):
            r["no_trade"] = v["text"]
        rows.append(r)
    res["rows"] = rows
    return res
