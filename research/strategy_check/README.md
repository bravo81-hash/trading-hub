# Strategy check (2 Jan 2027)
What came out: `docs/research/STRATEGY_CHECK.md`. The code is scratch quality, kept so a number can be traced.

Run from this folder with `BARS` set to a folder of daily bars (one parquet a ticker) and `HUB_DB` set to a COPY of the hub's database (daily index closes, and for `t5` the recorded option quotes). Never point it at the live file.
- `t1.py`, `ladder.py`: index option trades 2009 to 2026 with each exit and entry rule (on top of `research/index_bt` and `research/exits_bt`). Output `t1.txt`.
- `t2.py`, `r2.py`: stock option trades on 78 liquid names, 2019 to 2026, at three price levels (on top of `research/structures_bt`). Output `r2.txt`.
- `t3.py`: bearish option trades while the 200-day light is on, 1990 to 2026. Output `t3.txt`.
- `t5.py`, `t5b.py`: the same structures on the quotes the hub recorded from TWS, 9 Oct to 31 Dec 2026. Output `t5.txt`.
- `t6.py`: which switch for the whole book. Output `t6.txt`.
- `t7.py`: the share setups by market state at entry. Needs `L.pkl` (which names were liquid when) and `stk/*.parquet` (daily bars), both made by `research/structures_bt`.

His own trades were looked at too. That script and its results are not here: they hold his fills.
