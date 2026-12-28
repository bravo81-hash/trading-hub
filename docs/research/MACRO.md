# Macro, commodities and the support pullback (5 Dec 2026)

Asked by Bhavik on 5 Dec 2026, after opening SLV and GLD call spreads on a pullback to long-term weekly support:
(1) is there a method for that kind of trade, (2) extend it to other commodities and macro tickers, (3) test it on
individual stocks and other ETFs too, and (4) is the current book concentrated?

Everything here is advice only. Tags: **tested** = weekly-bar backtest, judged on both halves of the sample;
**judgement** = a reasoned default the data did not test or did not support. Code: `research/macro_bt/`.

## 1. Is the book concentrated? Yes.

Snapshot of the hub's risk book on 4 Dec 2026 (US close), all accounts, options plus shares, in US$:

| Measure | Value |
|---|---|
| Gross delta | $326k = 1.20× NAV ($272k) |
| S&P-equivalent (delta × beta to SPY) | $349k = **1.28× NAV** |
| Share of daily P&L swings the S&P explains (R², last year) | **81%** (correlation 0.90; Nasdaq 0.87) |
| US equity share of delta | 84% |
| Largest three underlyings | 44% (SPX 22%, NVDA 12%, AAPL 10%) |
| Tech + communication names | 45% of delta |
| NVDA alone, beta-weighted | $91k = 26% of the S&P exposure (beta 2.4) |
| Gold + silver | 15% of delta |
| A 10% S&P fall, delta + gamma | about −$45k = −17% of NAV |

By sector: Tech 32%, S&P index 22%, Communication 13%, Gold 10%, Energy 7%, Silver 5%, Health care 5%,
Russell 4%, Consumer 2%, Muni bonds 1%. The SPX structures carry little delta (10 deltas) but almost all the
short gamma (−$20k of delta per 1% move), so they add most of the loss in a fast fall.

Gold and silver do not diversify this book right now: over the last year their daily correlation to the book is
0.61 and 0.64 (to SPY 0.40 and 0.43; over five years of weekly bars only 0.20 and 0.30). They have traded as a
risk asset this year. The genuine diversifiers today are crude and energy (USO −0.29, XLE −0.11), the dollar
(UUP −0.27), Treasuries (TLT/IEF +0.15), agriculture and broad commodities (DBA +0.11, DBC −0.03) and utilities
(XLU +0.08). Copper (0.63), emerging markets (0.79) and the Australian dollar (0.59) move with the book.

One thing in the book's favour: the accounts are in AUD and the Aussie dollar falls with US stocks (correlation
0.56), so a US sell-off is partly cushioned in AUD terms.

## 2. The support pullback has no edge on its own (tested)

