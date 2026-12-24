# trading-hub: rules for AI builders (Claude and Grok)

Read `docs/HANDOFF.md` first, every session. The agreed design is `docs/PROPOSALS.md` ("Approved" section and part 2). Every feature has an ID in `docs/FEATURES.md`; bugs are `BUG-n`.

## Process
- Claude and Grok each build their own chunks (owners in `docs/HANDOFF.md`, "Phase 3 build plan") and review each other's PRs, including the style checklist there. Bhavik decides. One chunk = one branch + one pull request. The PR lists the feature IDs and BUG-n it ticks.
- Don't change the four original apps. They keep running until Positions and Risk match for a full week.
- Anything built into the hub goes on the phone companion (`backend/trading_hub/phone/`, `frontend/src/phone/`) in the same PR where it makes sense there. The phone stays view only.
- Bugs from `docs/FEATURES.md` section 6 are fixed in the chunk that ports that code.

## Non-negotiables
- IBKR is the source of truth; ONE is checked against it. (OptionStrat is no longer used: don't port A7, A8.)
- Read-only by default. Only `backend/trading_hub/staging/` may build or place orders, always `transmit=False`. `tests/test_no_order_code.py` enforces this.
- All decision dates and times in US Eastern (`trading_hub.core.clock`). Never `date.today()` or naive `datetime.now()` for trading dates.
- Missing data is shown as missing, never as zero or PASS.
- No secrets or account IDs in the repo. Real values go in `settings.local.yaml` (git-ignored) or the OS keyring.
- Label what is validated vs heuristic.

## Stack
FastAPI + `ib_async` (backend, Python 3.12+), React + TypeScript + Vite + ECharts (frontend), one SQLite file (WAL). State-changing routes are POST with a token.
