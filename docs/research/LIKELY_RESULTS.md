# How fair is the spread of likely results? (27 Dec 2026)

Source: the Likely results page (C22) and the Hedge finder (C23), ideas from Optiverse. Both run the book through every past day, week
or month since 1990, each move sized by today's VIX over the VIX of that day. This page is the test of that sizing.
Script and output: `research/outcomes_bt/` (`coverage.py`, `results.txt`).

**Verdict: size the moves.** Past moves as they were make a calm market look too dangerous and a wild one far too safe. Sized, the line is
close to fair in both.

## The test

S&P 500 closes, 2 Jan 1990 to 22 Dec 2026. From December 1995 on, the "1 in 20" line is drawn at each day from the days before it only, and
the real move is held against it. A fair line is passed on 5% of them. Calm, middle and wild are thirds by the VIX of the day.

| | All | Calm | Middle | Wild | Real loss past the line, against the predicted one |
|---|---|---|---|---|---|
| Day, as it was | 6.5% | 1.2% | 5.0% | 13.3% | 1.08 |
| **Day, sized** | 6.4% | 4.7% | 6.7% | 7.8% | 1.01 |
| Week, as it was | 6.5% | 2.4% | 4.9% | 12.1% | 1.11 |
| **Week, sized** | 6.0% | 6.0% | 5.6% | 6.2% | 1.09 |
| Month, as it was | 7.2% | 1.4% | 9.1% | 11.3% | 1.08 |
| **Month, sized** | 7.1% | 5.5% | 9.2% | 6.6% | 1.08 |

## What it does not show

- It is a little too kind: "1 in 20" came nearer 1 in 16 over days and weeks and 1 in 14 over months, and losses past the line were up to
  9% bigger. Read the figures as "about".
- Weeks and months overlap, so the months rest on about 370 separate ones, not thousands.
- Only the S&P is tested. What an option book does in each case is a model (`risk/stress.py`, `risk/volmove.py`), with trades left as they
  are until the end: no adjusting, no stops.
- RUT uses its own past moves; other stocks follow the S&P by their beta, so a single stock's own bad news is not in the spread.
