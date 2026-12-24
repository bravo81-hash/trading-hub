// Alert hours (N16, 24 Dec 2026): the day as a bar from midnight to midnight in Melbourne, with the US session on it. Plain sums, tested in tests/hours.test.ts.
export type AlertCfg = { on: boolean; from: string; to: string; target: boolean; stop: boolean; date: boolean; own?: boolean; dip?: boolean; changed?: string | null };
export type Sent = { trade: string; grp: "target" | "stop" | "date" | "own" | "dip"; title: string; text: string; at: string; sent: string | null; cleared: string | null };

export const DAY = 1440;
export const mins = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
export const hhmm = (m: number) => `${String(Math.floor((((m % DAY) + DAY) % DAY) / 60)).padStart(2, "0")}:${String((((m % DAY) + DAY) % DAY) % 60).padStart(2, "0")}`;
/** Every half hour, for the pickers. */
export const TIMES = Array.from({ length: 48 }, (_, i) => hhmm(30 * i));

/** The parts of the day between two times, over midnight too. The same time twice is the whole day. */
export function spans(from: number, to: number): [number, number][] {
  return from === to ? [[0, DAY]] : from < to ? [[from, to]] : ([[from, DAY], [0, to]] as [number, number][]).filter(([a, b]) => b > a);
}

const wall = (at: Date, zone: string) => { const p = new Intl.DateTimeFormat("en-GB", { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(at); return mins(p); };
/** The US session in Melbourne minutes, as the clocks stand on that day: 01:30 to 08:00 in summer, 23:30 to 06:00 in winter. */
export function session(at: Date): [number, number] {
  const d = wall(at, "Australia/Melbourne") - wall(at, "America/New_York");
  return [(((570 + d) % DAY) + DAY) % DAY, (((960 + d) % DAY) + DAY) % DAY];
}

/** What his hours mean for a night of US trading, in one or two sentences. */
export function meaning(c: Pick<AlertCfg, "from" | "to">, at: Date): string {
  const [a, b] = session(at), len = (((b - a) % DAY) + DAY) % DAY, on = spans(mins(c.from), mins(c.to));
  const inside = (m: number) => on.some(([x, y]) => m >= x && m < y);
  let live = 0;
  for (let i = 0; i < len; i += 5) if (inside((a + i) % DAY)) live += 5;
  if (live >= len) return "All of the US session is inside these hours, so you hear about it within minutes.";
  const rest = `${live ? "The rest of the night" : "What happens in it"} waits until ${c.from}, and you only hear about it if it is still true then.`;
  return live ? `${live >= 60 ? `${Math.round(live / 30) / 2} h` : `${live} min`} of the US session is inside these hours. ${rest}` : `The US session is outside these hours. ${rest}`;
}
