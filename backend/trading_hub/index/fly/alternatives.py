"""Pick-with-conflicts and the ranked alternatives #2..N for FLY structures. from: FLY alternatives.py:273-515.

The contract and conflict types, the avoid-list parser and the position read are the hub's index/conflicts.py
(A13), so FLY and the OD-side scanners check positions the same way. Leg objects here are structures.Leg.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from trading_hub.index import cfg
from trading_hub.index import conflicts as C
from trading_hub.index.conflicts import Conflict, PositionCheck

DEFAULT_ALT_COUNT = 4


def _mon(exp: str) -> str:
    try:
        return datetime.strptime(exp, "%Y%m%d").strftime("%b")
    except ValueError:
        return exp


def _leg_key(lg) -> tuple[str, str, float]:
    return (str(lg.expiry)[:8], str(lg.right).upper()[:1], round(float(lg.strike), 2))


def find_conflicts(structure, check: PositionCheck, skip_same_side: bool = False) -> list[Conflict]:
    """hub: C.find_conflicts on the structure's legs (FLY's own copy matched the same keys)."""
    legs = [{"qty": lg.qty, "right": lg.right, "strike": lg.strike, "expiry": lg.expiry, "tradingClass": lg.tradingClass}
            for lg in getattr(structure, "legs", []) or []]
    return C.find_conflicts(legs, check, skip_same_side)


def conflicts_for(structures, check: PositionCheck, skip_same_side: bool = False) -> dict[str, list[Conflict]]:
    out = {}
    for s in structures or []:
        cs = find_conflicts(s, check, skip_same_side)
        if cs:
            out[s.id] = cs
    return out


def is_blocked(sid: str, conflicts: dict) -> bool:
    return any(c.blocking for c in conflicts.get(sid, []))


def choose_with_conflicts(structures: list, recommend_fn: Callable[[list], dict],
                          conflicts: dict) -> dict:
    """Run the normal recommender; if its pick conflicts, re-run it on the rest.

    ``ranked`` always keeps every candidate so the table still shows them all.
    """
    rec = recommend_fn(structures)
    pick = rec.get("pick")
    rec["conflict_note"] = None
    rec["original_pick"] = None
    if pick is None or not is_blocked(pick.id, conflicts):
        return rec
    full_ranked = rec.get("ranked") or []
    reason = "; ".join(c.text for c in conflicts[pick.id] if c.blocking)
    free = [s for s in structures if not is_blocked(s.id, conflicts)]
    if not free:
        rec["conflict_note"] = (
            f"Every candidate conflicts with a position or the avoid list. Showing the "
            f"top-ranked one anyway — do not use it as is: {reason}."
        )
        rec["all_conflict"] = True
        return rec
    rec2 = recommend_fn(free)
    rec2["ranked"] = full_ranked
    rec2["original_pick"] = pick
    rec2["all_conflict"] = False
    new = rec2.get("pick")
    rec2["conflict_note"] = (
        f"Top-ranked candidate skipped ({_name(pick)}): {reason}. "
        f"The pick is the best non-conflicting candidate ({_name(new)})."
    )
    return rec2


def _name(s) -> str:
    if s is None:
        return "—"
    if hasattr(s, "kind_label"):
        return f"{s.kind_label} {s.short_name}"
    return f"{s.front_dte}/{s.back_dte} DTE {s.name}"


# ---------------------------------------------------------------------------
# Diversified alternatives
# ---------------------------------------------------------------------------

def short_core(s) -> frozenset:
    return frozenset(_leg_key(lg) for lg in s.legs if lg.qty < 0)


def long_core(s) -> frozenset:
    return frozenset(_leg_key(lg) for lg in s.legs if lg.qty > 0)


def _expiries(s) -> tuple[str, str]:
    return (str(s.front_exp), str(s.back_exp))


def differs_from(pick, alt) -> list[str]:
    """Plain-language list of what changed vs the pick."""
    out = []
    pf, pb = _expiries(pick)
    af, ab = _expiries(alt)
    if pf != af:
        out.append(f"front expiry ({_mon(pf)} → {_mon(af)})")
    if pb != ab and not (pf == pb and af == ab):
        out.append(f"back expiry ({_mon(pb)} → {_mon(ab)})")
    ps = sorted(k[2] for k in short_core(pick))
    as_ = sorted(k[2] for k in short_core(alt))
    if ps != as_:
        out.append("short strike" + ("s" if len(as_) > 1 else "") +
                   f" ({'/'.join(str(int(x)) for x in ps)} → {'/'.join(str(int(x)) for x in as_)})")
    if _wing_shape(pick) != _wing_shape(alt):
        out.append("wing widths")
    if not out:
        out.append("pricing only")
    return out


def _wing_shape(s) -> tuple:
    """Long strikes relative to the lowest short strike (wing widths / diagonal shift)."""
    shorts = [k[2] for k in short_core(s)]
    base = min(shorts) if shorts else 0.0
    return tuple(sorted(round(k[2] - base, 2) for k in long_core(s)))


def shared_contracts(pick, alt) -> int:
    pk = {_leg_key(lg) for lg in pick.legs}
    return sum(1 for lg in alt.legs if _leg_key(lg) in pk)


def build_alternatives(ordered: list, pick, n: int = DEFAULT_ALT_COUNT,
                       conflicts: dict | None = None) -> list[dict]:
    """Pick #2..#(n+1) from ``ordered`` (best first).

    Pass 1: shorts share nothing with the pick's shorts, and not a near-duplicate
            (same short legs) of an alternative already listed.
    Pass 2: short legs differ from the pick and from every listed alternative.
    Near-duplicates (same short legs as the pick or a listed alternative) are
    left out, so the list can be shorter than n.
    Blocking-conflict candidates are left out; their count is reported on the
    ``hidden_conflict_count``.
    """
    conflicts = conflicts or {}
    if pick is None or n <= 0:
        return []
    pool = [s for s in ordered if s.id != pick.id]
    pool = [s for s in pool if not is_blocked(s.id, conflicts)]
    pcore = short_core(pick)
    chosen: list = []
    cores: list = [pcore]

    def _take(pred):
        for s in pool:
            if len(chosen) >= n:
                return
            if s in chosen:
                continue
            if pred(s):
                chosen.append(s)
                cores.append(short_core(s))

    _take(lambda s: not (short_core(s) & pcore) and short_core(s) not in cores)
    _take(lambda s: short_core(s) not in cores)
    # Near-duplicates (same short legs, only a wing changed) are not listed;
    # they stay in the full candidates table.

    out = []
    for i, s in enumerate(chosen):
        sc = short_core(s)
        near = sc == pcore
        out.append({
            "rank": i + 2,
            "structure": s,
            "id": s.id,
            "differs": differs_from(pick, s),
            "near_duplicate": near,
            "shares_short_with_pick": bool(sc & pcore),
            "shared_legs": shared_contracts(pick, s),
            "conflicts": conflicts.get(s.id, []),
        })
    return out


def hidden_conflict_count(ordered: list, pick, conflicts: dict | None) -> int:
    """Candidates left out of the alternatives because they conflict."""
    conflicts = conflicts or {}
    return sum(1 for s in ordered
               if (pick is None or s.id != pick.id) and is_blocked(s.id, conflicts))


def alt_count(settings: dict | None) -> int:
    try:
        return max(0, int(((settings or {}).get("alternatives") or {}).get("count", DEFAULT_ALT_COUNT)))
    except (TypeError, ValueError):
        return DEFAULT_ALT_COUNT


BADGE = {"opposite": "opposes a position", "same": "adds to a position", "avoid": "on avoid list"}  # FLY Conflict.badge


def conflict_cell(sid: str, conflicts: dict) -> str:
    kinds: list[str] = []
    for c in conflicts.get(sid) or []:
        if BADGE[c.kind] not in kinds:
            kinds.append(BADGE[c.kind])
    return " · ".join(kinds)


def position_check_for(positions: dict | None, settings: dict | None, account: str | None) -> PositionCheck:
    """hub: C1 positions (unless `index.check_live: false`) plus `index.avoid`, SPX/SPXW only."""
    return C.position_check(positions, settings, account, "SPX")


def skip_same_side(settings: dict | None) -> bool:
    return bool(cfg(settings).get("skip_same_side", False))
