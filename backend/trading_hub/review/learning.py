"""Learn and Quiz me (M2): past instances of a PV pattern and what happened next, and quiz picks from real past cases.
Ported from PV scanner/learning.py. The (features, patterns) frames per ticker come from C6's stocks engine
(`analyse`); until C6 is merged, demo.py supplies self-contained synthetic frames with the same columns.

Forward returns are close-to-close over 5/10/20 sessions. "Base rate" is the same stock's average over every day in the
sample, so you can see whether a pattern beat doing nothing. Under ~20 instances is a story, not evidence.
"""
from __future__ import annotations

import random

import numpy as np
import pandas as pd

# from: PV scanner/engine.py:66 (LEARN_PATTERNS)
LEARN_PATTERNS = {
    "BRK26": "Heavy-volume 26w-high breakout",
    "BRK26_LIGHT": "Light-volume 26w-high breakout (twin)",
    "MA50": "Heavy-volume reclaim of the 50-day",
    "RALLY_LIGHT": "Light-volume rally below the 50-day",
    "WKUP": "Heavy-volume up week (weekly)",
    "WASH": "Washout reversal at 26w low (after an up close)",
    "WASH_DAY": "Heavy (2x+) new 26w low, crash day",
    "LOW_HEAVY": "Heavy-volume new 26w low (any close)",
    "LOW_LIGHT": "Light-volume new 26w low",
    "HEAVY_SELL_LOW": "Heavy selling into 26w lows",
    "QUIET": "Quiet slide to 26w low (no-new-longs filter)",
    "FAIL": "Failed light-volume rally (no-new-longs filter)",
}

# from: PV scanner/learning.py:18 (EXPLAINERS)
EXPLAINERS = {
    "BRK26": ("Rule 2. Heavy-volume breakouts to a 26-week high kept going in the chat's single-stock tests: "
              "small caps beat their normal 4-week return by about 1.9%, mega caps by about 0.3%, indexes not at all."),
    "BRK26_LIGHT": ("Rule 2's twin. Same new high on below-average volume. Light-volume rallies tended to fade "
                    "(mega caps about -0.5% vs normal over 4 weeks). Distrust means don't chase; it is not a short."),
    "MA50": ("Reclaiming the 50-day on heavy volume. Heavy-volume rallies beat light ones by about 1.2-1.5% over 10 days "
             "in small caps and 0.3-0.4% in mega caps. (Not a chat setup by name; its edge here is measured on your list.)"),
    "RALLY_LIGHT": ("A big up day on light volume below the 50-day. Rule 2: distrust it, don't chase. The chat never "
                    "tested it as a short, so this app never calls it one."),
    "WKUP": ("Rule 4. A big up week on heavy weekly volume. After such weeks mega caps were higher 4 weeks later "
             "61% of the time vs 54% after light-volume up weeks. Counted 2x the daily signals."),
    "WASH": ("Rule 3, with confirmation. A heavy-volume 26-week low followed by an up close near the day's high. "
             "Small caps at heavy-volume 26w lows beat normal by about 2.4% over 4 weeks. Compare with the crash-day row."),
    "WASH_DAY": ("Rule 3 without waiting: buying the heavy-volume (2x+) 26-week-low day itself. Claude's review measured "
                 "this at +0.9% vs +0.0% for waiting for an up close; your list decides."),
    "LOW_HEAVY": ("Any heavy-volume new 26-week low, whatever the close: the 'textbook short' the chat warned against. "
                  "The data says it tends to mark a washout, not more downside."),
    "LOW_LIGHT": ("Quiet new 26-week lows. In the chat these did about 0.4% worse than normal over 4 weeks."),
    "HEAVY_SELL_LOW": ("Heavy-volume down days at the 26-week low. Rule 3: never a short on its own; watch for the reversal."),
    "QUIET": ("A quiet slide into 26-week lows below falling 50/200-day averages with weak relative strength. "
              "The chat's counter-intuitive rule says it is more bearish than a loud crash, but the edge was the smallest "
              "it found (about -0.4%), so it is a no-new-longs filter, not a short, until your list shows an edge."),
    "FAIL": ("A light-volume rally into a falling 50-day that closes back down. Light rallies tended to fade, but the "
             "chat never tested this as a short: no-new-longs filter only."),
}


# from: PV scanner/learning.py:45 (instances)
def instances(p: pd.DataFrame, pattern: str, dedupe_days: int = 10, f: pd.DataFrame | None = None) -> list[pd.Timestamp]:
    col = f"SIG_{pattern}" if f"SIG_{pattern}" in p.columns else pattern
    if col not in p.columns:
        return []
    m = p[col].fillna(False).to_numpy().astype(bool)
    if pattern == "WKUP" and f is not None and "wk_end" in f:
        m &= f["wk_end"].to_numpy().astype(bool)
    hits = np.flatnonzero(m)
    out, last = [], -10**9
    for i in hits:
        if i - last >= dedupe_days:
            out.append(p.index[i])
            last = i
    return out


