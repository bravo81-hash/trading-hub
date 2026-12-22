# trading-hub

One app that replaces four: TWS Matcher, pv_scanner_v2, options-desk and spx_fly_app. Private.

- Design and inventory: `docs/` (start with `docs/HANDOFF.md`, then `docs/PROPOSALS.md`).
- Rules for AI builders: `CLAUDE.md` (same as `AGENTS.md`).

## Layout
```
backend/trading_hub/   FastAPI app
  core/                shared helpers (ET clock, later: calendar, pricing, TWS service)
  api/                 HTTP routes
  staging/             the ONLY order-capable code (own process, client ID 77)
backend/tests/         pytest
frontend/              React + TypeScript + Vite + ECharts
  src/ui/              shared kit (theme tokens, components, Chart, fmt, api); open #kit to see it
  src/shell/           nav.ts (the map of every page), top bar, data line, Ctrl+K, keys
  src/tabs/<tab>/      one folder per tab
docs/                  FEATURES, HANDOFF, PROPOSALS, briefs
settings.example.yaml  copy to settings.local.yaml (git-ignored)
```

## Run (development)
```
cd backend && python -m venv .venv && .venv\Scripts\activate   # Windows
pip install -e .[dev,tws] -c constraints.txt                     # the versions CI tests with
uvicorn trading_hub.app:app --port 8800 --reload

cd frontend && npm install && npm run dev                        # http://localhost:5173
```

## Command line (C9)
```
cd backend
python -m trading_hub serve            # the hub, serving frontend/dist when built (launcher/ starts it with TWS)
python -m trading_hub update           # Update all once (web steps; TWS steps need the running hub)
python -m trading_hub report [--send]  # session e-mail
python -m trading_hub offline --out F  # encrypted offline file
python -m trading_hub site             # public market-only page in site/build/
python -m trading_hub tws-test | check-update [--pull] | scan [PV flags]
```

## Offline diagnostics (command line, B7 and B8)
ONE trade performance, IBKR Activity Statement checks, and matching ONE trades to statement fills.
Results are JSON and use account aliases from your settings.
```
cd backend
python -m trading_hub.analysis perf <ONE Summary/Detail CSVs, oldest first> [--month YYYY-MM]
python -m trading_hub.analysis statement <Activity Statement CSVs> [--since YYYY-MM]
python -m trading_hub.analysis attribute --detail <ONE Detail CSV> <Activity Statement CSVs>
```
Add `--out result.json` before the command name to write the result to a file.

## Test
```
cd backend && pytest
cd frontend && npm run build
```
