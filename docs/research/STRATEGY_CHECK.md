# Every strategy checked, and what to do when the market turns (2 Jan 2027)

Source: Bhavik, 2 Jan 2027: "check if each strategy is technically and fundamentally correct ... do various level of back testing", "nothing's for
the short market", "how can app help me make that switch". He then picked "New rules and the switch list". Code and output: `research/strategy_check/`.

**Verdict.** Of 22 strategies, 8 stay as they are, 4 get a changed rule, 8 stay small or only under a condition, 2 stop or are swapped for
shares. In a fall, close what broke its own line and hedge half of what is still long. No bearish option trade earns enough to live on.

## 1. How far to trust it

| Level | What it is | Limit |
|---|---|---|
| Model prices, index, 2009 to 2026 | `index_bt` and `exits_bt`, weekly entries, real index, VIX and VIX3M closes | Option prices come from a formula, checked against recorded quotes only since October 2026 |
| Model prices, 78 stocks, 2019 to 2026 | `structures_bt` with the hub's own strike picker, filled at the mid, on tight and on normal quotes | Companies that still exist, so too kind |
| Recorded TWS quotes, 9 Oct to 31 Dec 2026 | What the hub itself saved | One fall and one rebound |
| Real daily prices | Share setups, dips, the 200-day light (S&P from 1950) | Own short versions of two share setups |

Most ranges include zero. A rule was changed only where the difference held in both halves, or where it cuts the worst case at a known cost.
Averages are per trade: of margin for index trades, of the money paid or at risk for stock options, of the strike for cash-secured puts.

What the recorded quotes say (54 daily entries, % of the money at risk): at the mid SPX A14 made 3.6%, RUT A14 lost 1.0%, and F49 lost 6.5% and 3.0%.
Crossing the whole recorded bid-ask on every leg, all of them lost (SPX A14 −5.2%, RUT A14 −25.6%). Nobody fills four legs that badly, but it shows
that the fill decides these trades, and that this fall alone does not confirm the model's averages.

## 2. What changed in the hub (all of it warns, nothing is refused)

| Rule | Before | Now | Why | Kind |
|---|---|---|---|---|
| A14, SPX and RUT: curve exit | RUT at VIX/VIX3M 1.00, SPX at 0.95 only when down 20% | Both out at a close of 0.95 or more. RUT keeps its −20% stop | Insurance: SPX average 2.4% to 1.6%, RUT 2.8% to 2.4% (with stricter option prices 0.8% to 0.6% and 1.7% to 1.1%). Worst SPX trade −46% to −36%, RUT unchanged at −60%, and the worst months by about a third | Tested, costs money |
| Fly + call diagonal: curve exit | 1.00 | 0.95 | One number to remember, same risk under its short puts | Judgement |
| A14 and short puts while the S&P is under its 50-day average | nothing said | Warning, half size at most for A14, no new short puts | SPX A14 −1.2% on 33 entries; put spreads −1.6% against +0.8%; cash-secured puts +0.1% against +0.5% | Tested, few cases |
| F49 put fly while VIX is at 70% or more of its 60-day high | amber | red | SPX +1.8% under the line, −0.7% over it; RUT +1.7% and −0.1% | Tested, held in both halves |
| Cash-secured put: least pay | 1% of the strike | 1.5% | Under 1.5%: +0.1%. Over 2%: +0.7% | Tested |
| Put spread: least credit | 10% of the width | 12% | 10 to 12%: −0.2%. 12 to 15%: +2.3%. About a quarter as many pass | Tested |
| ZEBRA, call spread, PMCC: quotes wider than 3% | a note | red | ZEBRA +5.0% on tight quotes, −0.5% on normal ones. PMCC −1.1% and −5.2% | Tested, range includes zero |
| All ZEBRAs and call spreads together | no limit said | warning over 3% of the account | They fall on the same day | Judgement |
| Put broken-wing fly (BWB) | 60 to 90 days | 80 to 95 days | Same average, worst trade −38% instead of −102% | Tested |
| Calendars | paused | no new ones | Recorded quotes this fall: SPX −1.8%, RUT −5.4% | Real quotes, one fall |
| Call spread | follow a jump | shares first | −13.3% on normal quotes, −5.9% on tight ones, +6.5% only at the mid | Tested |

Counter-evidence for F49: in the rebound since November most entries that broke the 70% line still made money. That is one rebound.

## 3. Tried and left out

- **−25% stops** on the put fly, ZEBRA and PMCC, and −35% on call spreads: no better or worse.
- **A curve exit at 1.00 for the put fly:** average 0.8% became 0.0%.
- **F49 out at 10 to 14 days**, a "2 times credit" stop for cash-secured puts, 30 against 45 days for bounces: no gain.
- **Bear call spreads for income, and holding bearish options all through a fall:** no edge. A bear put spread is about break-even (−1.1% any day, +2.9% after a bounce,
  the ranges overlap), so it stays for his own view, 1% of the account at most.
- **Selling everything when the 200-day light turns on:** share setups with their own stops earned as much with the light on as off.

## 4. Which switch for the whole book

S&P 500 without dividends, acting at the next close, 3 basis points a change.

| Rule | A year, Oct 2009 to 2026 | Worst fall | Changes | Since 1990 |
|---|---|---|---|---|
| Hold | 11.8% | −34% | 0 | 8.5%, −57% |
| **200-day light: hedge half** | 9.8% | −26% | 49 | 7.8%, −38% |
| Light: all out | 7.4% | −21% | 49 | 6.6%, −22% |
| Light or curve at 1.00: half | 9.5% | −20% | 163 | not testable |
| Five stages | 7.4% | −20% | 237 | not testable |
| Three colours | 3.4% | −19% | 520 | not testable |

The light with half a hedge stays. It leaves most of a fall in place, but it is cheap, rare and simple. Rules with more steps took a few points
off the worst fall for three to ten times the changes and, mostly, a lower return.

## 5. The "Market turned" list (C37)

Steps, read on finished daily closes: **calm**, **caution** (VIX/VIX3M closed at 0.95 or more, or the S&P closed under its 50-day; ends when the curve is under 0.90 and the
S&P is back over it), **turned** (the 200-day light is on), **back on** (five sessions after it went off). Only the light is a tested switch. Caution is a warning.

Order of work once turned: index tents over the curve line, short puts under their strike, calls and shares that broke their own line, then
one hedge for half of what is still long. The order is judgement: what loses fastest goes first. A missing reading makes the step "not known", never calm.
