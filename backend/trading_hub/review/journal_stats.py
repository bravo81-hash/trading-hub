"""Journal summaries I1c-I1h: Overview, Edge (R), Confidence, Discipline, Risk taken, Behaviour.

NEW CODE, not a port: OD computed these in web/journal*.js, which is not in any reference copy of the old
apps, so they are rebuilt here from FEATURES.md I1 on top of the ported book (journal.book rows, one row per
position, twins and rolls resolved). Every figure says how many trades it stands on; small samples are flagged.
"""
from __future__ import annotations

import math
import random
import statistics

MIN_N = 20  # fewer closed decisions than this: shown, flagged "too few to judge"
Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """Wilson score interval for a win rate of k out of n (fraction)."""
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def bootstrap_mean(xs: list[float], n_boot: int = 2000, seed: int = 7, alpha: float = 0.05) -> tuple[float, float] | None:
    """Percentile bootstrap interval for the mean (seeded, so the page shows the same numbers every load)."""
    if len(xs) < 2:
        return None
    rng = random.Random(seed)
    m = len(xs)
    means = sorted(sum(rng.choice(xs) for _ in range(m)) / m for _ in range(n_boot))
    lo, hi = means[int(alpha / 2 * n_boot)], means[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]
    return lo, hi


def _closed(rows):
    return [r for r in rows if r.get("close") and r.get("pnl") is not None]


def overview(rows):
    """I1c: count, win rate, total and average P&L, and the cumulative closed-trade P&L curve (B9 Journal view)."""
    c = sorted(_closed(rows), key=lambda r: r["close"])
    wins = [r for r in c if r["pnl"] > 0]
    run, curve = 0.0, []
    for r in c:
        run += r["pnl"]
        curve.append({"d": r["exit_us"], "v": round(run, 2), "key": r["key"]})
    by = {}
    for r in c:
        g = by.setdefault(r["strategy"], {"strategy": r["strategy"], "n": 0, "wins": 0, "pnl": 0.0})
        g["n"] += 1
        g["wins"] += r["pnl"] > 0
        g["pnl"] = round(g["pnl"] + r["pnl"], 2)
    return {"n": len(c), "open": sum(1 for r in rows if r.get("open")), "wins": len(wins),
            "win_rate": round(len(wins) / len(c), 4) if c else None, "pnl": round(sum(r["pnl"] for r in c), 2) if c else None,
            "avg_pnl": round(statistics.mean(r["pnl"] for r in c), 2) if c else None, "curve": curve,
            "by_strategy": sorted(by.values(), key=lambda g: -g["n"])}


def edge(rows):
    """I1d: results in R (P&L over the frozen entry risk) per strategy: expectancy, average win/loss, payoff ratio."""
    out = []
    groups = {}
    for r in _closed(rows):
        if r.get("r") is not None:
            groups.setdefault(r["strategy"], []).append(r["r"])
    allr = [x for v in groups.values() for x in v]
    for name, v in sorted(groups.items()) + ([("All", allr)] if allr else []):
        w, lo = [x for x in v if x > 0], [x for x in v if x <= 0]
        out.append({"strategy": name, "n": len(v), "expectancy_r": round(statistics.mean(v), 4),
                    "avg_win_r": round(statistics.mean(w), 4) if w else None, "avg_loss_r": round(statistics.mean(lo), 4) if lo else None,
                    "payoff": round(statistics.mean(w) / abs(statistics.mean(lo)), 3) if w and lo and statistics.mean(lo) else None,
                    "win_rate": round(len(w) / len(v), 4), "judge": "too few to judge" if len(v) < MIN_N else ""})
    return out


def confidence(rows, seed: int = 7):
    """I1e: how sure the numbers are: Wilson interval on the win rate, bootstrap interval on the mean R, per strategy."""
    out = []
    groups = {}
    for r in _closed(rows):
        groups.setdefault(r["strategy"], []).append(r)
    allc = [r for v in groups.values() for r in v]
    for name, v in sorted(groups.items()) + ([("All", allc)] if allc else []):
        k = sum(1 for r in v if r["pnl"] > 0)
        rs = [r["r"] for r in v if r.get("r") is not None]
        wi, bi = wilson(k, len(v)), bootstrap_mean(rs, seed=seed)
        out.append({"strategy": name, "n": len(v), "win_rate": round(k / len(v), 4),
                    "win_lo": round(wi[0], 4) if wi else None, "win_hi": round(wi[1], 4) if wi else None,
                    "mean_r": round(statistics.mean(rs), 4) if rs else None,
                    "mean_r_lo": round(bi[0], 4) if bi else None, "mean_r_hi": round(bi[1], 4) if bi else None,
                    "edge_proven": bool(bi and bi[0] > 0), "judge": "too few to judge" if len(v) < MIN_N else ""})
    return out


def discipline(rows):
    """I1f: rules followed, counting only rules that existed when the trade was placed (positions.rule_checks `live`)."""
    scored = [r for r in rows if r.get("followed") is not None]
    broken = {}
    for r in rows:
        for rid, ok, live in r.get("checks") or []:
            if live and not ok:
                broken[rid] = broken.get(rid, 0) + 1
    fol = [r for r in scored if r["followed"]]
    rf = [r["r"] for r in fol if r.get("r") is not None]
    rb = [r["r"] for r in scored if not r["followed"] and r.get("r") is not None]
    return {"scored": len(scored), "followed": len(fol), "rate": round(len(fol) / len(scored), 4) if scored else None,
            "broken": dict(sorted(broken.items(), key=lambda kv: -kv[1])),
            "mean_r_followed": round(statistics.mean(rf), 4) if rf else None, "mean_r_broken": round(statistics.mean(rb), 4) if rb else None}


def risk_taken(rows, heat):
    """I1g: size against NAV at entry (planned loss, 1R, peak) and the open-risk heat series per account."""
    def med(k):
        v = [r[k] for r in rows if r.get(k) is not None]
        return round(statistics.median(v), 3) if v else None
    return {"median_plan_pct": med("plan_pct"), "median_risk_pct": med("risk_pct"), "median_peak_pct": med("peak_pct"),
            "creep_n": sum(1 for r in rows if (r.get("creep") or 0) >= 2.0), "no_nav": sum(1 for r in rows if r.get("nav") is None),
            "heat": heat}


def behaviour(rows):
    """I1h: entries on a hot streak, revenge entries, size jumps and the five entries after a loss, and how they did in R."""
    def grp(pred):
        v = [r for r in rows if pred(r)]
        rs = [r["r"] for r in v if r.get("r") is not None]
        return {"n": len(v), "mean_r": round(statistics.mean(rs), 4) if rs else None}
    return {"hot": grp(lambda r: r.get("hot")), "revenge": grp(lambda r: r.get("revenge")),
            "size_up": grp(lambda r: (r.get("size_x") or 0) >= 1.5), "after_loss": grp(lambda r: r.get("after_loss")),
            "baseline": grp(lambda r: True)}


def all_views(J):
    rows = J.get("book") or []
    return {"overview": overview(rows), "edge": edge(rows), "confidence": confidence(rows), "discipline": discipline(rows),
            "risk": risk_taken(rows, J.get("heat") or {}), "behaviour": behaviour(rows), "min_n": MIN_N}
