# Falling-market tests (25 Dec 2026)
Run `get.py` first (Yahoo and Ken French daily data into `d/`), then any of the others from this folder.
- `idx.py`: index shorts. `oth.py`: loser stocks, managed futures funds, rotation. `rob.py`: 120 settings of the best short rule.
- `opt.py`: S&P option structures at modelled prices (the bear put spread). `book.py`, `last.py`, `fin.py`: the stand-in book with each hedge.

What came out: `docs/research/FALLING.md`.
