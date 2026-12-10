# Index structure research backtests (4 Dec 2026)

Findings: `docs/research/INDEX_BACKTESTS.md`. Research only: nothing here is imported by the hub.

Run from `backend/` (so `trading_hub` imports), with a copy of options-desk's `data/desk.db` at `/tmp/bt/desk_pc.db`
or `DESK_DB=<path>`:

| Script | What |
|---|---|
| `audit_a14.py` | Reproduces `review/backtest.py` and stresses it (fill lag, costs, vol level, skew, out-of-sample gate) |
| `check_engine.py` | The generic engine reproduces the A14 backtest exactly |
| `validate_quotes.py [--fix]` | Model vs recorded TWS quotes: leg IVs, entry prices, P&L paths |
| `run_structures.py [--fix]` | Every Index structure, Friday entries since 2009, pre-declared exits (writes /tmp/bt/results*.pkl) |
| `filters.py [--fix]`, `incremental.py [--fix]` | Filter tests, chosen on 2009-17, scored on 2018-26 |
| `score_weights.py [--fix]`, `score_check.py [--fix]` | Board score parts vs realised returns; weight proposal check |
| `short_jade.py` | Short-dated SPX jade lizard (tastylive segment): 4/7/10 days, 25/50% targets, put-side-only and VIX/VIX3M gate comparisons |
| `band_check.py` | Guardrails by family (10 Dec): results by VIX/VIX3M band and SPX vs 200-day, both models (needs results*.pkl from `run_structures.py` with and without `--fix`) |

`--fix` = with the tenor correction fitted on the recorded quotes (`engine.term_fix`). `data/*.json`: MOVE, IEF, HYG daily closes
from TradingView (split-adjusted). `results/`: the output these scripts printed for the write-up.
