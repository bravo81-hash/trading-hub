# Video review: ZEBRA, jade lizard, short-dated SPX jade, PMCC (5 Dec 2026)

Five tastylive videos Bhavik sent, checked against the hub's builders (`stocks/options_structures.py`), exit rules
(`docs/research/EXITS.md`) and the Index model backtest (`research/index_bt/`). Validated vs heuristic is labelled.

| Video | Claim | Hub today | Verdict |
|---|---|---|---|
| ZEBRA Options Strategy | Buy 2 × 70Δ, sell 1 × 50Δ (same expiry, 25-60 DTE) so extrinsic washes out; acts like 100 shares with the debit as max loss. If the stock falls to the long strike with > 21 DTE, close and re-open at 70/50; under 21 DTE roll to the next cycle. Bearish put version as a hedge in a cash account. | Same 70/50 2:1 shape, 55-95 DTE, net-extrinsic note; exit/roll on a support break or ~21 DTE. | **Matches.** Built (PR #56): their "reset at the long strike" line is now in the ZEBRA card rules and exit text (judgement). Put-ZEBRA as an SMSF hedge: not recommended. It is ~90 short deltas, so it loses dollar for dollar in a rally up to the debit. That is short stock, not insurance; the hub's bear iron reversal is the cheaper hedge. |
| Jade Lizard Explained / 70-30 Rule | Naked put + call spread, credit > call width (no upside risk). Put ≈ 70% of the credit, call spread ≈ 30% of the credit ≈ ⅓ of its width. 45 DTE, take 50%, close before the call spread is breached. Best after a pullback, not at the top of the range. In a cash account buy a put wing and move the short put up. | Defined-risk version (put wing ~3% of spot), short put at support (≤ 35Δ), short call ~22Δ, then the **widest** call wing the credit still covers. | **Built (PR #56; heuristic, no option history to test it).** "Widest wing covered" leaves almost no upside cushion (credit ≈ width) and lets the call side be cheap relative to its width. Pick the call wing so the call spread pays about ⅓ of its width and the total credit beats the width with room to spare; add a "not at the top of its range / prefer after a pullback" note. |
| 3 Years of SPX Jade Lizard Data (5-7 days) | Short strikes at the expected move, put wing 20-30, call wing 5-10, 5-10 days; 5-7 days best; take 25% not 50%; mid fills, 3 years of data. | Not in the hub. | **Do not add.** Model replay 2009-2026 (below): the direction of their findings holds (7 days > 10 > 4; 25% target > 50%), but after costs it is break-even and every variant has full losses in its worst 5%. |
| Poor Man's Covered Call study | SPY, short 30Δ 45 DTE, long 60-90Δ at 45 / 60 / 180 / 365 DTE: same win rate and P&L, only capital changes; 70Δ / 60 DTE "best balance". | Call diagonal: long ~70Δ 110-150 DTE, short ~30Δ 24-45 DTE; ITM diagonal (LEAPS) tested 2022-25 in PV. | **No change.** Their test closes everything at the first short expiry: one cycle only, so a long-dated long never gets the extra short cycles it is bought for. It cannot answer "60 DTE vs LEAPS" for a rolled PMCC. Our model can't either: two-expiry structures are not reliable in it (INDEX_BACKTESTS.md §2). The 70Δ / 30Δ choice already matches the hub. |

## Short-dated SPX jade lizard: model replay

`research/index_bt/short_jade.py`, output in `research/index_bt/results/short_jade*.txt`. Entries Mon (4 days), Fri (7), Tue (10)
to a Friday expiry, Oct 2009 to Oct 2026, ~800-870 trades each. Short put and call at ±1 expected move, wings in SPX points at
today's level (same % of spot back then). Exit at the first daily close at the target, else held to expiry. No stop.
Returns are % of max loss, after the same costs as the A14 backtest. **Model, not validated:** at 4-10 days the ATM vol is VIX9D
and the skew is extrapolated from the 45-day fit; the recorded-quote check (§2 of INDEX_BACKTESTS.md) starts at ~11 days.

| Variant (put 30 / call 10 wide, target 25%) | Avg a trade | 95% range | Win | Worst 5% |
|---|---|---|---|---|
| 4 days | −7.3% | −10.3 to −4.5 | 67% | −103% |
| 7 days | −0.3% | −2.9 to +2.0 | 82% | −103% |
| 10 days | −1.4% | −3.6 to +0.9 | 80% | −103% |
| 7 days, VIX/VIX3M < 0.90 (A14 gate) | +1.0% | −2.2 to +3.7 | 84% | −103% |
| 7 days, mid fills (no costs, as in the video) | +2.8% | +0.8 to +4.7 | 88% | −100% |
| 7 days, put spread only (no call side) | −0.5% | −3.0 to +1.9 | 90% | −102% |

- 50% targets are worse than 25% in every cell (e.g. 7 days −2.8%), and 20/5 wings are worse than 30/10. Agrees with the video.
- The credit never covered the 10-wide call wing at ±1 expected move, so the SPX version is not a "no upside risk" jade.
- The edge is the size of the costs, the same finding as ungated A14. It would need real fills near mid to be worth trading,
  and it adds another short-put-at-1-EM position to a book that is already short downside.

## Gemini strategy notes (6 Dec 2026)

Bhavik's Gemini "Live Options Playbook" (ZEBRA, jade lizard, IRA jade, Big Lizard, Tom King Dynamic and ITM Lazy PMCC, an
IV x trend router). Everything was already in the hub except:

- **Big Lizard** (Ross Young): short ATM straddle + long OTM call, credit > call wing. Added as `big_lizard`, an extra card in
  Rich IV on Pullback to Support and Range / Chop, never the suggested trade, with a "not recommended" verdict in its tooltip.
  The hub version adds a put wing about one expected move below (defined risk, SMSF-friendly); the video's is a naked put.
  Heuristic, untested: no stock option history.
- **Jade 3x credit stop** and the **45-60 DTE** note: added as rule lines on the jade card (judgement, untested). With the
  hub's put wing the loss is usually capped below 3x the credit, and the card says so.
- Not taken: the notes' "GTC buy-to-close at $0.20-0.35" on an ITM short call (it fills only after a drop; the hub's
  no-resting-order rule stands), the OTM 20-30 delta short in an uptrend (tested 2022-25 and dropped).
