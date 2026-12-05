# Exit-rule research (4 Dec 2026)

Findings: `docs/research/EXITS.md`. Research only: nothing here is imported by the hub. Uses `research/index_bt/`
(from the Index research, PR #44) for the SPX/RUT pricing model.

Run from `backend/` with `PYTHONPATH=.`, with a copy of options-desk's `data/desk.db` at `/tmp/bt/desk_pc.db` (or `DESK_DB`)
and PV's Yahoo cache at `PV_CACHE` (default: the project copy of `pv_scanner_v2/cache/yfinance`).

| Script | What | Output |
|---|---|---|
| `index_paths.py` | Daily P&L paths for A14, F49, put BWB (Friday entries since 2009) | `/tmp/bt/exit_paths.pkl` |
| `index_exits.py` | Exit-rule grid per structure, gated and ungated | `results_index_exits.txt` |
| `a14_stop.py` | A14 stop variants: tail and ladder drawdown | `results_a14_stop.txt` |
| `a14_condstop.py` | A14 stop that fires only in a stressed term structure | `results_a14_condstop.txt` |
| `a14_adjust.py` | A14 re-centring adjustments vs none | `results_a14_adjust.txt` |
| `stock_exits.py` (`OVERLAYS=1` for the second table) | Stop/target/trail rules on 16,788 scanner passes | `results_stock_exits.txt`, `results_stock_overlays.txt` |
| `drivers.py` | Correlation/beta of held tickers to sector, peers, macro | printed |
