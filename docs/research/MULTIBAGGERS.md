# Hunting multi-baggers in stocks (25 Dec 2026)

Bhavik asked for research first, then a comparison with his TradingView template "Multi-Bagger - Investment.SK", then a
mix of both only if it does better. Script and output: `research/leaders_bt/`. The hub page and the script share
`backend/trading_hub/stocks/leaders.py`.

**Verdict: heuristic, a small satellite at most.** Nothing tested finds multi-baggers in advance. The best rule, "Leaders",
made 15.6% a year since 2010 against 14.0% for the S&P 500 fund, with deeper falls (−34% against −24%). The gap is not
proven (t = 0.75; about 2 is the usual bar) and the test flatters it. A fund does the same job: SPMO.

## 1. The rule

| Part | Rule |
|---|---|
| Universe | The 500 US stocks with the most dollars traded, from about 1,000 names |
| Pick | Price above its 10-month average, then the best 20 by 12-month gain (last month left out) divided by monthly swing |
| When | Once a month, at the close of the week that holds the month's last Monday |
| Leave | At a pick, when it falls out of the best 40 or closes under its 10-month average |
| Size | Equal weight |

## 2. Results after 0.2% per side (a year / worst fall, month-end to month-end)

| | 1995-2009 | Since 2010 |
|---|---|---|
| Leaders, 20 stocks | 15.3% / −59% | 15.6% / −34% |
| S&P 500 fund (SPY) | 7.3% / −50% | 14.0% / −24% |
| SK template alone | 8.9% / −49% | 12.7% / −28% |
| Leaders that also pass SK | 7.8% / −59% | 12.9% / −32% |
| The 500 most traded, equal | 12.8% / −52% | 13.2% / −29% |

- **The SK template** (above the 12-month average, stronger than the S&P 500 against a 100-bar average, Chande momentum in
  over +25 and out under −25) is a risk check, not a finder. Stocks with all three green tripled within three years 4.1% of
  the time against 7.5% for any stock, and lost half 4.5% of the time against 10.0%. Mixed with Leaders it lowered the
  result in both halves, so it is shown beside each stock and does not pick.
- **Few winners carry it.** 905 stays since 2010: 51% made money, the middle one +0.4%, the average +7.4% over 4.4 months.
  The best tenth made more than all the profit (TSLA 2020-21 +607%, NVDA 2016-17 +584%).
- **Fallen stocks** (down 50%) tripled 23% of the time but lost half 31% of the time, before counting the ones that died.
- **Exits**: 25% to 50% trailing stops, the SK exit and the 10-month average all ended with about the same money as holding;
  they cut the share of stocks that lost half from 10-13% to under about 3%.
- **Robustness** since 2010: filled a week late 15.4%, 0.5% cost per side 13.7%, 10 stocks 17.4%, 30 stocks 17.7%, universe
  200 / 300 / 1,000 gives 17.0 / 15.7 / 12.1%. Without its 5 best stocks 13.5%: under the index.

## 3. Dead companies

Yahoo has no prices for most delisted stocks: of 4,920 US stocks listed in February 2019 only 2,789 still have any. So every
stock-level number above except SPY's is too good. If 2.4% of holdings a year had lost 80%, Leaders falls to about 13%, below
the index. Two sources that do hold dead companies say the idea is real but weaker lately:

| Ken French library, a year | 1963-1994 | 1995-2009 | 2010-Oct 2026 |
|---|---|---|---|
| All US stocks | 10.4% | 8.2% | 14.0% |
| Strongest tenth by 12-month gain | 19.6% | 11.9% | 16.7% |
| Weakest tenth | −2.2% | −2.9% | 6.7% |
| Small, loss-making, assets growing fast | 1.0% | −3.5% | 7.0% |

The strongest tenth beat the market by 6.6% a year since 1927 (t = 5.3), but by 3.7% since 2010 (t = 1.1).

## 4. What others found

- Yartseva 2025, 464 US ten-baggers of 2009-2024 (https://www.open-access.bcu.ac.uk/16180/): small, cheap on free cash flow,
  profitable, bought near the 12-month low; past earnings growth did not predict them. It starts from the winners, so it does
  not show how many lookalikes failed. My ranking on company accounts (April 2024 to November 2026): best fifth 8.8% a year
  against 11.9% for all and 15.9% for SPY.
- Bessembinder: a small share of stocks makes nearly all the wealth, and the best stocks still had falls over 30%
  (https://wpcarey.asu.edu/department-finance/faculty-research/do-stocks-outperform-treasury-bills).

## 5. Read this with care

- About 45 to 50 versions were tried, plus 11 on company accounts. The rule shown was not the best scoring one, but some luck
  of choice is in it.
- No taxes: a monthly re-pick with a stay of 4.4 months realises gains early.
- The fund: SPMO made 16.6% a year since November 2015 against 13.9% for SPY, worst fall −22% against −24%, real results.
  MTUM was level with SPY; QMOM, AVUV, CALF, COWZ and QUAL did not beat it.
- The page is look-only. "Model a trade" opens the Modeler; nothing is staged.
