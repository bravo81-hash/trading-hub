"""Exit and adjustment rules for the trusted Index structures, on the saved paths (index_paths.py).
Discovery = entries 2009-2017, test = 2018-2026. A rule is 'better' only if it beats the current rule in BOTH halves
on return per day held without a worse 5th-percentile trade. Model prices; costs in."""
import pickle
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "index_bt"))
import numpy as np  # noqa: E402
from common import block_ci  # noqa: E402

P = pickle.load(open("/tmp/bt/exit_paths.pkl", "rb"))
SPLIT = "2018-01-01"


def exit_of(p, tp=None, sl=None, time_dte=0, below=False, below_upper=False, regime=None, front=None, idx=None,
            pace=None, trail=None):
    r, dl, held, S = p["ret"], p["dleft"], p["held"], p["S"]
    n = len(r)
    z = np.zeros(n, bool)
    fire = {
        "stop": r <= -sl if sl is not None else z,
        "below": S < p["short"] if below else z,
        "below_up": S < p["upper"] if below_upper else z,
        "regime": p["ivts"] >= regime if regime is not None else z,
        "front": p["front"] >= front if front is not None else z,
        "index": (S / p["S0"] - 1) * 100 <= -idx if idx is not None else z,
        "target": r >= tp if tp is not None else z,
        "time": dl <= time_dte,
        "slow": (held >= pace[0]) & (r >= 0) & (r < pace[1] * held) if pace else z,
        "trail": (np.maximum.accumulate(r) >= trail[0]) & (r <= np.maximum.accumulate(r) - trail[1]) if trail else z,
    }
    hit = np.zeros(n, bool)
    for v in fire.values():
        hit |= v
    hit[0] = False
    if not hit.any():
        return float(r[-1]), max(int(held[-1]), 1), "expiry"
    k = int(np.argmax(hit))
    why = next(w for w, v in fire.items() if v[k])
    return float(r[k]), max(int(held[k]), 1), why


def gate(p, kind):
    if kind == "none":
        return True
    i, f = p["ivts"][0], p["front"][0]
    return i < 0.90 and f < 0.96


