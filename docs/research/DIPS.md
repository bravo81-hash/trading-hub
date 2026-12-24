# Index dips in shares (G30, 25 Dec 2026)

Bhavik asked for a swing strategy that needs 10 to 15 minutes a day outside US hours. About 35 versions of nine ideas were
tested on daily bars; this one was picked. Code: `backend/trading_hub/stocks/dips.py`, replayed by `research/dip_bt`.

## The rule

SPY, QQQ and IWM, one trade per ETF, decided on the last finished US day.

- **Buy** shares at the next US open when the close is above the 200-day average, the 50-day average is higher than 10
  sessions ago, and RSI(2) closed under 10.
- **Second half**: when the strict bounce (BOUNCE.md) fires too, buy the same again. The ten days start again.
- **Sell** all of it at the open after RSI(2) closes above 70, or after 10 trading days. No stop.
- **Size**: 20% of the account per ETF, 40% with the second half. Half of both for the first 20 trades.

## What the test says

Dividend-adjusted Yahoo daily bars to 3 Dec 2026, filled at the next open, 0.05% off each way (`research/dip_bt/results.txt`).

| First buy only | Trades | Won | Average | Profit factor |
|---|---|---|---|---|
| All, from 1993 | 585 | 75% | +0.69% | 2.52 |
| To 2008 | 192 | 78% | +0.88% | 3.33 |
| 2009-2017 | 205 | 75% | +0.73% | 3.11 |
| Since 2018 | 188 | 73% | +0.45% | 1.69 |

- The second half: 56 buys since 2018, +1.12% on average, profit factor 3.15.
- The account at 20% / 40%, added on top of cash: +3.3% a year since 2018, worst fall 7.3%, worst year −3.0% (2018). At half
  size: +1.7% a year, worst fall 3.7%.
- About 21 trades a year. The longest wait between two buys was 399 days.
- Worst trade: IWM in February 2020, −17%.

## What to be careful about

- The edge is shrinking: the average since 2018 is half of what it was before 2009. After 2015 the return beyond what plain
  market exposure explains is no longer statistically clear.
- Losses are larger than wins (since 2018 +1.5% against −2.4%). Tight stops (1.5 to 2 average daily ranges) cut the average
  by a quarter to a half, so the size is the protection.
- All three ETFs often fire together. At full size that is 60% to 120% of the account, so SMSF is held to its free cash.
- As a 30-day call spread the plain dip lost its edge after 2018. Only the strict signal is worth a spread, and that spread
  and the second half in shares are two bets on one signal: take one.
- About 35 rules were tried and this one was picked, so the hub tags it "heuristic".
- The three ETFs and the thresholds were known before the test, so part of the result is hindsight. Neighbouring thresholds
  and averages gave similar results.

## In the hub

- Ideas → Stocks → **Bounce → Every dip**: one card per ETF with the order, the chart and the shares per account.
- Today lists an order until the open it is for. The phone alert goes out once after the US close.
- Phone: Ideas → **Dips** and the To do list, view only. An order leaves the list when its open has passed, however old the
  copy is, and a copy older than that day says so.
- Old bars, a missing day in the 210 sessions the averages need, or a bar read less than 15 minutes after its close give no
  answer. Bars from TWS are taken with dividends out, as in the test.
- All dips together are shown as a share of the account, amber over 100%. The forming day is shown as a hint only.
- "Won" and "average" on the cards count all the money in a trade, on the bars the hub holds, so they differ from the table.
- TradingView: `docs/tradingview/index-dip-buy.pine`.
