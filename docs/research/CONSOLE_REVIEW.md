# Live Market Console review (5 Dec 2026)

App: `C:\Users\bhavi\Downloads\campaign-console-tws\live-market-console` (Desktop shortcut "Live Market Console",
127.0.0.1:8794, TWS client 7200, market data only, last changed 16 Aug 2026). Read-only review; nothing on the PC changed.

## What it does
- Regime per SPX/RUT: EMA8/21/50 + ADX trend, IV percentile vs 1-year VIX/RVX, forward VRP (IV30 − HAR realised vol),
  term verdict (15/30/45 DTE ATM IV), 25Δ risk reversal vs a fixed baseline, "character" (VIX move > 12% = unstable).
- One entry pick from a hand-written matrix: call debit, put credit, bull BWB, bear BWB, put debit, chop fly, TimeEdge or none.
- Position-agnostic adjustment hint: which vertical (debit or credit) to add for +/− delta, and calendar vs diagonal for vega.
- Rules-based card (TimeEdge, TimeZone, No-Touch, A14, HV7, Flyagonal), all marked reference-only/unvalidated.
- Fail-closed: hides strikes outside RTH, on stale or mock data, or inside 36 h of CPI/PPI/NFP/FOMC.
- Journal: 436 snapshots, 16 Aug - 5 Dec; none decision-grade after 9 Oct (it has not been used live since).

## Already in the hub (don't port)
Regime and VIX/VIX3M, VIX9D/VIX gates, event gates, stale-data blocks (Session > Check, Index), TimeEdge back−front
IV ≤ 1 pt and TimeZone gates (`index/calendars.py`), A14, Flyagonal, stress limits, NYSE holidays and early closes.

## Not ported, and why
- **Entry matrix**: no backtest behind it; it would contradict the hub's backtest-based Index pick (e.g. "call debit" when the hub says A14).
- **Adjustment vertical hint**: textbook heuristic; the hub's A14 / exit rules (EXITS.md) already say what to adjust and when.
- **Bull-BWB "extended today" block (> +0.6%)**: the console's own research (CORRECTIONS.md §5) withdrew the extension gate.
- **No-Touch double calendar**: our model can't price calendars reliably yet (INDEX_BACKTESTS.md), so it can't be checked.
- Small bugs seen: with no VIX quote the IV percentile compares an option-slice IV with VIX history; skew baseline is a fixed 6.5/5.5.

## HV7 backtest (`research/index_bt/hv7.py`, model)
Rule: SPX session low ≥ 2% under the prior close and VIX session high ≥ 27; put BWB 50/35/20Δ on the first Friday ≥ 7 DTE,
entered at the close; target 5% of max loss; exit above the upper long at +3% or negative theta; no stop. Claimed 2012-22:
91 trades, 93% win, profit factor 14.17.

| Run | n | avg % of risk | win | PF | worst |
|---|---:|---:|---:|---:|---:|
| As published, one at a time, 2011-26 | 95 | −0.4 (CI −5.2..+3.9) | 65% | 0.93 | −101% (Jun 2022) |
| Every signal day | 145 | −1.9 | 61% | 0.72 | −101% |
| Claimed window Apr 2012 - May 2022 | 81 | −2.3 | 58% | 0.70 | −60% |
| Target or expiry only | 79 | −0.2 | 65% | 0.97 | −101% |
| Control: same BWB every Friday, no signal | 816 | +0.4 | 72% | 1.04 | −105% |

The model does not reproduce the claim: about break-even after costs, and the signal adds nothing over the same BWB on
any Friday. Caveat: at 7-13 DTE in stress the model's skew is extrapolated, and rich short-dated skew is exactly what
HV7 sells, so the model may undercount its credit. Verdict: not shown to have an edge; don't add an HV7 entry alert on
this evidence. Re-test when the surface recorder has stressed 7-14 DTE quotes. The hub keeps HV7's exit card (positions.py).
