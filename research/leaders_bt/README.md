# Leaders research (25 Dec 2026)

Findings: `docs/research/MULTIBAGGERS.md`. Research only; the rule itself is imported from `trading_hub.stocks.leaders`, so the
page and the test can't drift apart.

Data: Yahoo weekly bars for about 4,200 US stocks that still trade, plus SPY and ^GSPC, as a pickle named by `LEADERS_PKL`.
Not committed (vendor data). Stocks that were delisted are missing, which flatters the result.

Run from the repo root with the backend installed: `LEADERS_PKL=weekly.pkl python research/leaders_bt/leaders_bt.py`.
It prints `results.txt` and rewrites `backend/trading_hub/stocks/lists/leaders_evidence.json`, which the page draws.
