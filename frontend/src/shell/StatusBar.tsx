import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Dot, Missing } from "../ui/components";
import { RefreshAll } from "./Refresh";
import { go } from "../ui/route";
import { age, num, pct } from "../ui/fmt";
import type { Fresh, Shell } from "./types";


const SESSION: Record<Shell["session"], string> = { closed: "closed", pre: "pre-market", open: "open", last_hour: "last hour", post: "after close" };

type Unconfirmed = NonNullable<Shell["unconfirmed_closes"]>[number];

const UNCONFIRMED_NOTE = "A move this big is either a bad print or a real crash; until the next close confirms it, this day is left out of charts, realised vol and backtests. Check it in TWS.";

/** One line per index, with 2-dp levels and 1-dp percents, then the shared explanation. */
export function unconfirmedTitle(rows: Unconfirmed[]): string {
  const lines = rows.map((u) =>
    `${u.symbol} closed ${num(u.close, 2)} on ${u.date}, ${pct(u.change_pct, true)} from ${num(u.prev, 2)}.`);
  return [...lines, "", UNCONFIRMED_NOTE].join("\n");
}

/** Short chip text: one index shows the symbol and move; several collapse to one chip. Detail lives in the tooltip. */
export function unconfirmedLabel(rows: Unconfirmed[]): string {
  if (rows.length === 1) {
    const u = rows[0];
    return `⚠ ${u.symbol} ${pct(u.change_pct, true)} unconfirmed`;
  }
  if (rows.length <= 3) return `⚠ ${rows.map((u) => u.symbol).join(", ")} unconfirmed`;
  return `⚠ ${rows.length} unconfirmed`;
}

