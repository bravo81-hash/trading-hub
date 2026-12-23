# Stock option structures: which ones earn their place? (22 Dec 2026)

Bhavik asked for every strategy to be ranked by edge and the noise taken off the app. The index strategies already had
tests (`INDEX_BACKTESTS.md`, `STRATEGY_REVIEW.md`). The stock structures had none, so this replays all of them the same way.

**Everything here is on modelled option prices.** The hub has no stock option history. Read the order of the list, not the
second decimal.

**Read this first (23 Dec 2026).** The table under "Result" opened every shape every fifth day, at a cost that turned out too
kind. Replaying the cards exactly as the hub offers them, at normal bid-ask widths, changes the picture:

| Card | Shown on | After costs | 95% range | All fills at mid | Tight quotes (3%) | $30 stock | First table |
|---|---|---|---|---|---|---|---|
| **Cash-secured put** (% of the strike) | 17% of looks | **+0.43%** | 0.20 to 0.60 | +0.57% | +0.49% (0.26 to 0.65) | +0.32% (0.10 to 0.49) | +0.23% |
| **Bull put spread** | 27% | **+0.4%** | -0.7 to 1.4 | +2.4% | +1.0% (-0.1 to 2.0) | -1.1% (-2.2 to -0.1) | +0.9% |
| **ZEBRA** | 3% | **0.0%** | -6.5 to 6.1 | +11.5% | +5.5% (-1.4 to 12.0) | -1.9% (-8.4 to 4.2) | +5.2% |
| **Call diagonal** (one short call, no rolls) | 21% | **-4.8%** | -7.0 to -2.9 | +3.9% | -0.7% (-3.0 to 1.5) | -6.8% (-8.8 to -4.7) | +1.0% |
| **Bull call spread** | 38% | **-11.8%** | -16.9 to -7.3 | +8.1% | -4.0% (-9.7 to 0.8) | -18.1% (-23.1 to -13.7) | +4.0% |

- **Run again the same day with the commission Bhavik really pays:** US$1.36 per contract and side, where the first run used the
  equal of US$0.50 on a $100 stock. The bull put went from +0.8% to +0.4%, ZEBRA from +2.3% to 0.0%, the diagonal from -4.5% to
  -4.8%, the bull call from -9.5% to -11.8%; the cash-secured put did not move.
- **Most of ZEBRA's drop is not commission.** At the mid, where no cost counts, it fell from +13.4% to +11.5%, because the second
  run looked on slightly different days. Two points either way is what its numbers are worth.
- "After costs" crosses a bid-ask of 6% of each leg's price, at least 3 cents on a $100 stock, in and out. On the recorded
  chains (23 Nov 2026) QQQ was 1-4% wide, NVDA 3-10%, a mid cap (INSM) 12-58%. So 3% is an index ETF, 6% a big stock.
- **The bull call spread and the diagonal are only as good as the fill.** The bull call gives back its whole edge when you
  give up about a third of a 6% bid-ask. That was true in 2018-21 and in 2022-26.
- **The cash-secured put is the only card whose range stays above zero** at every cost and IV setting. It is small.
- **The bull put spread made its money before 2022:** +1.7% to 2021, -0.3% since. With option prices 10% cheaper than assumed
  it loses 0.3%, 10% dearer it makes +1.2%. On a $30 stock it loses, with its whole range below zero.
- Per 30 days held: cash-secured put +1.15%, bull put +1.11%, ZEBRA 0.00%, diagonal -7.35%, bull call -12.60%.
- Closing at the next morning's open instead of that day's close changes no verdict. Raw output with every case, chart state and IV
  regime: `research/structures_bt/card_exact.txt`.
- Not in it: earnings, real skew and term structure (the diagonal needs them most), names that died.

These were many structures on one data set, with no allowance for having looked at so many. The credit minimums (10% of the
width, 1.0% of the strike) were picked on the same years. Treat every number as a lead; the signal log (Review) collects the
forward evidence.

## How it was tested (first pass, 22 Dec)

- 78 most traded US stocks and ETFs, Dec 2017 to Nov 2026, a new entry every fifth trading day: about 33,000 entries per
  structure. Script and raw output: `research/structures_bt/`.
- The hub's own chart classifier sets the state and the support line. Entry at the next day's open, exits on daily closes
  at each structure's own rule.
- Option prices: Black-Scholes on trailing realised volatility × 1.05 with an equity skew.
- Costs: "half cost" is 0.75% of each leg's price per side, "full cost" is 1.5%, both plus commission. Half cost is the headline.
- The result is the average % of the money at risk per trade (cash-secured put: % of the strike). The range is a 95%
  bootstrap interval over months, so overlapping trades don't make it look tighter than it is.

## Result (first pass)

