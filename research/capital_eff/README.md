# Capital efficiency research (5 Dec 2026)

Findings: `docs/research/CAPITAL_EFFICIENCY.md`. Research only: nothing here is imported by the hub.

`journal_stats.py <journal.json>`: return on capital by strategy from the hub's `/api/review/journal` saved to a file
(on the PC: `Invoke-WebRequest http://127.0.0.1:8800/api/review/journal -OutFile journal.json`). `results_journal.txt`
is the 5 Dec run. The file holds account data, so it is not committed.
