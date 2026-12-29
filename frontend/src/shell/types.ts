export type Shell = {
  tabs: string[];
  landing: string;
  et: string;
  melbourne: string;
  session: "closed" | "pre" | "open" | "last_hour" | "post";
  minutes_to_last_hour: number | null;
  /** The clock in the top bar: minutes to the close and to the last hour, and how far the session is (0..1). */
  clock?: { phase: string; start: string | null; close: string | null; close_mel?: string; minutes_left: number | null; minutes_to_start: number | null; elapsed: number | null };
  account: string;
  accounts: string[];
  tws: { place?: string | null; port: number | null; connected: boolean; mode: "live" | "paper" | "unknown"; readonly: boolean; last_error: string | null; client_id: number | null };
  staging_enabled: boolean;
  configured: boolean;
  /** Newest index closes that jumped >25% with no next close yet: left out of charts until confirmed (index_suspect). */
  phone_notes?: number;
  /** Strategy families paused in Settings ("cal" = SPX/RUT calendars): left out of every new-trade screen. */
  paused?: string[];
  unconfirmed_closes?: { symbol: string; date: string; close: number; prev: number; change_pct: number }[];
  token: string;
  /** One hub, two computers (30 Dec 2026): `warn` when the other one isn't getting his latest data. */
  twin?: { on: boolean; name?: string; warn?: string | null; left?: { seen: boolean; on?: string } | null };
  /** 11 Dec 2026: the decision snapshot every tab reads. When its id moves, every panel reloads together. */
  snapshot?: { id: string; built: string; vol?: Record<string, unknown> } | null;
};

export type Fresh = { source: string; label: string; state: "ok" | "stale" | "pending" | "failed" | "missing"; age_min: number | null; last_ok: string | null; error: string | null; note?: string | null };
