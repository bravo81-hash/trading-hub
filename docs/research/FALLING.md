# Making money when the market falls (25 Dec 2026)

Bhavik asked for short strategies, "so that I have potential to make money in any market conditions". About 100 versions were tested on daily
data, after costs, with 2013 as the split between the first and second half. **No short rule earned money by itself.** Three things made a
long book fall less or paid in long falls. Code: `research/falling_bt`. In the hub: Ideas → Stocks → Falling market (G32).

## What did not work
Shorting the index below its average, breakdowns, failed rallies, a VIX fund, the weakest stocks (dead companies included), puts and call spreads
by themselves, and moving into defensive sectors. The best rule (short SPY when VIX is over VIX3M, under the 200-day, RSI(2) over 25) shows +3.2% a
year since 2006, all of it from 2008 and 2020. A VIX stand-in for 1990 to 2006 lost 1% a year, and entering a day late loses. Don't build it.

## What did
| Tool | Result | How sure |
|---|---|---|
| Short MES for half the book while the S&P is under its 200-day | On a stand-in book (half SPY, half the PUT index, from 2007) the worst fall went from −47% to −27%, for about 0.9% a year. Helped in every big fall since 1973. The short alone loses 3.7% a year | Tested. It is the Exposure & hedge page (C19), with its own test in `HEDGE_TRIGGERS.md` |
| 10 to 20% in managed futures funds, always | Average of six funds since 2007: +1.5% a year over cash, worst fall −24%. 2008 +7% (S&P −38%), 2018 −7% (−6%), 2022 +20% (−20%). Nothing in the fast falls of 2020 and 2025. 20% on top cut the 2022 loss from 20% to 15% | Heuristic. Real fund returns, but an average of RYMFX, AQMIX, PQTIX, DBMF, KMLM and CTA: the three the hub buys started in 2019, 2020 and 2022. Closed funds are missing, which flatters it. 10% paid from the account, as the hub plans it, was not tested |
| Bear put spread: 50/25 delta, 45 days, out after ten trading days, or in profit with RSI(2) under 10 | 246 trades since 1991 while under the 200-day: 57% won, +0.5% of the money at risk each, −2.8% at double costs. +88% when the S&P fell over 3%, +11% flat, −79% when it rose over 2% | Modelled prices (VIX and the skew from his ONE fills). Break-even: for a bearish view only |

## How the hub uses it
- **The trend** is `risk/exposure.lights`, so both pages always agree. 
- **The slice**: `stocks.falling.fund_pct` (10%) of each account, a third each in DBMF, KMLM and CTA. Topped up or trimmed when over 25% off target
  (judgement). One direction at a time: no fund is sold to buy another. In the SMSF free cash is the limit.
- **The put spread** is quoted on XSP, a tenth of the S&P and European style: IBKR allows cash accounts spreads on European-style options only.
  It is never shown green, and while the S&P is over its average it is an example with no size and no order text. Size 1% of the account at
  most (judgement), costs in and out included.
- **Where the live rule differs from the test**: the test looked on Wednesdays only, held one trade at a time, bought at the close, used any
  strike and had no 1% band around the average. The hub shows whole XSP strikes any day, and can't see whether XSP lists the date: check in TWS.
- **No counts on old data**: an account or position reading that is old or has no time, a fund close more than a session old, or unknown free
  cash in the SMSF gives a reason instead of a number. The phone checks the age again when it is opened.
- The slice, the spread, a MES short and the dips are added up as one risk on Book → Limits → Risk budget (C24, 28 Dec 2026).
- Nothing here places or stages an order.
