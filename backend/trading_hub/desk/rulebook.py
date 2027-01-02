"""H2 rule book: every rule the hub applies, in one place, each with what it is, why it is there and who set it. The numbers
are read from the code that enforces them (the A14 rule, the strategy cards, readiness, the personal limits), so this page
can't drift. Reference only: it changes nothing. Ported from OD desk/rulebook.py; H5 (PV's Rules tab) is `stocks()` below.

Where a rule names an old app's screen, `where` points at the hub tab that now shows it.
"""
from __future__ import annotations

from trading_hub.index import f49
from trading_hub.market import vix_readiness as readiness
from trading_hub.review import a14_scoring as a14rules
from trading_hub.review import scoreboard as process
from trading_hub.review.positions import CARDS
from trading_hub.risk.limits import loosest
from trading_hub.risk.plans import CARDS as PLAN_CARDS

YOU2, YOU10, YOU11, DESK = "You, 2 Nov 2026", "You, 10 Nov 2026", "You, 11 Nov 2026", "Desk default"
EXITS = "You, 5 Dec 2026 (EXITS.md)"
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _r(name, rule, what, why, who, where=""):
    return {"name": name, "rule": rule, "what": what, "why": why, "who": who, "where": where}


def book(limits_now: dict) -> dict:
    """limits_now: risk.limits.Limits(...).current() (values, pending, move)."""
    R, L = a14rules.rule(stop=CARDS["A14"]["stop"], time_dte=CARDS["A14"]["time"]), limits_now
    V = {k: loosest(L["values"].get(k)) for k in ("cap:A14", "cap:F49", "cap:total", "stress", "trade", "crash", "id:A14", "bad:A14")}
    cap, capf, capt, stress, move = V["cap:A14"], V["cap:F49"], V["cap:total"], V["stress"], L["move"]
    pc = lambda v: "not set" if v is None else f"{v:g}%"  # noqa: E731
    full2 = int((cap or 0) // R["worst_nav"]) if cap else None
    wait = {p["key"]: p for p in L["pending"]}
    soon = lambda k: f" Changes to {pc(wait[k]['new'])} from {wait[k]['effective']}." if k in wait else ""  # noqa: E731

    limits = [
        _r("One trade that goes badly", f"A bad result on any one trade costs no more than {pc(V['trade'])} of NAV." + soon("trade"),
           f"What each strategy loses when it goes wrong, not the most it could ever lose: an A14 {V['bad:A14'] or 28:g}% of its margin, a card with a stop 1.4 times its stop, a bare short put its stock 20% lower, anything else all it can lose.",
           "A size that survives a bad result is a size you can trade again next week. The A14 share is measured on your own closed trades; the others are a judgement.", "My suggestion, 24 Dec 2026 (yours to set)", "Book → Limits"),
        _r("10% crash", f"A 10% gap either way, with volatility moving with it, costs no more than {pc(V['crash'])} of NAV, per account." + soon("crash"),
           "The same repricing as the stress limit, for the kind of day that comes once in years.", "It is the day the stops do not work: the market opens past them.", "My suggestion, 24 Dec 2026 (yours to set)", "Book → Limits"),
        _r("A14 worst-case cap", f"All open A14 ids, each at its worst case, add to no more than {pc(cap)} of NAV, per account." + soon("cap:A14"),
           "Worst case is what an id loses if the index finishes at the worst possible price, whatever happens to volatility. The cap adds those up.",
           f"Before the cap, the ladder's worst cases could add up to most of an account, and one bad session could take a large part of it. The cap sets the most a bad month can take. At full size it fits {full2} ids." if full2 is not None else "Sets the most a bad month can take.",
           YOU10 + " (yours to change)", "Book → Limits"),
        _r("F49 worst-case cap", f"All open F49 ids, each at its worst case, add to no more than {pc(capf)} of NAV, per account." + soon("cap:F49"),
           "The same measure as the A14 cap, kept apart so each strategy has its own room.",
           "A far-from-the-money tent loses differently from an A14, so you asked for a cap per strategy. Set it before the first F49 trade: while it is not set, nothing limits them.", YOU11, "Book → Limits"),
        _r("Cap on every strategy together", f"Every open trade of every strategy, each at its worst case, adds to no more than {pc(capt)} of NAV, per account." + soon("cap:total"),
           "The strategy caps added up, with the strategies that have no cap of their own counted too.",
           "Separate caps can each look fine while the account as a whole carries more than you meant. My suggestion, not yet set by you.", "My suggestion, 11 Nov 2026 (yours to set)", "Book → Limits"),
        _r("Stress limit", f"A {move:g}% day either way, with volatility moving with it, costs no more than {pc(stress)} of NAV, per account." + soon("stress"),
           "The desk reprices the whole book, every strategy, for a sudden move up or down and takes the worse side.",
           "The worst-case caps are about expiry. This one is about tomorrow morning: a fall like 5 Nov 2026 (SPX −4.4%) comes in a single session, long before expiry, and hits every strategy at once.", YOU10, "Book → Limits"),
        _r("Over any limit", "No new id while an account is over a cap or the stress limit.", "The ladder shows 0 lots and the ribbon says the book is over your limits.",
           "Both accounts trade the same lots, so one account over its limit stops new ids in both.", YOU10, "Ideas → Index → Rule cards"),
        _r("Changing a limit", "A tighter limit applies at once. A looser one, or removing one, applies from the next US session. Every change is kept with its date.",
           "You change them in Book → Limits.",
           "A cap that can be raised in the minute you want to open a trade stops nothing. The one-session wait keeps the decision apart from the trade.", YOU11 + " (the wait was my suggestion)", "Book → Limits"),
    ]

    a14 = [
        _r("Size of one id", f"At full size an id loses {R['stop_nav']:g}% of NAV at its stop, which makes its worst case {R['worst_nav']:g}% of NAV.",
           "Size is set by what the stop can lose, not by margin or by how good the trade looks.", "Before this rule, size grew with confidence, and size added later roughly doubled the risk an id started with, which halved the return on the risk actually carried.", YOU2, "Ideas → Index → Rule cards"),
        _r("Same lots in every account", "Both accounts trade the same lots, worked out on the smaller NAV.", "The smaller account sets the size, so neither goes over the rule.",
           "One decision, one size. Different lots per account made the two books drift apart and doubled the tracking.", YOU2 + " (my choice of the smaller account)"),
        _r("Readiness scales it", "Full, three-quarter, half, quarter or stand aside: only the readiness bar changes the size.", "The lots on the ladder are the full-size lots times the readiness step.",
           "One size authority. No other panel, signal or feeling adds to or cuts the size.", "You, 22 Oct 2026", "Ideas → Market → SPY & warnings"),
        _r("Target", f"SPX: close at +{R['target']:g}% of margin. RUT: +{PLAN_CARDS['A14']['tp_by']['RUT']:g}%.", "A resting order can do this while you sleep: the Trade plan gives the price.",
           "Over 17 years the target is what makes the strategy work: with no target the model earns about 1% a year. For SPX +7% beat +10% and beat holding longer. "
           "For RUT +10% was a little better in both halves of the model test, and in both halves of your own 38 closed RUT A14s (5 Dec 2026).",
           YOU2 + "; RUT +10% approved 5 Dec 2026", "Book → Trades → Exit plans"),
        _r("Hard stop", f"RUT: close at −{R['stop']:g}% of margin. SPX: the same stop counts only when VIX ÷ VIX3M closed at {PLAN_CARDS['A14']['stop_ivts']['SPX']:g} or more that day; below it the plan says Review.",
           "Checked every day, not only on adjustment days. On SPX the curve exit below fires at the same line, so there the loss alone never closes it. If the term structure is unknown the stop counts. Under Review the time stop and pace exit still apply.",
           "Checking stops only on window days tripled the trades that lost more than half their margin (0.6% to 1.8%). "
           "Tested 5 Dec 2026 (model, gated entries since 2009): for SPX the stop was the most expensive rule, +2.1% a trade against +4.1% with none. "
           "Firing it only when the curve is flattening (0.95+) earned +2.4%, better in both halves, with the same worst trade. For RUT, dropping the stop doubled the bad tail, so it stays.",
           YOU2 + "; conditional SPX stop " + EXITS, "Book → Trades → Exit plans"),
        _r("Curve exit", f"SPX and RUT: close when VIX ÷ VIX3M closes at {PLAN_CARDS['A14']['regime_exit']['SPX']:.2f} or more, whatever the P&L.", "Near-term volatility has caught up with three-month volatility.",
           "Insurance, not profit. Tested 2 Jan 2027 (model, 442 entries since 2009): it cost a quarter to a third of the average gain (SPX +2.4% a trade to +1.6%, RUT +2.8% to +2.4%) and cut the worst months by about a third. "
           "Until then only RUT had a curve exit, at 1.00, and SPX left only when it was also down 20%: in October 2026 that was too late.", "You, 2 Jan 2027 (docs/research/STRATEGY_CHECK.md)", "Book → Trades → Exit plans"),
        _r("Time stop", f"Out by {R['time_dte']} days to expiry, whatever the P&L.", "The last week is where a small index move swings the P&L most (gamma).",
           "Leaving at 7 DTE beat 2 DTE at every entry length and halved the big losses.", YOU2 + " (my choice between 7 and 2)", "Book → Trades → Exit plans"),
        _r("No added size", "Never add lots to an open id. New risk is always a new id.", "An id keeps the lots it was opened with for its whole life.",
           "Adding to open ids more than doubled the book's worst case in the weeks before the 5 Nov 2026 fall.", YOU2),
        _r("Ladder cap", f"At most {R['cap']} open ids per ticker and account.", "No new id on a ticker that already has that many.",
           "Capping at 4 cost almost nothing in the model and cut the swings. Your worst-case cap now usually binds first.", YOU2, "Ideas → Index → Rule cards"),
        _r("Entry", f"One id per ticker a week, at the Friday expiry nearest {R['entry_dte']} days ({R['dte_lo']}–{R['dte_hi']}): on the {DAYS[R['entry_day']]}, or earlier in the week when the readiness bar reads full or three-quarter size for that ticker and every account is inside its limits.",
           "A midweek id replaces that week's Friday entry: it changes the timing, not the amount of risk. Now says 'midweek' when the conditions are met.",
           f"Entries at {R['dte_lo']}–{R['dte_hi']} days beat shorter ones, and a −5% shock costs about half as much at 45 days as at 14. You wanted to act on a good market without waiting for Friday; the two fixed conditions define 'good' in advance so it isn't judged in the moment. The entry day itself was never tested.",
           f"{YOU11} (Friday only from 2 Nov; midweek from {R['mid_from']})", "Desk → Today's pick"),
        _r("Strikes", "The desk's shape: upper long at spot, shorts about 0.3 sd below, lower long further down (SPX 0.38 sd under the shorts, RUT 0.44). No hand-picking.",
           "sd is the model's one-standard-deviation move to expiry, about 7% for SPX over 49 days. The shape is your own median A14 from ONE, in those units.",
           "Wider and narrower shapes were tested; none beat it per unit of drawdown. Fixing it removes one more decision. The far-from-the-money tent is a separate strategy, F49, with its own section below.", YOU2, "Ideas → Index → Rule cards"),
        _r("Tilt", f"The tent sits {R['tilt_sd']:g} sd higher when the index is more than {R['tilt_line']:g}% above its 20-day average, {R['tilt_sd']:g} sd lower when more than {R['tilt_line']:g}% below.",
           "A small lean with the short-term trend. Otherwise centred.", "Three separate regime structures added under a point a trade, so the regime acts through size and this small tilt only.", YOU2),
        _r("Review line", "At −6% the Trade plan says Review: hold to the target, stop, pace or time exit. No reshaping in the same expiry.", "It is a prompt to look, not an exit.",
           "In the model, leaving A14 this early cost more than it saved. Re-centring the tent after a move cut the average trade (SPX +2.1% to +1.0%, RUT +1.8% to −0.4%), and moving only the shorts up failed in 2018–26.",
           DESK + " (from your ONE history, 24 Oct); Review " + EXITS, "Book → Trades → Exit plans"),
        _r("Roll-out gates", f"The only adjustment is a roll out to a later expiry, same lots: only when the id's delta is beyond ±{R['delta_band']:g} a lot, only when the trade is under +3%, and never at 21 days or less.",
           "Delta a lot is how many dollars one lot gains or loses for a one-point move in the index. The Trade plan's Adjust? column reads 'roll out' or no from these. Roll-outs are untested: the model can't price two expiries yet.",
           f"You asked for a delta trigger in place of fixed weekdays. ±{R['delta_band']:g} a lot is about what a 1.5% index move does to an SPX id; a ±2 band breaks after a 0.8–1.2% fall and would have you adjusting constantly. From your 365 adjustments: on winners they helped 36% of the time, on small moves 44–47%, inside 21 days 38%. Shorts moved down hurt; roll-outs and shorts up helped. The band itself is untested.",
           f"{YOU11} (Monday, Wednesday, Friday until {R['delta_from']})", "Book → Trades → Exit plans"),
        _r("Pace exit", "A trade 3 weeks in whose return per day is under half your pace target is flagged 'Exit at next green'.", "It asks you to free the capital at the next close at 0% or better.",
           "You asked on 23 Oct for capital to turn over fast. Tested on 11 Nov in the model since 2009, at the approved size: with this exit the return was about the same (8.1% a year against 8.5%) and the deepest fall smaller (39% against 47%), though it earned less in 2018–26 (5.5% against 7.2%). "
           "Your other idea, closing a slow id only when the ladder is full and a new id is waiting, made no difference (8.4%, 43%): a fresh id did not earn more than the slow one it replaced. So the flag stays as it is.",
           "You, 23 Oct 2026 (tested 11 Nov)", "Book → Limits → Capital use"),
    ]

    F = f49
    tent = [
        _r("What it is", f"A put butterfly 1/−2/1 whose shorts sit one at-the-money straddle below the index (about 0.8 sd), at the Friday expiry nearest {R['entry_dte']} days. Upper long {F.UP_X:g} straddles above the shorts, lower long {F.LOW_X:g} below.",
           "The straddle is the at-the-money call plus put for that expiry: the market's own expected move. On 9 Nov that put the SPX tent at 7050/6950/6800.",
           "Your idea of 9 Nov: stay far enough below the market that an ordinary fall doesn't reach the shorts. Name a trade F49 in ONE and the desk reads it on this card.", "You, 9 and 11 Nov 2026", "Ideas → Index → Rule cards"),
        _r("Exits", f"Close at +{F.TARGET:g}% of the worst case, at −{abs(PLAN_CARDS['F49']['stop']):g}% of margin, on a close below the shorts, or at {F.TIME_DTE} days to expiry, whichever comes first. Never adjusted.",
           "Below the shorts the trade loses until its last two weeks, so the card leaves there.",
           "In the model the index closed below the shorts in 20% of trades, with a median loss of about 9% of the worst case at that close; held to expiry instead, the deepest fall was 86%. The target was reached first in only 9% of trades: most end at the time exit. "
           "Tested 5 Dec 2026: leaving at 7 days beat 14 in both halves (SPX +1.4% a trade against +1.0%, RUT +1.1% against +0.9%), same tail. The loss stop is yours and is not in any of these figures.",
           "You, 9 Nov 2026 (as tested); 7 days " + EXITS + "; stop: you, 28 Dec 2026", "Book → Trades → Exit plans"),
        _r("Size and entry", f"An id's worst case is {F.WORST_NAV:g}% of NAV at full size, scaled by the readiness bar, the same lots in every account. Fridays only, at most {F.CAP} ids a ticker.",
           "The same sizing as A14, because that is what the test used. The F49 cap in Your limits sits above it.",
           "These are the test's settings carried over, not choices you have made yet: change them if you want different ones. The midweek entry rule is A14's only.", "Carried over from the 9 Nov test (yours to confirm)", "Ideas → Index → Rule cards"),
        _r("How much to trust it", "SPX, 2009–2026, desk model: +4.6% a year, deepest fall 10.5%, 82% winners averaging +3.6% against losers averaging −7.7%.",
           "A rally pays at most the credit, about 6% of the worst case.",
           "The result rests on a skew fitted to 18 recorded days and on fills at mid. With the desk's older skew it was +1.8% a year; with doubled costs +0.4%. Treat the first trades as a trial at the smallest size.", "Model, 9 Nov 2026", "Ideas → Index → Rule cards"),
    ]

    market = [
        _r("What the bar measures", "The chance SPX falls 5% or more within 21 sessions after days like today. Normally about 16–17%.", "Each input (VIX level, VIX conditions, market warnings, sector rotation) gives its own odds from history; the bar uses the highest.",
           "One number in one language. The inputs overlap, so adding them up would double count.", "You, 22 Oct 2026", "Ideas → Market → SPY & warnings"),
        _r("Size from the odds", "Under 17% full size, 17–23% three-quarter, 23–30% half, 30% or more stand aside.", "This is the starting size for any new premium-selling trade.",
           "It is a tilt, not a shield: on 4 Nov it read normal, and the fall came the next day. Your limits are what protect the account.", DESK, "Ideas → Market → SPY & warnings"),
        _r("Sit-out days", "Stand aside when HYG falls 1.5% or more in a day, or the VIX is 40 or higher.", "Overrides the odds.", "Credit breaking or panic-level volatility: the days after these were the worst in the history tested.", DESK),
        _r("Term structure (VIX ÷ VIX3M)", "0.834 or less steep and calm; to 0.90 normal; 0.90–1.00 flat, stress building; 1.00 or more backwardation.",
           "When near-term volatility costs as much as longer-term, the market is paying up for protection now.",
           "A14s entered at 0.90+ lost on average since 2009 (model): one step down when flat, stand aside in backwardation. Calendars stand aside from 0.90.", DESK, "Ideas → Market → SPY & warnings"),
        _r("Below the 20-day average", "A14: one more step down when the index is below its 20-day average, unless the term structure is normal.", "Short-term trend, per index.",
           "Below the average with a normal term structure was among the model's best A14 cells, so it isn't penalised there.", DESK),
        _r("Front of the curve (VIX9D ÷ VIX)", f"A14: one step down at {readiness.FRONT_LINE:g} or more in a steep or normal term structure.", "Nine-day volatility running close to or above 30-day: stress at the very front.",
           "A14s entered like this did worse in all 16 splits tested since 2011.", DESK),
        _r("Thin RUT premium", "RUT A14: one step down when RVX is 3 points or less above VIX.", "RVX is the Russell's VIX.", "RUT moves about 1.2 times SPX; without extra premium for it, SPX is the better trade.", DESK),
        _r("Calendars and releases", "Calendars: one step down below the 20-day average, and one more with CPI, FOMC, payrolls, PCE or GDP inside 3 days.", "Applies to TimeEdge-style calendars only.",
           "Calendars entered under 0.90 and above the 20-day average averaged about +4% a trade in the model; the rest about −0.6%. Your June 2026 calendar losses were entries into a shock.", DESK),
        _r("Calendars paused", "SPX and RUT short calendars (TimeEdge, TimeZone): no new entries while paused. Held ones are managed as usual.",
           "They are left out of the Index and Today screens, the strategy map and the chain fetch, and staging one shows a warning. Switch: System → Settings → Index.",
           "Real trades to 1 Dec 2026: −$8.9k over 17 SPX/RUT calendars. The model prices longer-dated vol 4–9% high, so the backtest can't vouch for them either. Revisit with more recorded quotes.",
           "You, 19 Dec 2026", "System → Settings"),
        _r("F49 on watch only", "The far put tent stays on the Index board and in the signal log, but it is never a GO. Held ones are managed as usual.",
           "Staging one shows a warning and still sends. Switch: System → Settings → Index.",
           "With volatility corrected to recorded quotes and the gates passing it made −0.35% a trade on SPX and 0.0% on RUT since 2018, and it pays in the same markets as A14. Your 6 real trades all won: too few to tell. Look again after about 30 logged signals.",
           "You, 28 Dec 2026", "System → Settings"),
    ]

    cards = []
    how = {"gated": "adjust only on the gates", "your call": "adjusting is your call", "one": "one adjustment, then exit", "never": "never adjusted"}
    for name, c in PLAN_CARDS.items():
        if name in ("A14", "F49"):
            continue
        cal = "*" in (c.get("regime_exit") or {})
        bits = [f"target +{c['tp']:g}%" if c.get("tp") else "", f"stop −{abs(c['stop']):g}%" if c.get("stop") else "no P&L stop",
                f"out by {c['time_dte']} DTE" if c.get("time_dte") is not None else "out at 2/3 of the duration" if c.get("time_frac") else "no time stop",
                f"out by day {c['max_days']} in the trade" if c.get("max_days") else "",
                "close below the shorts (75+ day entries)" if c.get("below_shorts_from_dte") else "",
                f"close when VIX ÷ VIX3M ≥ {c['regime_exit']['*']:.2f}" if cal else "", how.get(c.get("adjust"), "")]
        if name == "Put BWB":
            why = ("Tested 5 Dec 2026 (model, gated, since 2009): SPX 60-day +1.5% a trade with this card, every P&L stop made it worse. "
                   "The 90-day lost 72% in its worst 5% of trades in 2018–26; the close-below-shorts exit cut that to 21%. RUT put BWBs showed no edge under any exit: the board marks them.")
            who = EXITS + " (tested)"
        elif name == "IF":
            why = "Your stop. The hub has no target, time exit or adjusting rule for iron flies, and has not tested any."
            who = "You, 28 Dec 2026 (untested)"
        elif name == "HV7":
            why = ("Set from your own closed trades in ONE on 24 Oct. It has one expiry and is entered with VIX at 27 or more, when the curve is often already inverted, "
                   "so it has no curve exit. The strategy itself showed no edge in the hub's test (−0.4% a trade, 95 trades).")
            who = DESK + " (from your ONE history)"
        else:
            why = ("Set from your own closed trades in ONE on 24 Oct. The model can't price two expiries well enough to test these. "
                   "The curve exit is my judgement, untested: front volatility catching up with back is what hurts a structure short the front month."
                   + (" It is 0.95 since 2 Jan 2027, the same line as A14, so there is one number to remember." if name == "Allantis" else "")
                   + (" The −15% stop is my judgement too (it had none)." if name == "Flyagonal" else "")
                   + (" Day 45 (5 Dec 2026, your 14 closed Allantis trades, one calm stretch): they peaked around +14% near day 25-30 and "
                      "closed near +2% after 66 days; closing by day 45 was better in both halves." if c.get("max_days") else ""))
            who = DESK + " (from your ONE history); curve exit " + EXITS + " (untested)"
        cards.append(_r(name, " · ".join(b for b in bits if b) + ".", "The Trade plan labels each open trade from its card.", why, who, "Book → Trades → Exit plans"))

    d = {"ahead": process.AHEAD, "quiet": abs(process.QUIET), "rough": abs(process.ROUGH)}
    score = [
        _r("No profit target", "The 1%-a-week target is retired. The scoreboard shows fall from peak, rules followed and your reads.", "The scoreboard is in rules and reads, not dollars.",
           "At a size the accounts survive, the model earns about 0.15% a week, so a 1% target could only be met by oversizing.", YOU10, "Review → Scoreboard"),
        _r("Rules followed", "Every decision is checked against the rules in force that day, from your fills in ONE. Nothing is typed.", "A decision reads 'as planned' or 'differed', with the reason.",
           "It scores what you control. A rule written later never marks down an earlier trade.", YOU10, "Review → Scoreboard"),
        _r("Your read of the week", f"One tap a day: quiet, normal or rough over the next {d['ahead']} sessions.",
           f"Quiet: SPX never closes more than {d['quiet']:g}% below that day's close. Rough: it closes {d['rough']:g}% or more lower at some point. Normal: in between.",
           "It builds a record of how well you and the desk read the market, against always saying quiet. It takes about 20 scored weeks to mean anything.", YOU10, "Review → Scoreboard"),
    ]

    always = [
        _r("Read-only", "The hub never transmits an order. Only Stage builds one, untransmitted, after you tick the box and type the symbol.", "Every flag is information. Orders are yours, in TWS.", "Your rule from the start.", "You, 10 Oct 2026"),
        _r("Marks must be complete", "A trade is labelled only when every leg has a price; otherwise the last fully priced total is used and dated, or it says Marks incomplete.", "Stops the plan reading a half-priced trade as a profit or a loss.",
           "After hours about half the legs can have no price, and the plan then showed false 'Close: target' labels.", "You, 9 Nov 2026", "Book → Trades → Exit plans"),
        _r("Warnings are information", "Event risk, overnight, stress signals and the gap what-if never change size or gates.", "They are there to be read, not obeyed.",
           "Several thresholds in them were my choice and are untested. Only the readiness bar sizes, and only your limits stop.", "You, 1 Nov 2026", "Desk → Heads-up"),
    ]

    return {"sections": [
        {"title": "Your limits", "note": "These sit above everything else.", "rules": limits},
        {"title": "A14", "note": f"SPX and RUT put broken-wing butterflies. In force from {R['from']}.", "rules": a14},
        {"title": "F49", "note": "The far-from-the-money put tent. A trial: 6 real trades so far, and no proven edge in the tests.", "rules": tent},
        {"title": "Reading the market", "note": "How the readiness bar gets its size.", "rules": market},
        {"title": "Other strategies", "note": "Card rules only, not yet reviewed in depth.", "rules": cards},
        {"title": "How you are scored", "note": "", "rules": score},
        {"title": "Always", "note": "", "rules": always}]}


# from: PV app.py:1327 (the Rules tab, H5)
SETUP_TRIGGERS = [
    ("Long", "BRK26", "Close > prior 26w high, vol ≥1.5×, up day, close in upper half; weekly not against"),
    ("Long", "MA50", "Close back above 50d after closing below it in last 3 days, vol ≥1.5×"),
    ("Watch only (no edge)", "WASH", "Small/mid caps only. New 26w low on ≥2× vol, then an up close in the top 40%. Did no better than buying any day "
     "in the test, so its evidence score keeps it out of the picks"),
    ("Adds 1× / weekly watch", "WKUP", "Week up ≥1.5 weekly s.d. (min 1%) on ≥1.5× weekly volume, close in upper half. Counts only with a "
     "daily 26w breakout or 50d reclaim; alone it is a weekly-watch note"),
    ("No new longs", "QUIET", "Small/mid. Within 2% of 26w low, vol <1×, below falling 50 < 200, RS < 0"),
    ("No new longs", "FAIL", "Small/mid. Light-volume rally tags falling 50d, closes back below"),
    ("Don't chase", "Light-volume breakout / rally", "New 26w high or big up day on <1× volume"),
    ("Washout watch", "Heavy selling at lows", "Down day ≥1.5× volume at the 26w low: never a short"),
    ("No call", "Index-like ETFs, pinned prices", "~40 index/sector/bond/commodity/crypto ETFs; median 10-day range <0.6%"),
]


def stocks(stock_settings: dict) -> dict:
    """H5: PV's rules, setups and the ITM diagonal trade plan, read from the Stocks settings so they match the cards."""
    from trading_hub.stocks import engine
    from trading_hub.stocks import options_structures as OB
    from trading_hub.stocks.rules import RULES, SURVIVOR_NOTE
    names = {**engine.LONG_SETUPS, **engine.BEAR_SETUPS}
    ic = (stock_settings.get("options") or {}).get("itm_diag") or {}
    dyn = ic.get("dynamic_short_delta") or OB.DYN_DEFAULT
    f = lambda b: f"{b[0]:.2f}–{b[1]:.2f}"  # noqa: E731
    lq, lw, sd = ic.get("long_delta", [0.80, 0.92]), ic.get("leaps_dte", [300, 560]), ic.get("short_dte", [14, 21])
    band, hyst = ic.get("dynamic_flat_band_pct", 0.5), ic.get("dynamic_hysteresis_pct", 0.15)
    tp = ic.get("profit_target_pct") or [50, 100]
    return {
        "rules": [{"code": k, "rule": RULES[k][0], "detail": RULES[k][1]} for k in ("R1", "R2", "R3", "R4", "R5", "R6", "SIZE", "REGIME") if k in RULES],
        "setups": [{"kind": k, "setup": names.get(s, s), "trigger": t} for k, s, t in SETUP_TRIGGERS],
        "itm_diag": {
            "validated": "tested 2022-25 out of sample with model (Black-Scholes) prices, not real chains; the 1.3 vol rule is unproven",
            "net_delta_max": float(ic.get("net_delta_max", 0.30)),
            "tiles": [
                {"label": "Long LEAPS", "value": f"{f(lq)}Δ", "sub": f"{lw[0]}–{lw[1]} DTE", "why": "Buy 1 call, January expiry preferred."},
                {"label": "Short call", "value": f"{sd[0]}–{sd[1]} DTE", "sub": "above the LEAPS strike", "why": "Delta follows the daily EMA 8 vs 21 mode."},
                {"label": "Short floor", "value": f"{float(ic.get('min_short_extrinsic_pct', 0.33)):g}% of spot",
                 "sub": f"min {float(ic.get('min_short_extrinsic_abs', 0.30)):.2f}", "why": "Least time value to collect. Provisional."},
                {"label": "Campaign stop", "value": f"{ic.get('campaign_stop_pct', 30)}%", "sub": "of LEAPS cost, net of short P&L",
                 "why": "Size so this is 2–3% of the account per trade."},
                {"label": "Profit target", "value": f"+{tp[0]}–{tp[1]}%", "sub": "of LEAPS cost", "why": f"Close the campaign at the first by +{tp[0]}%, at the latest +{tp[1]}%."},
                {"label": "LEAPS budget", "value": "5–10%", "sub": "of the account, all together", "why": "Tracked by hand."}],
            "modes": [{"mode": "up", "ema": f"above 21 by more than {band}% (+{hyst} to enter)", "delta": f(dyn["up"])},
                      {"mode": "flat", "ema": "inside the band", "delta": f(dyn["flat"])},
                      {"mode": "down", "ema": f"below 21 by more than {band}% (+{hyst} to enter)", "delta": f(dyn["down"])}],
            "checklist": [["1 Liquid", "Mega cap or liquid ETF."], ["2 > 200d", "Close above the 200-day MA."],
                          ["3 Wk EMA 8>21", "Weekly EMA 8 above EMA 21."],
                          [f"4 RSI {ic.get('rsi_min', 35)}–{ic.get('rsi_ideal_max', 50)}↑", "RSI(14) in range and rising."],
                          [f"5 Near MA {ic.get('pullback_near_pct', 1.5)}%", "Close within that % of the 20- or 50-day MA."],
                          [f"6 Vol ≤ {ic.get('vol_state_max', 1.3)}", "ATR10/ATR60 not expanding."],
                          ["7 No 20d-low break", "No close below the 20-day low in the last 5 days."]],
            "manage": OB.itm_rules(ic, None, None, "pullback")[:-1],
        },
        "survivor_note": SURVIVOR_NOTE,
        "exits": stock_exits(),
        "macro": macro_rules(),
    }


def macro_rules() -> list[dict]:
    """Macro/commodity ETF rules (docs/research/MACRO.md, 5 Dec 2026), read from stocks/macro.py so the page matches the view."""
    from trading_hub.stocks import macro as M
    who = {"tested": "Claude, 5 Dec 2026 (MACRO.md, tested)", "judgement": "Claude, 5 Dec 2026 (MACRO.md, judgement)"}
    out = [_r(r["title"], r["rule"], r["evidence"], M.EVIDENCE, who[r["tag"]], "Ideas → Market → Macro ETFs") for r in M.RULES.values()]
    out += [_r(f"Drivers: {g['label']}", g["why"], "Watched: " + ", ".join(M.DRIVERS[k][0] + (" (helps when rising)" if sgn > 0 else " (helps when falling)")
                                                                     for k, sgn in g["drivers"]) + ".",
               "Standard macro links. Context only: the test found they don't time trades.", who["judgement"], "Ideas → Market → Macro ETFs → Drivers")
            for g in M.GROUPS.values()]
    return out + bounce_rules() + falling_rules() + trend_rules()


def bounce_rules() -> list[dict]:
    """Triple oversold bounce on SPY/QQQ/IWM (docs/research/BOUNCE.md, 19 Dec 2026), read from stocks/bounce.py."""
    from trading_hub.stocks import bounce as B
    from trading_hub.stocks import dips as D
    R, who = B.RULES, "Claude + Gemini research, re-checked by Claude 19 Dec 2026 (BOUNCE.md, tested on model prices)"
    return [
        _r("Oversold bounce: entry", f"SPY, QQQ or IWM closes above its {R['trend_len']}-day average, its {R['slope_len']}-day average is higher than "
           f"{R['slope_bars']} sessions ago, %B under {R['pctb_max']:g}, "
           f"RSI(2) under {R['rsi_in']:g} and Stochastic %K({R['stoch_len']}) under {R['stoch_max']:g}. Decide after 15:30 ET on the "
           "forming bar.", f"Buy a ~{R['dte']} DTE call debit spread: long the at-the-money call, short the {R['short_delta']:g}-delta call.",
           B.EVIDENCE, who, "Ideas → Stocks → Bounce"),
        _r("Oversold bounce: exit", f"First close with RSI(2) above {R['rsi_out']:g}, or the {R['max_hold']}th trading day. No stop.",
           "Close the spread in the last hour. The debit is the most it can lose.",
           "Every other exit tried (close above the 5-day or the middle band) did worse.", who, "Ideas → Stocks → Bounce"),
        _r("Oversold bounce: size", "Debit of each trade = 3% of NAV (stocks.bounce.risk_pct). Two or three ETFs firing together split "
           "one trade's budget.", "One trade per ETF; a repeat signal while it is open is not an add.",
           "Clusters are one market bet. Sharing the budget caps a bad day across all three; with the 50-day filter it cut growth "
           "as much as drawdown, so it is a safety cap, not an edge.", who, "Ideas → Stocks → Bounce"),
        _r("Index dips in shares", f"SPY, QQQ or IWM closes above its {R['trend_len']}-day average with the {R['slope_len']}-day rising and RSI(2) under {R['rsi_in']:g}. "
           f"Out after RSI(2) closes above {R['rsi_out']:g}, or after {R['max_hold']} trading days. No stop.",
           f"Buy and sell shares at the next US open: {D.SIZE['size_pct']:g}% of the account per ETF, {D.SIZE['strict_pct']:g}% once the strict bounce fires too "
           "(that starts the ten days again). Half of both for the first 20 trades. On a strict signal take these shares or the call spread, not both.",
           D.EVIDENCE, "Claude research, 25 Dec 2026 (DIPS.md, tested on daily bars)", "Ideas → Stocks → Bounce → Every dip"),
    ]


def falling_rules() -> list[dict]:
    """The falling-market tools (docs/research/FALLING.md, 25 Dec 2026), read from stocks/falling.py. The MES short is the exposure page's."""
    from trading_hub.stocks import falling as F
    C, who, where = F.CFG, "Claude research 25 Dec 2026 (FALLING.md)", "Ideas → Stocks → Falling market"
    return [
        _r("Falling market: managed futures slice", f"{C['fund_pct']:g}% of each account in {', '.join(F.FUNDS)}, a third each, in every market "
           "(stocks.falling.fund_pct).", f"Top up or trim when it is more than {C['drift_pct']:g}% away from its target.", F.FUND_EVIDENCE, who, where),
        _r("Falling market: bear put spread", "Only when you are bearish yourself, and only while the S&P 500 is under its 200-day average.",
           f"XSP, about {F.DTE} days out: buy the {100 * F.BUY_DELTA:g}-delta put, sell the {100 * F.SELL_DELTA:g}-delta put. Debit = {C['put_risk_pct']:g}% of the "
           f"account at most. Out on a profit with RSI(2) under 10, or after {F.HOLD} trading days.", F.PUT_EVIDENCE, who, where),
    ]


def trend_rules() -> list[dict]:
    """The six-fund monthly trend (docs/research/OUTSIDE_IDEAS.md, 28 Dec 2026), read from stocks/trend6.py."""
    from trading_hub.stocks import trend6 as T
    return [_r("Fund trend, once a month", f"At the last close of the month hold {', '.join(T.FUNDS)} only where the last {T.LOOK} sessions beat T-bills. Share = ({100 * T.TARGET:g}% / {len(T.FUNDS)}) ÷ "
               f"the fund's own yearly swings over {T.SWING} sessions, never over 100% in all. The rest in T-bills.", f"Buy and sell at the next open, then leave it for the month. {T.CFG['fund_pct']:g}% of each account to start (stocks.trend_funds.fund_pct). A diversifier, not a money-maker.",
               T.EVIDENCE, "Gemini's idea, re-run by Claude 28 Dec 2026 (OUTSIDE_IDEAS.md)", "Ideas → Stocks → Fund trend")]


def stock_exits() -> list[dict]:
    """Stock/ETF exit rules (EXITS.md part 1, approved 5 Dec 2026), read from stocks/exits.py so the page matches the plans."""
    from trading_hub.stocks import exits as X
    T, J = EXITS + " (tested)", EXITS + " (judgement, untested)"
    out = []
    for code, s in X.SETUPS.items():
        stop = f"entry − {s['stop_atr']:g} ATR" if s.get("stop_atr") else "50-day − ½ ATR, kept 1–2.5 ATR from entry"
        exit_ = "no target; exit on a daily close below the 50-day" if s["trail"] else f"take profit at entry + {s['target_r']:g}R" + (
            f"; review at {s['review']} sessions" if s.get("review") else "")
        out.append(_r(f"{code} plan" + (" (chart states)" if s.get("tag") else ""), f"Stop {stop}; {exit_}.", s["entry"], s["tested"],
                      J if s.get("tag") == "judgement" else T, "Ideas → Stocks → Ideas → Exit plan"))
    out += [
        _r("Size from the stop", f"Risk {X.RISK_PCT[0]:g}–{X.RISK_PCT[1]:g}% of the account at the stop on each stock trade; WASH half of that.",
           "R is the distance from entry to the stop. The Exit plan shows shares per $1,000 at risk.",
           "The A14 lesson carried over: size from what the stop can lose, not from conviction.", J, "Ideas → Stocks → Ideas → Exit plan"),
        _r("Adds", "Add only after a new close above the entry high, with the stop moved to entry. Never add to a washout.", X.NEVER,
           "Adding to a loser turns a planned loss into an unplanned one.", J),
        _r("Held positions", "Above the 50-day: Hold, line at the 50-day − ½ ATR. Below the 50-day but above the 200-day: Review, out on a close below the 20-day low. Below both: Act.",
           "A position not opened on today's signal is judged on the 50-day trail, the tested rule that fits it. A short put in the money is Act whatever the trend.",
           "The 50-day trail is tested; the 20-day-low and 200-day lines are judgement.", T + "; lines " + J, "Book → Stocks held"),
        _r("Drivers", "Correlation and trend of SPY, the best-matching sector ETF, two peers, the 10-year yield, the dollar, crude and gold. Context and sizing only.",
           "When the sector ETF and the main macro driver both point against the position: half size for new entries, no adds.",
           "Exiting on SPY below its 50-day, VIX ÷ VIX3M at 1.0 or a fading relative strength lowered returns in both halves for every setup: "
           "by the time the macro signal fires, the stock's own price has usually said it.", "Exit triggers tested; half-size rule " + J, "Book → Stocks held"),
    ] + [_r(t.split(":")[0], t.split(":", 1)[1].strip()[:1].upper() + t.split(":", 1)[1].strip()[1:], "Once the stock rule says the thesis is over, this is how the structure gets out.",
            "Structure rules are PV's cards (existing) unless marked judgement.", "PV / " + EXITS) for _, t in X.STRUCTURE_RULES]
    return out
