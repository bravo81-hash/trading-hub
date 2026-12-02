# PHASE2_BRIEF.md: blind proposal for the merged app's structure and navigation

Same brief for Claude and Grok. Written 2 Dec 2026.

## The rule: blind
Write your proposal **on your own**. Don't read the other bot's proposal, `PROPOSALS.md`, or ask Bhavik what the other one said, until yours is saved. Base it on `FEATURES.md` v2 and the code, not on anything the other bot wrote after Phase 1.

## Goal
Turn TM (TWS Matcher), PV (pv_scanner_v2), OD (options-desk) and FLY (spx_fly_app) into **one app** that is:
- **Highly visual**: charts and tables first, text second.
- **Easy and fast to navigate**: Bhavik should reach what he needs during the trading day in one or two clicks.
- **Complete**: no feature ID in `FEATURES.md` dropped. If you think something should go, list it under "Proposed drops" with the reason; Bhavik decides.

## Input
`FEATURES.md` v2 (feature IDs A1..N8, overlaps in section 3, stale items in section 4, bugs BUG-n in section 6, non-negotiables in section 7). You may read the app code to check anything.

## What to write (max about one page, plus an optional nav sketch)
Use these headings, in this order, so the two proposals line up side by side:

1. **Top-level sections.** The main tabs or pages (aim for 5 to 8), one line each on its job. Say what the landing page is and what's on it.
2. **Where each feature goes.** A compact table: section → feature IDs. Every ID from `FEATURES.md` section 2 should appear once. Use ranges (e.g. `C1–C9`) to keep it short.
3. **How overlaps are resolved.** For each overlap in `FEATURES.md` section 3: which app's version wins, or how they're combined, in one line each.
4. **Order staging kept separate.** How the one place that can stage orders (FLY, `transmit=False`) is kept apart from the read-only views, visually and in code (e.g. separate section, separate TWS client ID, confirm step, paper/live indicator).
5. **Tech stack.** Backend, frontend, charting, storage, TWS library, and why. One short paragraph. Say what happens to Streamlit, the stdlib server and the Flask + JS SPA.
6. **Navigation details.** Global elements (status bar, account picker, data-freshness indicator, search, keyboard shortcuts) and how sub-pages work.
7. **Proposed drops** (optional), with reasons.
8. **Open questions for Bhavik.** At most 5.

Optional: a nav sketch (ASCII or a tiny static HTML page) showing the top-level layout and the landing page.

## Keep it cheap
Don't redo the inventory. Don't write code. Don't mock every screen (UI mock rounds come later, one screen at a time).

## Where to save
- Grok: `PROPOSAL_GROK.md` (give it to Bhavik to put in `merge-docs/`).
- Claude: `PROPOSAL_CLAUDE.md` in `merge-docs/`.

When both are in, Claude writes `PROPOSALS.md`: both side by side per heading, combined where they agree, and a short A/B list with a recommendation where they conflict. Bhavik picks.