| Structure | Average per trade | 95% range | At full cost | Won | Verdict |
|---|---|---|---|---|---|
| Long 60-delta call | +9.4% | 3.6 to 15.6 | +7.8% | 29% | Reference: the stock's own rise, with leverage |
| ITM call | +6.4% | 2.4 to 10.5 | +4.8% | 32% | Reference |
| **ZEBRA** (55-95 days) | +5.2% | 1.0 to 9.5 | +2.4% | 32% | **Keep.** At 35 days the range includes zero (+3.4%) |
| **Bull call spread** | +4.0% | 0.0 to 8.3 | 0.0% | 32% | **Keep**, only at a good fill: full cost eats all of it |
| Shares | +2.0% | 1.2 to 2.7 | +2.0% | 35% | Reference |
| **Bull put spread**, sell 20 delta, buy 5 delta | +0.9% | 0.0 to 1.8 | +0.4% | 81% | **Keep, new shape.** Without the support exit +1.5% (0.2 to 2.7), 88% won |
| **Call diagonal / PMCC** | +1.0% | -0.9 to 3.2 | -1.1% | 40% | **Keep, unproven.** Range includes zero |
| **Cash-secured put**, 20 delta | +0.23% of the strike | 0.12 to 0.33 | +0.20% | 82% | **New card.** Worst trade -31% of the strike |
| ITM diagonal (one short-call cycle) | -1.5% | -1.7 to -1.3 | -3.7% | 33% | Kept: the test covers one cycle only, the real trade rolls the short many times |
| Asymmetric iron reversal | -0.9% | -4.5 to 2.6 | -8.2% | 40% | **Removed** |
| Big lizard | -2.1% | -4.4 to 0.1 | -5.6% | 71% | **Removed** |
| Jade lizard | -3.8% | -6.4 to -1.2 | -10.3% | 65% | **Removed** |
| Bull put spread, old narrow shape | -3.8% | -5.7 to -2.2 | -9.3% | 57% | **Replaced** by the wide one |
| Iron condor | -5.4% | -6.9 to -3.7 | -12.3% | 59% | **Removed** |
| Bearish iron reversal | -10.1% | -14.6 to -6.0 | -14.3% | 36% | **Hedge only.** Costs money on average, made about +60% of risk when the index fell more than 5% (one-off check, not in the script) |

Also tested, not in the hub's cards: collar +0.8%, call back-ratio +1.2% (range includes zero), double calendar -2.9%,
bear ZEBRA -10.6%.

## What it says

0. **What was removed for costs, and what was measured to lose.** The jade lizard, iron condor and narrow put spread lost
   with their whole range below zero. The asymmetric iron reversal (-4.5 to 2.6) and the big lizard (-4.4 to 0.1) did not: no edge
   was found, but none was ruled out. They went because trading four legs cost 4-7% of the risk, even at the kind cost.
1. **Four-leg credit structures lose to their own costs.** At mid prices the jade, condor and lizard all look fine
   (+1 to +6%). Trading that many legs in and out costs 3-7% of the risk, more than they earn. The old narrow put spread
   had the same fault.
2. **What makes money on stocks is being long them.** The debit structures win because the stocks rose. They lost in 2018
   and 2022, as shares did.
3. **Selling puts pays only if the premium is fat enough.** Wide put spread by credit ÷ width: under 10.1% lost 0.9%,
   10.1-10.5% made 0.4%, above 12% made 4%. Cash-secured put by premium ÷ strike: under 1.15% made nothing, above 1.5%
   made 0.4% and more. The cards' minimums (10% of width, 1.0% of the strike) sit at the bottom of that; more is better.
4. **The chart state doesn't change the order.** No state turns a losing structure into a winner. A one-off check with the VIX
   gates that used to guard the jade card (not in the script) didn't rescue it either.
5. **The support exit costs a little.** Closing a short put when the stock closes under the strike brings the spread
   from +1.5% to +0.9%, and cuts the worst trade from -100% to -89% (cash-secured put: -59% to -31% of the strike). The
   approved exit rule in `EXITS.md` 1.4 stays.

## What changed in the app

- Stocks → Ideas: jade lizard, big lizard, iron condor and asymmetric iron reversal cards gone. The Desk strategies tab
  (ten model structures side by side, mostly the same losers) gone.
- Bull put spread: short leg 15-25 delta (nearest 20), long leg 2-9 delta (nearest 5), credit at least 10% of the width.
- Cash-secured put: 15-25 delta, 24-45 days, premium at least 1.0% of the strike; an extra card when the account has the cash.
- Friction is shown as % of the credit on credit trades (check above 10%, fail above 25%), because that is what kills them.

On a recorded chain (23 Nov 2026) the wide spread was refused on QQQ (credit 8% of the width) and failed on NVDA
(crossing the spread costs 30% of the credit), while the cash-secured put passed on both. Expect the spread card rarely.

## Weak points

- Modelled prices. Real skew and real bid/ask differ by name; the 1.05 volatility premium is a guess, and the credit
  results lean on it.
- Today's most traded names, so past failures are missing. That flatters everything long.
- Earnings dates are not removed, so single-stock gaps are in the results. The hub checks earnings before showing a card.
- Weekly entries overlap. The ranges allow for that, the trade counts don't.
