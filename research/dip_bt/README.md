# Index dips research (25 Dec 2026)

Findings: `docs/research/DIPS.md`. The hub's own code (`trading_hub.stocks.dips`) is imported, so the page and this script use
the same rule. Data: daily OHLC CSVs `Date,Open,High,Low,Close`, adjusted for dividends and splits, for SPY, QQQ and IWM in
`DATA` (default `/tmp/bdata`). Not committed (vendor data).

Run from `backend/`: `PYTHONPATH=. python ../research/dip_bt/dip_bt.py > ../research/dip_bt/results.txt`
