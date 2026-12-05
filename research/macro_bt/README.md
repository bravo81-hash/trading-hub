# Macro / commodity and support-pullback research (5 Dec 2026)

Findings: `docs/research/MACRO.md`. Research only: the hub's `stocks/macro.py` carries the rules that came out of it.

Data: Yahoo daily bars (auto-adjusted) pulled once on the home PC into CSVs, one per ticker, at `MACRO_DIR`
(default `/tmp/bt/mz/macro/`); PV's Yahoo parquet cache at `PV_CACHE` for the stock run. Weekly bars are Friday weeks
built from the daily bars. 0.10% round-trip cost. Run from this folder.

| Script | What | Output |
|---|---|---|
| `ltsp.py` | Support pullback on 24 macro ETFs: support type x trend filter x trigger, five exit rules, vs buying any week | `results_ltsp.txt` |
| `ltsp2.py` | Entry on the 20-week reclaim after a support touch; uptrend pullbacks | `results_ltsp2.txt` |
| `trend.py` | Control: weekly close above a rising 40-week, out on a close below it | `results_trend.txt` |
| `drivers_test.py` | Do macro drivers (dollar, TIPS, 10-year, copper/gold, gold/silver, SPY trend) separate good trades from bad? | `results_drivers_test.txt` |
| `stocks.py` | The same support rules on PV's 614 stocks and sector ETFs (survivor-biased), plus the 40-week trend rule | `results_stocks.txt` |
