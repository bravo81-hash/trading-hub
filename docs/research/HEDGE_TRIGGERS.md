# When to hedge a long book (25 Dec 2026)

Source: Bhavik's request for the Exposure and hedge page (C19): "I'd like to know my exposure for short or long side so if and
when there triggers, I can use ES or MES futures or SPY stocks to hedge". This page is the test behind the page's lights.
Script and full output: `research/hedge_bt/` (`triggers.py`, `results.txt`).

**Verdict: a hedge is insurance, not a profit.** Every rule tested cost money over the years and every one made the worst fall
smaller. The best trade-off is the S&P under its 200-day average with a 1% band, which is the page's light. VIX over VIX3M is shown
as a warning only.

## 1. The test

- Each rule is on or off at a day's close. While it is on, the whole S&P is shorted from that close (or the next one, the "LATE"
  block, to check that acting a day later changes little) until the rule goes off.
- SPX closes from 1990, VIX and VIX3M from 2007 (VIX3M starts there). Yahoo chart files.
- No dividends, 2 basis points a switch, no interest on the futures.
- Columns: how often the rule is on, how many times it turned on, the S&P's yearly return while on, what the hedge earned a year
  (negative is its cost), the worst fall bare and hedged, and the S&P 20 days after the rule turned on against any 20 days.

## 2. Results (from 1990, acting at the same close)

| Rule | On | Times on | Hedge a year | Worst fall, bare | Hedged |
|---|---|---|---|---|---|
| Under the 200-day average | 25% | 126 | −3.1% | −56.8% | −28.8% |
| **Under it by 1%, back over by 1%** | 25% | 55 | −2.7% | −56.8% | −22.4% |
| Under the 50-day average | 33% | 332 | −5.6% | −56.8% | −41.7% |
| 50-day under the 200-day | 24% | 17 | −1.8% | −56.8% | −33.9% |
| 5% off the year's high | 32% | 165 | −4.9% | −56.8% | −30.1% |
| Always short a quarter | 100% | 1 | −2.4% | −56.8% | −45.7% |
| VIX over 25 | 17% | 173 | −4.4% | −56.8% | −50.0% |

From 2007, with the VIX curve: VIX over VIX3M was on 11% of days, cost 2.6% a year and still left a −43.3% fall; joined to the
200-day rule with "and" it left −44.4%, with "or" −20.1% at 4.5% a year. Acting one close later moved the banded 200-day rule
from −22.4% to −22.5%.

**On years that played no part in the choice** (1950 to 1989, `--early`): the banded 200-day rule took the worst fall from −48.2% to
−20.6% for 0.2% a year, on 39 times. Its weak spot is a crash in a day or two: acting one close later, the 1987 crash left it at
−36.5%. So the light holds up outside the years it was picked on, but it is no protection against a sudden gap.

**On a mixed book** (from the short strategies test, G32): an MES short of half the book while the light was on cut the
worst fall of a half SPY, half put-selling-index book from −47% to −27% since 2007, at about 0.9% a year, and made the loss smaller
in all 7 falls since 2000.

## 3. What the page does with it

- **S&P under its 200-day average** (validated): on at a close 1% under the average, off at one 1% over it. 55 times on in 37
  years, so it rarely flips back and forth. Shown with the line it turns on at and how far that is from the last price.
- **VIX over VIX3M** (warning only): near-term fear above three-month fear. The S&P often bounced hard on those days, so it is not
  a reason to hedge by itself.
- **Too long after a 5% fall** (judgement, not tested): how long the book would be after a 5% fall against his own line, 1.5 ×
  net value until he types one.

## 4. What a size on the page can and can't say

- Exposure is the price move alone at each point, volatility standing still from there. The P&L line has volatility moving all the
  way. Short options therefore lose a little faster in a fall than the exposure says.
- With an option trade, a US share or an index future unpriced, no size is shown (the phone says to check on the PC). Shares in
  another currency and futures the hub can't tie to the S&P are named as not counted.
- The SPY put is the standard monthly (SPY always lists it) at a model price from the SPX options recorded last, never a quote.

The lights never place, stage or size anything by themselves. The hedge's size is his pick on the page.
