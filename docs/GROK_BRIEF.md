# GROK_BRIEF.md: gap check of FEATURES.md

Hi Grok. Claude has inventoried the four apps into `FEATURES.md` (same folder). Your job is the "nothing gets dropped" safety net: find what the inventory **missed or got wrong**. Please don't redo the inventory or rewrite the file. Keep it cheap.

## Where the code is
Project folder copies: `TWS Matcher/`, `pv_scanner_v2/`, `options-desk/`, `spx_fly_app/spx_fly_app/`. Live copies on the laptop: `~/options-desk` (git), `~/Downloads/spx_fly_app/spx_fly_app`, `~/Downloads/pv_scanner_v2/pv_scanner_v2`, TWS Matcher's folder (wherever `launch_dashboard.bat` runs from). If the live copies are newer than the project copies, say so: that matters.

## What to check (in this order, stop when the budget runs out)
1. **UI surfaces vs FEATURES.md.** Every tab, sub-tab, button and page:
   - OD: `web/index.html` (`data-tab`, `data-sub`), `web/market.html`.
   - TM: `dashboard.py` (`nav_html`, `render_*_html`, the `Handler` routes).
   - PV: `app.py` (`VIEWS`, `st.tabs`, sidebar buttons).
   - FLY: `app.py` (sidebar radios/buttons, `st.tabs`).
   Anything visible that has no feature ID = a gap.
2. **API routes and CLI entry points**: OD `app.py` `@app.get/post`, PV `run_scan_cli.py` flags, TM CLI `main()`s. Anything not covered = a gap.
3. **Settings that change behaviour**: PV `settings.yaml`, FLY `settings.yaml`, OD `config.json`, TM `config.json`. Flag any setting that switches a feature on/off which FEATURES.md doesn't mention.
4. **Bugs (section 6)**: spot-check B1, B3, B4, B5 against the code. Agree, disagree (with reason), or add bugs you find with `file:line`.
5. **Overlaps (section 3)**: anything that's really one feature but listed as two, or two different things listed as one.

## Out of scope
Bulk data (`*.db`, `*.parquet`, `site/api/`, `cache/`, `analysis/*.json`), backups (`_backup_*`), tests (except to confirm a feature exists), design ideas for the merged app (those go in `PROPOSALS.md` later, blind).

## How to report
Append a section at the end of `FEATURES.md`:

```
## Grok additions (date)
| ID | Type (missed feature / wrong entry / new bug / disagree) | Where (file:line) | Note |
```
Use new IDs continuing each area (e.g. `A15`, `G13`, `B14`). Then update your row in `HANDOFF.md` to "Done" and tell Bhavik in one line.

Don't change the apps. Don't print or copy secrets (Gmail password, Flex token, snapshot key) into any file.
