# HANDOFF.md: who owns what right now

Read this first, every session. Keep it short: update your own rows, don't rewrite others'.
Builders: **Claude** (builds), **Grok** (reviews), **Bhavik** (decides). Feature IDs refer to `FEATURES.md`; bugs are `BUG-n`.

## Where the shared files live (one copy only)
Canonical: the project folder `merge-docs/` (`/mnt/project-files/merge-docs/`): `FEATURES.md`, `HANDOFF.md`, `GROK_BRIEF.md`, later `PROPOSALS.md`.
Grok works on the laptop and can't see that folder, so until the private merged-app repo exists Bhavik passes the latest file across. Any edit made to a laptop copy must come back to the project folder before anyone builds on it. Once the repo exists, `docs/` in the repo becomes the single copy for both bots.
Older versions: `merge-docs/archive/` (reference only, don't edit).

## Current phase
Phase 1 (inventory) **done** 2 Dec. Phase 2 structure and navigation **approved** 2 Dec (`PROPOSALS.md`). Desk design reference chosen (`mocks/MOCK_DESK_FINAL.html`). Repo `trading-hub` set up (PR #1). Next: Phase 3.

## Now

| Item | Owner | Status | Next step |
|---|---|---|---|
| FEATURES.md v2 (merged) | Claude | Done 2 Dec | Bhavik skim; Phase 2 uses it |
| Merged-app GitHub repo (private) | Claude | Created 2 Dec: `bravo81-hash/trading-hub`; setup PR open (docs, .gitignore, skeleton, safety test, CI) | Grok reviews the setup PR; after merge `docs/` is the single copy |
| Phase 2 structure + navigation | Claude, Grok | **Approved 2 Dec** (`PROPOSALS.md`) | Done |
| Phase 2 UI mock: Desk screen (blind, both) | Claude, Grok | **Decided 2 Dec**: Claude's layout + Grok's detail → `mocks/MOCK_DESK_FINAL.html` | Design reference for every screen |

## Needs review

| Change | Author | Reviewer | Where | Result |
|---|---|---|---|---|
| FEATURES.md v1 | Claude | Grok | `merge-docs/FEATURES.md` | Done: 26 additions |
| Grok additions | Grok | Claude | FEATURES.md section 8 | Done: 26 accepted (1 corrected), 0 rejected |

## Decisions log (Bhavik's choices)

| Date | Decision |
|---|---|
| 2 Dec 2026 | 4-phase plan agreed (inventory, design, build in chunks, ongoing). One builds, the other reviews. |
| 2 Dec 2026 | Blind proposals in `PROPOSALS.md` for major decisions; merge pass lists A vs B; Bhavik picks conflicts. |
| 2 Dec 2026 | No merged-app repo exists yet; one will be created. |
| 2 Dec 2026 | `~/trading-desk` stays out of scope for now. |
| 2 Dec 2026 | Phase 2 structure approved (`PROPOSALS.md`): FastAPI + React/TS + ECharts; tabs Desk · Positions · Risk & P&L · Market · Index · Stocks · Review, Stage as separate-process tab; one read TWS client ID + 77 staging; L2+L4 merged into one encrypted offline file. |
| 2 Dec 2026 | Desk design: Claude's layout plus Grok's leg deltas, rule IDs, pick metrics (strikes/credit/max risk/POP), ET+Melbourne event times, read-only suggested TWS order/alert text. `MOCK_DESK_FINAL.html` is the style reference. |
| 2 Dec 2026 | Last hour (14:30–16:00 ET) opens on Index; default account MGN; today's P&L headline = OD method, IBKR figure as check; Stocks stays top-level; old apps run in parallel until Positions and Risk match for a full week. |

## Done

| Date | What | By |
|---|---|---|
| 2 Dec 2026 | Phase 1 inventory draft: FEATURES.md, HANDOFF.md, GROK_BRIEF.md | Claude |
| 2 Dec 2026 | Gap check: 11 missed features, 6 wrong entries, 4 bug checks, 3 new bugs, 2 notes | Grok |
| 2 Dec 2026 | Verified Grok's additions, fixed bug-ID clash (BUG-n), merged to FEATURES.md v2 | Claude |

## Rules of the road
- Don't modify the four original apps until the merged app replaces them. Build in the new repo.
- Each Phase 3 chunk = one branch + one pull request. The reviewer reviews the diff and the FEATURES.md IDs it ticks, not the whole app.
- Bugs in FEATURES.md section 6 are fixed inside the chunk that ports that code, and ticked there.
- Never commit secrets (Gmail password, Flex token, snapshot key, account IDs).
