# Triple oversold bounce research (19 Dec 2026)

Findings: `docs/research/BOUNCE.md`. Research only; the hub's signal code (`trading_hub.stocks.bounce`) is imported, so
the screen and this script use the same rule.

Data: daily OHLC CSVs `Date,Open,High,Low,Close` for SPY, QQQ, IWM, VIX, VXN, RVX in `DATA` (default `/tmp/bdata`).
The 19 Dec run used TradingView daily bars 2000-2026 (`AMEX:SPY`, `NASDAQ:QQQ`, `AMEX:IWM`, `CBOE:VIX`, `CBOE:VXN`,
`CBOEFTSE:RVX`). Not committed (vendor data).

Run from `backend/`: `PYTHONPATH=. python ../research/bounce_bt/bounce_bt.py > ../research/bounce_bt/results.txt`
