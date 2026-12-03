"""The chat's rules, as tags every explanation cites (idea from Gemini's app,
rewritten so nothing overstates the evidence).

Numbers are quoted from the Claude chat's tests (TradingView data; SPY since
1993; 25 mega caps and 25 Russell 2000 names on daily and weekly bars).
"""

RULES = {
    "R1": ("Rule 1 · 1.5-2x own average",
           "Ignore volume unless it is at least 1.5-2x the stock's own 50-day average; 2x is strong."),
    "R2": ("Rule 2 · trust heavy, distrust light",
           "Heavy-volume breakouts kept going (small caps +1.9% vs normal over 4 weeks, mega caps +0.3%). "
           "Light-volume rallies faded (mega caps about -0.5%). Distrust means don't chase, not short."),
    "R3": ("Rule 3 · heavy selling is not a short",
           "Heavy-volume 26-week lows in small caps beat their normal 4-week return by about +2.4% "
           "(usually forced selling: margin calls, stops, funds dumping losers). Quiet 26-week lows did about -0.4%."),
    "R4": ("Rule 4 · weekly bar first",
           "After big up weeks on heavy volume, mega caps were higher 4 weeks later 61% of the time vs 54% on light volume."),
    "R5": ("Rule 5 · index volume = regime only",
           "On SPY since 1993 (QQQ, IWM the same) heavy- and light-volume versions of a move had near-identical "
           "10-day results. QQQ heavy-volume bounces below the 50-day: 77% saw a further 3% drop vs 62% on light volume."),
    "R6": ("Rule 6 · momentum lives over 3-12 months",
           "One-week moves tend to partly reverse; relative strength over 3-12 months persists."),
    "SIZE": ("Size",
             "Small ≤ $7B, mid $7-30B, large > $30B. Each setup's points come from its own size bucket's "
             "measured edge, shrunk toward the all-size edge (k=300 events); index ETFs score 0 (context only)."),
    "EVID": ("Measured on your list",
             "Edge = average 20-day return after the signal minus that stock's normal 20-day return, "
             "measured over the cached history. Survivor bias: today's lists are survivors, which flatters longs "
             "and hurts shorts."),
    "REGIME": ("Regime",
               "Distribution days: 5+ in 25 sessions was followed by normal returns, so they are information only. "
               "Panic days (90%+ NYSE volume in decliners) leaned up: SPY +1.0% over 10 days vs +0.4% normal, "
               "but 41% of the time it fell another 3% first."),
}

SURVIVOR_NOTE = ("Survivor bias: every evidence number here is measured on stocks that exist today. Stocks that "
                 "collapsed or were delisted are missing, which flatters longs and hurts shorts. Close-to-close, "
                 "before costs. Research/education only.")


# from: pv scanner/rules.py:42
def tag(rule: str) -> str:
    return RULES.get(rule, (rule, ""))[0]
