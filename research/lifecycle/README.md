# Trade lifecycle review (5 Dec 2026)

Backs `docs/research/LIFECYCLE.md`. Run from a folder holding the inputs (not committed: they carry your fills):

- `journal.json`: `POST /api/review/journal` from the hub (148 closed trades)
- `one.csv`: ONE Detail Report (every fill, `account#TradeId`)
- `desk.db`: options-desk database (index closes, quote snapshots, `trade_pnl` real ONE marks from 21 Oct 2026)
- `stock_bars.json`: daily closes for the single-name tickers

Steps: `python build4.py` (daily paths -> paths.json), `python validate.py` and `python validate_open.py` (model vs
real ONE marks; median error 1.4% of margin, p90 4.3%), `python analyse.py > results.txt` (lifecycle stats, rule replay
on both halves of the sample).