/** Fixed tooltip so the status bar's overflow:hidden does not clip it, and so the type can be 14px (native title is too small). */
function TipChip({ className, label, tip }: { className: string; label: string; tip: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  function open() {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    const maxW = Math.min(520, window.innerWidth - 16);
    const left = Math.max(8, Math.min(r.left, window.innerWidth - maxW - 8));
    setPos({ top: r.bottom + 8, left });
  }
  return (
    <>
      <span ref={ref} className={className} tabIndex={0} onMouseEnter={open} onMouseLeave={() => setPos(null)} onFocus={open} onBlur={() => setPos(null)} aria-describedby={pos ? "unconfirmed-tip" : undefined}>
        {label}
      </span>
      {pos && createPortal(
        <div id="unconfirmed-tip" role="tooltip" className="statusbar-tip" style={{ top: pos.top, left: pos.left }}>{tip}</div>,
        document.body,
      )}
    </>
  );
}

/** 8 Dec: connected + live = green LIVE, connected + paper = teal PAPER, not connected = red "TWS offline" (last error in
 * the tooltip). Live was red before, which read as an alarm on a healthy connection. */
export function twsBadge(tws: Shell["tws"] | undefined): { text: string; color: string; dot: "g" | "r" | "n"; tip: string } {
  if (!tws) return { text: "TWS ?", color: "var(--dim)", dot: "n", tip: "Backend not reachable" };
  if (!tws.connected) return { text: "TWS offline", color: "var(--red)", dot: "r", tip: tws.last_error ? `Last error: ${tws.last_error}` : "Not connected" };
  const ro = `Read-only connection, client ${tws.client_id ?? "?"}`;
  if (tws.mode === "live") return { text: "LIVE", color: "var(--green)", dot: "g", tip: `${ro} · live account` };
  if (tws.mode === "paper") return { text: "PAPER", color: "var(--teal)", dot: "g", tip: `${ro} · paper account` };
  return { text: `port ${tws.port ?? "?"}`, color: "var(--dim)", dot: "g", tip: `${ro} · live or paper not known from the port` };
}

export function StatusBar({ shell, fresh, account, setAccount, findAge }: { shell: Shell | null; fresh: Fresh[] | null; account: string; setAccount: (a: string) => void; findAge?: number | null }) {
  const tws = shell?.tws;
  const badge = twsBadge(tws);
  const lhPct = shell?.minutes_to_last_hour != null ? Math.max(0, 1 - shell.minutes_to_last_hour / 300) : 1;
  const unconfirmed = shell?.unconfirmed_closes ?? [];
  return (
    <div className="status">
      <select className="chip" value={account} onChange={(e) => setAccount(e.target.value)} title="Account (a cycles)" aria-label="account">
        {(shell?.accounts?.length ? ["All", ...shell.accounts] : [account]).map((a) => <option key={a} value={a}>{a}</option>)}
      </select>
      <span className={`chip tws-chip ${tws && !tws.connected ? "bad" : ""}`} title={badge.tip}>
        <Dot tone={badge.dot} />{tws?.connected && "TWS "}<b style={{ color: badge.color }}>{badge.text}</b> 🔒
      </span>
      <RefreshAll account={account} findAge={findAge} />
      {unconfirmed.length > 0 && (
        <TipChip className="chip unconfirmed" label={unconfirmedLabel(unconfirmed)} tip={unconfirmedTitle(unconfirmed)} />
      )}
      {shell && !shell.configured && <span className="chip warn" title="Copy settings.example.yaml to settings.local.yaml and fill in account IDs">Not configured</span>}
      <span className="sep" />
      <Sources fresh={fresh} />
      <span className="spacer" />
      {shell ? (
        <>
          <span className="num"><b>{shell.et} ET</b> · {shell.melbourne} MEL · {SESSION[shell.session]}</span>
          {shell.minutes_to_last_hour != null && (
            <span className="lh" title="At 14:30 ET the app opens on Session">
              Last hour in {Math.floor(shell.minutes_to_last_hour / 60)}h{String(shell.minutes_to_last_hour % 60).padStart(2, "0")}m
              <span className="lhbar"><i style={{ width: `${lhPct * 100}%` }} /></span>
            </span>
          )}
          {shell.session === "last_hour" && <span className="chip warn">Last hour</span>}
        </>
      ) : <span className="dn">Backend not reachable</span>}
    </div>
  );
}

/** Data freshness in one chip that never runs off the bar: a count per state, the names of sources that need a look
 * (stale, failed, never fetched), and every source with its age in the tooltip. */
function Sources({ fresh }: { fresh: Fresh[] | null }) {
  if (fresh == null) return <span className="chip"><Missing why="backend not reachable" /> sources</span>;
  const bad = fresh.filter((f) => f.state !== "ok");
  const all = fresh.map((f) => `${f.label}: ${f.state === "missing" ? "never fetched" : f.state === "failed" ? `failed${f.error ? ` (${f.error})` : ""}` : f.state === "pending" ? (f.note ?? "waiting") : age(f.age_min)}`).join("\n");
  // 11 Dec: one count per state ("10 of 21 sources fresh · 7 never · 3 waiting") instead of a list of names that ran
  // off the bar mid-word. Every source with its age is in the tooltip; a click opens Settings → Data sources.
  const n = (st: string) => bad.filter((f) => f.state === st).length;
  const parts = ([["stale", "stale"], ["failed", "failed"], ["pending", "waiting"], ["missing", "never"]] as const)
    .filter(([st]) => n(st) > 0).map(([st, word]) => <span key={st} className={st === "failed" ? "dn" : st === "missing" ? "" : "wa"}> · {n(st)} {word}</span>);
  return (
    <span className="chip src-chip" title={`${all}\n\nClick to open Settings → Data sources.`} onClick={() => go("system", "sources")} role="link" tabIndex={0}
      onKeyDown={(e) => { if (e.key === "Enter") go("system", "sources"); }}>
      <Dot tone={bad.some((f) => f.state === "failed") ? "r" : bad.some((f) => f.state === "stale" || f.state === "pending") ? "a" : bad.length ? "n" : "g"} />
      {fresh.length - bad.length} of {fresh.length} sources fresh
      {parts}
    </span>
  );
}
