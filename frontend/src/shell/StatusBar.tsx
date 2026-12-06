import { Dot, Missing } from "../ui/components";
import { age } from "../ui/fmt";
import type { Fresh, Shell } from "./types";


const SESSION: Record<Shell["session"], string> = { closed: "closed", pre: "pre-market", open: "open", last_hour: "last hour", post: "after close" };

export function StatusBar({ shell, fresh, account, setAccount }: { shell: Shell | null; fresh: Fresh[] | null; account: string; setAccount: (a: string) => void }) {
  const tws = shell?.tws;
  const mode = tws?.mode === "live" ? "LIVE" : tws?.mode === "paper" ? "PAPER" : "port?";
  const lhPct = shell?.minutes_to_last_hour != null ? Math.max(0, 1 - shell.minutes_to_last_hour / 300) : 1;
  return (
    <div className="status">
      <select className="chip" value={account} onChange={(e) => setAccount(e.target.value)} title="Account (a cycles)" aria-label="account">
        {(shell?.accounts?.length ? ["All", ...shell.accounts] : [account]).map((a) => <option key={a} value={a}>{a}</option>)}
      </select>
      <span className={`chip ${tws && !tws.connected ? "bad" : ""}`} title={tws?.last_error ?? `Read-only connection, client ${tws?.client_id ?? "?"}`}>
        <Dot tone={tws?.connected ? "g" : "r"} />TWS <b style={{ color: tws?.mode === "live" ? "var(--red)" : "var(--amber)" }}>{mode}</b> 🔒
        {tws && !tws.connected && <span> · not connected</span>}
      </span>
      {shell?.unconfirmed_closes?.map((u) => (
        <span key={u.symbol + u.date} className="chip bad"
          title={`${u.symbol} closed ${u.close} on ${u.date}, ${u.change_pct > 0 ? "+" : ""}${u.change_pct}% from ${u.prev}. A move this big is either a bad print or a real crash; until the next close confirms it, this day is left out of charts, realised vol and backtests. Check it in TWS.`}>
          {u.symbol} {u.change_pct > 0 ? "+" : ""}{u.change_pct.toFixed(1)}% on {u.date.slice(5)} unconfirmed · left out of charts
        </span>
      ))}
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
  const all = fresh.map((f) => `${f.label}: ${f.state === "missing" ? "never fetched" : f.state === "failed" ? `failed${f.error ? ` (${f.error})` : ""}` : age(f.age_min)}`).join("\n");
  return (
    <span className="chip" title={all} style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}>
      <Dot tone={bad.some((f) => f.state === "failed") ? "r" : bad.some((f) => f.state === "stale") ? "a" : bad.length ? "n" : "g"} />
      {fresh.length - bad.length} of {fresh.length} sources fresh
      {bad.length > 0 && <span> · {bad.map((f) => `${f.label} ${f.state === "missing" ? "never" : f.state}`).join(" · ")}</span>}
    </span>
  );
}
