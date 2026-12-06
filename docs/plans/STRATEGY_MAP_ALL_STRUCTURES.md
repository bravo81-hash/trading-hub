# Strategy map: place every index structure from the hub's own rules (plan)

Bhavik, 7 Dec 2026: the index map shows put calendar, call calendar and fly + call diagonal only as "Untested" chips,
but the hub already carries the SPX Fly app's per-structure rules (Index > Rule cards > FLY verdicts).

Plan:
1. Audit the go/skip gates per structure (index/fly verdict, strategies, engine, regime, A14, F49, put BWB, calendars).
2. Dissect each structure's legs (vega/theta/gamma, term structure, skew, delta) for where the rules are silent.
3. Place every structure on the VIX/VIX3M x VIX9D/VIX map from the same verdict code; solid ring = rule, dashed = heuristic.
4. Tests, typecheck, build, CI; before/after screenshots; Claude verifies and merges.
