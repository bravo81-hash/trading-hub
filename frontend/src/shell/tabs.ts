// Tab order, names and keyboard letters approved 2 Dec 2026 (docs/PROPOSALS.md). Session (the guided last-hour
// workflow) added first on 5 Dec 2026 (docs/design/MOCK_SESSION.html). Desk folded into Session → Brief on 6 Dec 2026.
export const TABS = [
  { id: "session", label: "Session", key: "l" },
  { id: "positions", label: "Positions", key: "p" },
  { id: "risk", label: "Risk & P&L", key: "r" },
  { id: "market", label: "Market", key: "m" },
  { id: "index", label: "Index", key: "i" },
  { id: "stocks", label: "Stocks", key: "s" },
  { id: "review", label: "Review", key: "v" },
] as const;

export const EXTRA = [
  { id: "stage", label: "Stage", key: "t" },
  { id: "system", label: "System", key: "y" },
] as const;

export const ALL = [...TABS, ...EXTRA];
export const KNOWN = new Set<string>(ALL.map((t) => t.id));
