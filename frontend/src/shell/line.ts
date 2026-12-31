// "Is what I'm looking at fresh?" in plain words (23 Dec 2026). The hub sends one row per reading (GET /api/system/line:
// when it was read, whether that is still good, what refreshes it); this turns the rows a screen uses into one sentence,
// a word per row and the steps a Refresh needs. Ages count from the hub's own clock. No React here, so `npm test` runs it.

export type RowId = "tws" | "positions" | "one" | "marks" | "greeks" | "pnl" | "spx" | "rut" | "vix" | "closes" | "fly" | "held" | "ideas" | "verdict";
export type RowState = "ok" | "old" | "failed" | "missing" | "updating";
export type Row = { id: RowId; label: string; state: RowState; at: string | null; why: string | null; steps: string[]; close?: string; live?: boolean; snapshot?: string;
  /** The ONE report: trades he made since, to write down in ONE after the close. */ record?: number };
export type Line = {
  now: string; phase: "closed" | "pre" | "open" | "last_hour" | "post"; live: boolean; session: string; rows: Row[]; quote_max_min: number;
  /** The rows whose quotes are being read right now. */ reading: string[] | null; auto: { timer: boolean; text: string } | null;
  /** Whether everything was read ahead of the last hour (N22). */ prep?: Prep | null;
};
export type Prep = { phase: "off" | "waiting" | "reading" | "ready" | "part"; tone: "g" | "a" | "n"; text: string; ready_by?: string; missing: { key: string; label: string; why: string | null }[] };
export type Tone = "g" | "a" | "r" | "b" | "n";