def score(paths, rule):
    res = [exit_of(p, **rule) for p in paths]
    r = np.array([x[0] for x in res]); d = np.array([x[1] for x in res])
    dates = [p["date"] for p in paths]
    a = np.array([x < SPLIT for x in dates])
    out = {}
    for k, m in (("all", np.ones(len(r), bool)), ("09-17", a), ("18-26", ~a)):
        rr, dd = r[m], d[m]
        out[k] = {"n": int(m.sum()), "avg": rr.mean(), "per_day": 100 * rr.sum() / dd.sum(), "p5": np.percentile(rr, 5),
                  "cvar10": np.sort(rr)[: max(1, len(rr) // 10)].mean(), "win": (rr > 0).mean(), "days": dd.mean()}
    whys = [x[2] for x in res]
    out["why"] = {w: whys.count(w) / len(whys) for w in set(whys)}
    out["ci"] = block_ci(r, dates)
    return out


def line(name, s):
    a, b = s["09-17"], s["18-26"]
    w = ", ".join(f"{k} {100*v:.0f}%" for k, v in sorted(s["why"].items(), key=lambda kv: -kv[1]))
    return (f"  {name:34s} avg {s['all']['avg']:+6.2f}% [{s['ci'][0]:+.2f},{s['ci'][1]:+.2f}] /day(bp) {s['all']['per_day']:+5.1f} "
            f"| 09-17 {a['avg']:+6.2f} p5 {a['p5']:+6.1f} | 18-26 {b['avg']:+6.2f} p5 {b['p5']:+6.1f} cvar10 {b['cvar10']:+6.1f} "
            f"win {100*s['all']['win']:.0f}% held {s['all']['days']:.0f}d | {w}")


A14_NOW = dict(tp=7, sl=20, time_dte=7, pace=(21, 0.2))
F49_NOW = dict(tp=7, time_dte=14, below=True)
BWB_NOW = dict(tp=10, time_dte=21)  # the research default: the hub has no card for the FLY put BWB

RULES = {
    "A14": [
        ("NOW: +7 / -20 / 7 DTE / pace", A14_NOW),
        ("no pace exit", dict(tp=7, sl=20, time_dte=7)),
        ("target +5", {**A14_NOW, "tp": 5}),
        ("target +10", {**A14_NOW, "tp": 10}),
        ("stop -15", {**A14_NOW, "sl": 15}),
        ("stop -30", {**A14_NOW, "sl": 30}),
        ("no stop", {**A14_NOW, "sl": None}),
        ("time 14 DTE", {**A14_NOW, "time_dte": 14}),
        ("time 21 DTE", {**A14_NOW, "time_dte": 21}),
        ("+ exit if VIX/VIX3M >= 1.00", {**A14_NOW, "regime": 1.00}),
        ("+ exit if VIX/VIX3M >= 0.95", {**A14_NOW, "regime": 0.95}),
        ("+ exit if VIX9D/VIX >= 1.10", {**A14_NOW, "front": 1.10}),
        ("+ exit on close below shorts", {**A14_NOW, "below": True}),
        ("+ exit if index -4% from entry", {**A14_NOW, "idx": 4}),
        ("+ trail: after +5, give back 4", {**A14_NOW, "trail": (5, 4)}),
    ],
    "F49": [
        ("NOW: +7 / below shorts / 14 DTE", F49_NOW),
        ("target +5", {**F49_NOW, "tp": 5}),
        ("target +10", {**F49_NOW, "tp": 10}),
        ("no below-shorts exit", dict(tp=7, time_dte=14)),
        ("no below-shorts, stop -15", dict(tp=7, time_dte=14, sl=15)),
        ("exit below upper long instead", dict(tp=7, time_dte=14, below_upper=True)),
        ("time 7 DTE", {**F49_NOW, "time_dte": 7}),
        ("time 21 DTE", {**F49_NOW, "time_dte": 21}),
        ("+ exit if VIX/VIX3M >= 1.00", {**F49_NOW, "regime": 1.00}),
        ("+ stop -15", {**F49_NOW, "sl": 15}),
    ],
    "BWB": [
        ("RESEARCH DEFAULT: +10 / 21 DTE", BWB_NOW),
        ("+ stop -20", {**BWB_NOW, "sl": 20}),
        ("+ stop -30", {**BWB_NOW, "sl": 30}),
        ("+ exit on close below shorts", {**BWB_NOW, "below": True}),
        ("+ exit if VIX/VIX3M >= 1.00", {**BWB_NOW, "regime": 1.00}),
        ("target +7", {**BWB_NOW, "tp": 7}),
        ("target +15", {**BWB_NOW, "tp": 15}),
        ("time 14 DTE", {**BWB_NOW, "time_dte": 14}),
        ("time 30 DTE", {**BWB_NOW, "time_dte": 30}),
        ("+15 / -25 / 21 DTE / below shorts", dict(tp=15, sl=25, time_dte=21, below=True)),
        ("+10 / -20 / 21 DTE / below shorts", dict(tp=10, sl=20, time_dte=21, below=True)),
    ],
}
FAMILY = {"A14 SPX 49": "A14", "A14 RUT 49": "A14", "F49 SPX": "F49", "F49 RUT": "F49",
          "Put BWB SPX 60": "BWB", "Put BWB SPX 90": "BWB", "Put BWB RUT 60": "BWB"}

if __name__ == "__main__":
    out = {}
    for name, paths in P.items():
        for g in ("gated", "none"):
            ps = [p for p in paths if gate(p, g)]
            print(f"\n== {name}, entries: {'VIX/VIX3M<0.90 and VIX9D/VIX<0.96' if g == 'gated' else 'every Friday'} (n={len(ps)})")
            for rn, rule in RULES[FAMILY[name]]:
                s = score(ps, rule)
                out[(name, g, rn)] = s
                print(line(rn, s))
    pickle.dump(out, open("/tmp/bt/exit_scores.pkl", "wb"))