# from: PV scanner/learning.py:61 (pattern_table)
def pattern_table(f: pd.DataFrame, p: pd.DataFrame, pattern: str, dedupe_days: int = 10) -> pd.DataFrame:
    dates = instances(p, pattern, dedupe_days, f)
    if not dates:
        return pd.DataFrame(columns=["date", "close", "vol_ratio", "fwd5", "fwd10", "fwd20"])
    rows = f.loc[dates, ["Close", "vol_ratio", "fwd5", "fwd10", "fwd20"]].copy()
    rows.insert(0, "date", rows.index)
    return rows.rename(columns={"Close": "close"}).reset_index(drop=True)


# from: PV scanner/learning.py:70 (summarise)
def summarise(tables: list[pd.DataFrame], bases: list[pd.DataFrame], side: str = "LONG") -> pd.DataFrame:
    tables = [t for t in (tables or []) if t is not None and not t.empty]
    bases = [b for b in (bases or []) if b is not None and not b.empty]
    inst = pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()
    base = pd.concat(bases, ignore_index=True) if bases else pd.DataFrame()
    out = []
    for n in (5, 10, 20):
        col = f"fwd{n}"
        x = inst[col].dropna() if not inst.empty and col in inst else pd.Series(dtype=float)
        b = base[col].dropna() if not base.empty and col in base else pd.Series(dtype=float)
        out.append({
            "horizon": f"{n} days", "n": int(len(x)),
            "avg %": float(x.mean()) if len(x) else np.nan,
            "% higher": float((x > 0).mean() * 100) if len(x) else np.nan,
            "base avg %": float(b.mean()) if len(b) else np.nan,
            "base % higher": float((b > 0).mean() * 100) if len(b) else np.nan,
            "edge vs base %": (float(x.mean() - b.mean()) if len(x) and len(b) else np.nan),
        })
    return pd.DataFrame(out)


# ---------------------------------------------------------------- quiz

QUIZ_ANSWERS = ("LONG", "SKIP", "BEAR WATCH")


# from: PV scanner/learning.py:96 (quiz_candidates)
def quiz_candidates(analysed: dict, sizes: dict | None = None, min_history: int = 260, horizon: int = 20,
                    index_like=None) -> list[tuple[str, pd.Timestamp, str, str]]:
    """(ticker, date, answer, code). Answers follow the v2 rules on that bar:
    LONG = a graded long setup fired; BEAR WATCH = quiet slide / failed light rally;
    SKIP = heavy selling at lows (washout watch) or a light-volume breakout (don't chase)."""
    sizes = sizes or {}
    out = []
    for t, (f, p) in analysed.items():
        if (index_like and index_like(t)) or len(f) < min_history + horizon:
            continue
        sz = (sizes.get(t) or {}).get("size", "small")
        if sz == "index":
            continue
        idx = p.index[min_history:-horizon]
        sub = p.loc[idx]
        longs = sub["SIG_BRK26"] | sub["SIG_MA50"] | (sub["SIG_WASH"] if sz in ("small", "mid") else False) | \
            (sub["SIG_WKUP"] & f.loc[idx, "wk_end"])
        for code in ("BRK26", "MA50", "WASH", "WKUP"):
            sel = sub[f"SIG_{code}"] & longs
            if code == "WKUP":
                sel &= f.loc[idx, "wk_end"]
            for d in list(sel[sel].index)[::3]:
                out.append((t, d, "LONG", code))
        for code in ("QUIET", "FAIL"):
            sel = sub[f"SIG_{code}"] & ~longs
            for d in list(sel[sel].index)[::3]:
                out.append((t, d, "BEAR WATCH", code))
        for code in ("HEAVY_SELL_LOW", "BRK26_LIGHT"):
            sel = sub[f"SIG_{code}"] & ~longs & (sub["setup"] == "")
            for d in list(sel[sel].index)[:: max(1, int(sel.sum() // 6) or 1)]:
                out.append((t, d, "SKIP", code))
    return out


# from: PV scanner/learning.py:130 (pick_quiz)
def pick_quiz(analysed: dict, rng: random.Random | None = None, sizes: dict | None = None, index_like=None):
    rng = rng or random.Random()
    cands = quiz_candidates(analysed, sizes, index_like=index_like)
    if not cands:
        return None
    by = {k: [c for c in cands if c[2] == k] for k in QUIZ_ANSWERS}
    keys = [k for k, v in by.items() if v]
    return rng.choice(by[rng.choice(keys)])


# from: PV scanner/learning.py:140 (pick_quiz_set)
def pick_quiz_set(analysed: dict, n: int = 20, seed: int = 7, sizes: dict | None = None, index_like=None):
    """A balanced, de-duplicated set of real past cases (for the HTML snapshot)."""
    rng = random.Random(seed)
    cands = quiz_candidates(analysed, sizes, index_like=index_like)
    by = {k: [c for c in cands if c[2] == k] for k in QUIZ_ANSWERS}
    for v in by.values():
        rng.shuffle(v)
    out, used = [], set()
    while len(out) < n and any(by.values()):
        for k in QUIZ_ANSWERS:
            while by[k]:
                c = by[k].pop()
                if c[0] in used and len(used) < len(analysed):
                    continue
                out.append(c)
                used.add(c[0])
                break
            if len(out) >= n:
                break
    return out