/** Read from TWS: with TWS away these can't be refreshed, so its own row counts as a problem on their screens. */
const FROM_TWS = new Set<RowId>(["positions", "marks", "greeks", "pnl", "spx", "rut", "vix", "fly", "held"]);
/** Reading it again can't mend it: he records the trades in ONE and exports it first. */
const HIS = new Set<RowId>(["one"]);
const SLOW = new Set(["find", "held_chains", "expected"]);   // minutes, not seconds: only when that is what is asked for
const ET = "America/New_York";
const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export const etDay = (ms: number) => new Intl.DateTimeFormat("en-CA", { timeZone: ET, year: "numeric", month: "2-digit", day: "2-digit" }).format(ms);
export const etTime = (ms: number) => new Intl.DateTimeFormat("en-GB", { timeZone: ET, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(ms);
const weekday = (iso: string) => WD[new Date(`${iso}T12:00:00Z`).getUTCDay()];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** A US day as he should read it today: "Mon" within the last week, "5 Oct" before that, because by then "Mon" would be
 *  taken for the last Monday. Both are YYYY-MM-DD; the phone uses it too. */
export function dayWord(iso: string, today: string): string {
  const days = (Date.parse(`${today}T12:00:00Z`) - Date.parse(`${iso}T12:00:00Z`)) / 86_400_000;
  return days < 7 ? weekday(iso) : `${Number(iso.slice(8, 10))} ${MON[Number(iso.slice(5, 7)) - 1]}`;
}

/** When something was read, in New York: "Mon 17:59". */
export const readAt = (at: string, nowMs: number): string => `${dayWord(etDay(Date.parse(at)), etDay(nowMs))} ${etTime(Date.parse(at))}`;

/** 0 → "just now", 4 → "4 min", 75 → "1 h 15 min". Null stays null: no time is never "just now". */
export function ageWords(min: number | null | undefined): string | null {
  if (min == null || !Number.isFinite(min)) return null;
  const m = Math.max(0, Math.floor(min));
  if (m < 1) return "just now";
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h} h${m % 60 ? ` ${m % 60} min` : ""}` : `${Math.floor(h / 24)} d`;
}

export const ageMin = (at: string | null, nowMs: number): number | null => {
  const t = at ? Date.parse(at) : NaN;
  return Number.isFinite(t) ? (nowMs - t) / 60_000 : null;
};

/** One reading's age as he should read it: "4 min" while the market trades, "Tue 15:58" once it doesn't, "Mon close" for
 *  a daily series. Never a bare "ok". */
export function rowWord(r: Row, line: Line, nowMs: number): string {
  if (r.id === "tws") return r.state === "ok" ? "connected" : "offline";
  if (r.state === "updating") return "updating";
  if (r.state === "missing") return "not read";
  if (r.id === "one" && r.record && r.state !== "failed") return `${r.record} to record ${r.state === "ok" ? "after the close" : "in ONE"}`;
  if (r.id === "one" && r.state === "old") return "doesn't match IBKR";
  const min = ageMin(r.at, nowMs);
  const today = etDay(nowMs);
  const when = r.close ? `${dayWord(r.close, today)} close` : min == null || !r.at ? null
    : line.live && etDay(Date.parse(r.at)) === today ? ageWords(min) : readAt(r.at, nowMs);
  if (r.state === "failed") return when ? `failed, last ${when}` : "failed";
  return when ?? "time unknown";
}

export const rowTone = (r: Row): Tone => ({ ok: "g", old: "a", failed: "r", missing: "n", updating: "b" } as Record<RowState, Tone>)[r.state];
/** Being read right now: by the Refresh (its running steps) or by the last-hour refresh. One rule for the line and Fresh data. */
export const isBusy = (r: Row, line: Line | null, running: ReadonlySet<string>) => r.steps.some((k) => running.has(k)) || !!line?.reading?.includes(r.id);
const needsFix = (r: Row) => r.state === "old" || r.state === "failed" || r.state === "missing";

/** The rows a screen is built from, in the hub's order. TWS joins them where a reading comes from TWS. */
export function rowsFor(line: Line, needs: readonly RowId[]): Row[] {
  const tws = needs.includes("tws") || needs.some((n) => FROM_TWS.has(n));
  return line.rows.filter((r) => needs.includes(r.id) || (tws && r.id === "tws"));
}

export type Summary = { tone: Tone; text: string; detail: string; bad: Row[] };

/** The one sentence: "Everything here is current", or what is not and how old it is. */
export function summary(line: Line | null, needs: readonly RowId[], nowMs: number): Summary {
  if (!line) return { tone: "r", text: "The hub does not answer: nothing here is updating", detail: "The page keeps asking every 20 seconds.", bad: [] };
  const rows = rowsFor(line, needs);
  const bad = rows.filter((r) => needsFix(r) && !(r.id === "tws" && !line.live));   // TWS away after hours is normal; its chip still says so
  if (!needs.length) return { tone: "n", text: "This page uses no live data", detail: "", bad: [] };
  if (bad.length) {
    const names = bad.map((r) => (r.id === "tws" ? "TWS is offline" : `${r.label} (${rowWord(r, line, nowMs)})`));
    const failed = bad.some((r) => r.state === "failed");
    return { tone: failed ? "r" : "a", bad, text: `${bad.length === 1 ? "1 thing here is not current" : `${bad.length} things here are not current`}: ${names.slice(0, 3).join(", ")}${names.length > 3 ? ` and ${names.length - 3} more` : ""}`,
      detail: bad.map((r) => `${r.label}: ${rowWord(r, line, nowMs)}${r.why ? `. ${r.why}` : ""}`).join("\n") };
  }
  const upd = rows.filter((r) => r.state === "updating");
  if (upd.length) return { tone: "b", text: `Working: ${upd.map((r) => r.label).join(", ")}`, detail: upd.map((r) => r.why ?? "").join("\n"), bad: [] };
  if (!line.live) {
    const day = weekday(line.session);
    return { tone: "n", bad: [], text: line.phase === "post" ? `Market closed: everything here is from today's session (${day})` : `Market closed: everything here is from the last session (${day})`,
      detail: "Prices move again at 09:30 ET. Numbers read after the close stay right until then." };
  }
  if (rows.every((r) => r.id === "tws")) return { tone: "g", bad: [], text: "TWS is connected", detail: "" };
  const ages = rows.filter((r) => r.id !== "tws" && r.id !== "verdict" && r.id !== "one" && !r.close).map((r) => ageMin(r.at, nowMs)).filter((x): x is number => x != null);
  const oldest = ages.length ? ageWords(Math.max(...ages)) : null;
  const later = rows.find((r) => r.id === "one")?.record;
  return { tone: "g", bad: [], text: "Everything here is current", detail: [oldest && `oldest reading ${oldest}`, later && `${later} to record in ONE after the close`].filter(Boolean).join(" · ") };
}

/** What the Refresh button runs on this screen: what is not current; when all is, the screen's quick readings again. */
export function refreshSteps(line: Line | null, needs: readonly RowId[], also: readonly string[] = []): { steps: string[]; fixes: boolean } {
  const rows = line ? rowsFor(line, needs) : [];
  const uniq = (xs: string[]) => [...new Set(xs)];
  const want = uniq(rows.filter((r) => needsFix(r) && !HIS.has(r.id)).flatMap((r) => r.steps));
  if (want.length) {
    const quick = want.filter((s) => !SLOW.has(s));
    return { steps: quick.length ? quick : want, fixes: true };
  }
  const all = uniq([...rows.flatMap((r) => r.steps), ...also]);
  const quick = all.filter((s) => !SLOW.has(s));
  return { steps: quick.length ? quick : all, fixes: false };
}
