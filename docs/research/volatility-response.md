# How volatility answers a market move, and nine more volatility readings (27 Dec 2026)

Source: Bhavik asked what in Greeks, volatility, skew, term structure or trend could still help. Scripts and full output:
`research/vol_response/`. This page is the test behind the "As measured" row of the Stress test (C21), the volatility page (E7) and F49's
"VIX after a scare" warning (F16).

## 1. When the index falls 1%, how much does an option he already holds move?

**About 0.65 points of 30-day volatility, not the 1.5 the hub used.**

- At-the-money 30-day volatility does rise about 1.5 points for each 1% the index falls. Most of that is the index sliding down its own
  skew: the new at-the-money strike was already priced higher. The option he holds keeps its strike, so it gets much less.
- Data: the hub's recorder and options-desk's, 51 days from 9 Oct to 24 Dec 2026. The same put is read on two recorded days next to each
  other. Its change, scaled to 30 days with `model.reach`, is set against the move of its own expiry's forward.

| Puts, days left | Days | SPX | 90% range | RUT | 90% range |
|---|---|---|---|---|---|
| 5 to 75 | 46 | 0.58 | 0.42 to 0.72 | 0.62 | 0.39 to 0.80 |
| falls only | | 0.68 | | 0.60 | |
| without the two largest days | | 0.54 | | 0.62 | |
| 75 to 200 | 24 / 17 | 0.53 | 0.34 to 0.72 | 0.94 | 0.41 to 1.21 |

- The hub uses 0.65 for both, nearer to the falls. It is a rounded choice inside every range above.
- For a past day the VIX is known too: a fixed strike's change = 0.55 × the VIX's change + 0.50 × the index's move in %. This explains 80% of
  the SPX days and 87% of the RUT days. The stress test's past days use it.
- **What it can't say.** The largest recorded fall is 4.4% (SPX) and 4.9% (RUT), on one day. Beyond that the hub draws the same line on and shows
  a crash case beside it, with the whole 1.5 points on every strike. Stocks were not measured: their risk graphs keep volatility still,
  and in the stress test they take the index's points.

## 2. BUG-137, found on the way

An expiry with no call and put at the same strike took the index price as its forward. For options one to two months out that is 0.2 to 0.6%
too low, so its puts read 1 to 2 points too low and its calls too high. On 9 and 23 Dec 2026 it made SPX's put skew look unusually flat when it
wasn't. Such an expiry now takes its neighbours' carry, and the recorded days are worked out again once from their own bids and asks.

## 3. Nine readings on the index trades

Nine readings the hub didn't use, declared before looking: the change in VIX/VIX3M over 5 days, the change in VIX over 10, days since the curve was
last inverted, VIX3M/VIX6M, RVX/VIX, 5 against 21-day realised volatility, VVIX/VIX, VIX less a forecast of volatility, and VIX against its 60-day
high. Each was tried on A14, F49 and the put BWB: the worst third of 2009-17 is skipped and 2018-26 decides.

- **A14: nothing to add.** Several help when A14 is traded without its gates. None helps once VIX/VIX3M and VIX9D/VIX pass.
- **Put BWB, 90 days:** RVX/VIX and VVIX/VIX held once the gates pass, but not at 60 days. Not used.
- **F49: one candidate.** VIX against its highest close of the last 60 sessions held on SPX and RUT and on both volatility models.

| F49, 2018-26, % of the worst case a trade | VIX under 70% of its high | 70% or more |
|---|---|---|
| SPX, desk model | +1.5 | −2.5 |
| RUT, desk model | +1.4 | −1.8 |
| SPX, second model | +1.1 | −3.3 |
| RUT, second model | +0.9 | −2.7 |

Windows of 40 and 90 sessions and cuts of 65% and 75% say the same. In words: after a jump, wait until the scare has mostly gone.

**Why it only warns.** These are model prices, F49 has only 6 real trades (all won, in a calm year), and it is one of nine readings tried: picking the best of nine flatters it.
So it is amber, it never blocks, and it changes neither the score nor the size.
