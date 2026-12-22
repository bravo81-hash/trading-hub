# Which stock option structures make money? (22 Dec 2026)

Findings: `docs/research/STOCK_STRUCTURES.md`. Research only: nothing in the hub imports this script. It uses the hub's
own chart classifier (`trading_hub.stocks.options_screen.classify`), so states and support lines match the Stocks tab.

Data: one parquet of split- and dividend-adjusted daily bars per ticker (Open, High, Low, Close, Volume) in `DATA_DIR`.
The 22 Dec run used the hub's saved Yahoo daily bars, about ten years each. Not committed (vendor data). The script keeps
the 78 most traded names itself.

`card_exact.py` (23 Dec 2026) replays the stock cards exactly as the hub offers them: the hub's own `propose` picks the
trade from a modelled chain, with its chart, IV, expiry, delta, credit and bid-ask rules, and each trade closes by its own
card. Output: `card_exact.txt`. The lines on the cards (`options_structures.TESTED`) come from its "headline" table.
`PYTHONPATH=../../backend python card_exact.py DATA_DIR 3 > card_exact.txt` (about 4 minutes)

`structures_bt.py`, run from this folder (about 4 minutes on 4 cores, needs pyarrow):
`PYTHONPATH=../../backend python structures_bt.py DATA_DIR 4 > results.txt`