The setup as traded: price 15%+ below its 52-week high falls into long-term support (the 200-week average, or a prior
major low 6 months to 3 years back) while the weekly trend is down (below a falling 50-week), and closes the week
strongly (top 40% of the week's range, above the prior close). Entry at the next week's open.

**24 macro ETFs, 2006-2026** (GLD SLV GDX PPLT CPER DBB USO UNG XLE XOP DBA DBC TLT IEF TIP UUP FXE FXY FXA EEM FXI EWZ XLU VNQ):

| Rule (184 trades) | Mean | Median | Win | Worst 5% | 2006-15 | 2016-26 |
|---|---|---|---|---|---|---|
| Hold 26 weeks (edge check) | −0.8% | −4.0% | 27% | −17.8% | −2.8% | +0.6% |
| Full exit at the 50-week, weekly-close stop | −0.8% | −2.9% | 43% | −16.8% | −1.9% | −0.1% |
| Half at the 50-week, trail the 20-week | −0.3% | −2.9% | 38% | −16.8% | −1.1% | +0.2% |
| Same, stop under the signal week's low | −0.2% | −2.6% | 38% | **−13.0%** | −0.2% | −0.1% |
| No target, trail the 20-week | −0.9% | −2.9% | 32% | −15.7% | −2.3% | 0.0% |
| *Buying any week, 26-week hold* | *+2.6%* | *+1.7%* | *57%* | *−21.2%* | *+1.1%* | *+3.6%* |

Variants did not rescue it: 200-week support alone, prior lows alone, no strong-close trigger, waiting for the
20-week reclaim, or support tests inside an uptrend (64 trades, positive in both halves but too few to trust).

**Stocks and sector ETFs (PV's 614 tickers incl. 17 sector/index ETFs, 2017-26):** the same entry on a 40-week or
200-week support also lagged buying any week on a 26-week hold (mean +11.4% vs +14.1%, median −5.8% vs +5.8%).
Managed with the stop and the 50-week half, means look positive (+6-8% a trade) but medians are negative and the
sample is the most flattered by survivor bias of any test so far: stocks that kept falling are not on today's
lists. Sector ETFs alone gave only 24-26 trades. Not adopted for stocks: the WASH setup (EXITS.md) already covers
mean reversion with tested rules.

What the stops did do is cut the tail: the stop under the signal week's low took the worst 5% from about −17% to −13%.
So a support buy is a small, defined-risk bet on a turn, not a setup with an edge.

**28 December 2026: removed from the hub** (Bhavik, card "All five"). Gemini and Muse both said the same: a rule that lost in the test has no
place beside the one that worked. The Macro page now shows the trend rule, "downtrend" and "no setup" only.

## 3. What worked on the same ETFs: the 40-week trend rule (tested)

Buy on a weekly close above a rising 40-week average (about the 200-day), sell on a weekly close below it.
466 trades: **+2.3% a trade** (2006-15 +2.9%, 2016-26 +1.9%), 28% winners, worst 5% **−7.6%**, 13 weeks average.
That is +0.18% a week held against +0.10% for buying any week, with a third of the tail. It is the classic
commodity trend result: many small stops, a few long trends that pay for them. On stocks it made +4.5% a trade
(both halves positive) but is weaker than the PV setups there.

## 4. Macro drivers are context only (tested)

Each group got the standard drivers (judgement mapping): precious metals = dollar, TIPS price (real yields),
gold/silver ratio; industrial metals = dollar, copper/gold, SPY trend; energy and broad = dollar, copper/gold;
Treasuries = 10-year yield, SPY trend; dollar = 10-year yield, SPY trend; currencies = dollar, 10-year;
EM = dollar, copper/gold, SPY trend; utilities/REITs = 10-year, SPY trend. Direction over 13 weeks.

Agreement did not separate good trades from bad in both halves. Trend trades with drivers in favour made +5.3% vs
+1.3% against in 2006-15, but +1.0% vs +1.4% in 2016-26. Support trades did better with the drivers against
(+2.4% vs −1.7%): the best turns come when the news looks worst. Same finding as the stock exits work, so drivers
explain the move and tell you what to watch; they never set size, entries or exits.

## 5. Rules in the hub

| Rule | Tag |
|---|---|
| Macro trend: in on a weekly close above a rising 40-week, out on a weekly close below it, no target. | tested |
| ~~Support pullback: one-third starter.~~ Removed 28 Dec 2026. It was: stop under the signal week's low − ¼ weekly ATR. Half off at the 50-week, trail the rest on a weekly close below the 20-week. Full size only when the trend rule turns on. Never add below the 20-week. | judgement (tested as no edge; the stop is the tested part) |
| Drivers: context only. | tested as no timing value |
| Size: 0.5-1% of the account at the stop on a full position. Correlated names share one budget (gold + silver + miners = one bet). Prefer what the book lacks: correlation to the book under 0.3. | judgement |

Hub: **Stocks → Macro** (24 ETFs, status, weekly chart with 20/40/200-week, plan levels, drivers, correlation to
the book; Refresh data pulls Yahoo history), **Risk → Concentration** (the table in part 1, live), **Desk → Rules →
Macro & commodities**.

## 6. The read on 4 Dec 2026

- **SLV**: at its 200-week (36.25) with a strong weekly close: a support starter. Rule stop 33.36 (signal low − ¼
  ATR, 15% risk: wide, so the position must be small). Half off at the 50-week (~62), full size only on a close above
  the rising 40-week (~59.5, still falling). Gold/silver ratio up 21% in 13 weeks: silver is lagging, a headwind.
- **GLD**: in a downtrend, not at long-term support by the rule (200-week ~281, prior major low lower); the 317 bounce
  is a shorter-term level. The 40-week (~400) is the trend line to watch. Dollar up 5.8% and TIPS down 2.7% over 13
  weeks: both headwinds.
- The two together are one metals bet (15% of the book's delta), and this year they move with the book.
- **Trend on and diversifying** (correlation to the book under 0.3): USO, XLE, UUP; VNQ just turned on.
  Treasuries diversify but are in a downtrend: wait for the 40-week.
- The biggest concentration lever is not adding macro but the equity delta itself: 1.28× NAV S&P-equivalent,
  with NVDA and INTC (beta 2.4 and 3.1) more than a third of it.

Limits: Yahoo adjusted bars; ETF roll costs are in the prices (USO and UNG suffer contango, so their tests include
it); survivor bias in the stock run; correlations are one year of daily returns with today's deltas held fixed.
