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
docs/                  FEATURES, HANDOFF, PROPOSALS, briefs
settings.example.yaml  copy to settings.local.yaml (git-ignored)
```

## Run (development)
```
cd backend && python -m venv .venv && .venv\Scripts\activate   # Windows
pip install -e .[dev]
uvicorn trading_hub.app:app --port 8800 --reload

cd frontend && npm install && npm run dev                        # http://localhost:5173
```

## Test
```
cd backend && pytest
cd frontend && npm run build
```
