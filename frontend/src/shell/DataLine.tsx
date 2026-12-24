// The line under the top bar, the same on every screen: one sentence on whether what he sees is current, a word per
// reading this screen uses, and the one Refresh. It replaced the source counts and the strip of market readings (23 Dec 2026).
import { Dot } from "../ui/components";
import { go } from "../ui/route";
import { rowsFor, rowTone, rowWord, summary, type Row, type RowId } from "./line";
import { RefreshHere, startRefresh, useRefresh } from "./Refresh";
import type { Shell } from "./types";
import { useLine } from "./useLine";

const SHORT: Partial<Record<RowId, string>> = { marks: "Option prices", greeks: "Greeks", pnl: "P&L", spx: "SPX", rut: "RUT", fly: "FLY", closes: "Daily", held: "Held options", ideas: "Ideas" };
const QUOTES = new Set<RowId>(["spx", "rut", "vix", "fly"]);

/** Which TWS this is. Connected + live = green LIVE, paper = teal PAPER, away = red with the last error in the tooltip. */
function twsBadge(tws: Shell["tws"] | undefined): { text: string; color: string; tone: "g" | "r" | "n"; tip: string } {
  if (!tws) return { text: "TWS ?", color: "var(--dim)", tone: "n", tip: "Hub not reachable" };
  if (!tws.connected) return { text: "TWS offline", color: "var(--red)", tone: "r", tip: tws.last_error ? `Last error: ${tws.last_error}` : "Not connected" };
  const on = tws.place ? ` · ${tws.place}` : "", ro = `Read-only connection${tws.place ? ` to TWS on ${tws.place}` : ""}, client ${tws.client_id ?? "?"}`;
  if (tws.mode === "live") return { text: `TWS live${on}`, color: "var(--green)", tone: "g", tip: `${ro} · live account` };
  if (tws.mode === "paper") return { text: `TWS paper${on}`, color: "var(--teal)", tone: "g", tip: `${ro} · paper account` };
  return { text: `TWS port ${tws.port ?? "?"}${on}`, color: "var(--dim)", tone: "g", tip: `${ro} · live or paper not known from the port` };
}

export function DataLine({ shell, account, needs, also }: { shell: Shell | null; account: string; needs: readonly RowId[]; also?: readonly string[] }) {
  const { line, now, asked } = useLine();
  const { s: run } = useRefresh();
  const sum = summary(line, needs, now), tws = twsBadge(shell?.tws);
  const reading = new Set((run?.steps ?? []).filter((x) => run?.running && x.state === "running").map((x) => x.key));
  const busy = (r: Row) => r.steps.some((k) => reading.has(k)) || (!!line?.reading && QUOTES.has(r.id));
  const rank = (r: Row) => ({ failed: 0, missing: 1, old: 2, updating: 3, ok: 4 })[r.state];
  const rows = (line ? rowsFor(line, needs) : []).filter((r) => r.id !== "tws").sort((a, b) => rank(a) - rank(b));
  const head = !asked ? { tone: "n" as const, text: "Asking the hub…" } : sum;
  return (
    <div className={`dline ${head.tone}`} role="status">
      <span className="dl-tws" title={tws.tip}><Dot tone={tws.tone} /><b style={{ color: tws.color }}>{tws.text}</b> <span title="The hub reads TWS; it never sends an order from this connection">🔒</span></span>
      <button className="dl-say" onClick={() => go("today", "data")} title={`${sum.bad.length ? sum.text : head.text}${sum.detail ? `\n${sum.detail}` : ""}\n\nClick for every reading, its age and its source.`}>
        <Dot tone={head.tone} /><b>{sum.bad.length ? sum.text.split(":")[0] : head.text}</b>{!sum.bad.length && sum.detail && head.tone === "g" && <span className="dim"> · {sum.detail}</span>}
      </button>
      <span className="dl-rows">
        {rows.map((r) => {
          const b = busy(r), t = rowTone(r);
          return (
            <button key={r.id} className={`dl-r ${b ? "b" : t}`} disabled={!r.steps.length || !!run?.running} onClick={() => startRefresh({ steps: r.steps, account })}
              title={`${r.label}: ${line ? rowWord(r, line, now) : ""}${r.why ? `\n${r.why}` : ""}${r.steps.length ? "\n\nClick to read it again." : ""}`}>
              {SHORT[r.id] ?? r.label} <b className="num">{b ? "reading…" : line ? rowWord(r, line, now) : ""}</b>
            </button>);
        })}
      </span>
      <RefreshHere account={account} needs={needs} also={also} />
    </div>
  );
}
