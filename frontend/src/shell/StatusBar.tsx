import { Dot, Missing, Tone } from "../ui/components";
import { age } from "../ui/fmt";
import type { Fresh, Shell } from "./types";

const tone: Record<Fresh["state"], Tone> = { ok: "g", stale: "a", failed: "r", missing: "n" };

const SESSION: Record<Shell["session"], string> = { closed: "closed", pre: "pre-market", open: "open", last_hour: "last hour", post: "after close" };

// Quotes arrive with chunk C4 (Market). Until then they show as missing, never as 0.
const QUOTES = ["SPY", "QQQ", "IWM", "VIX"];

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
      {shell && !shell.configured && <span className="chip warn" title="Copy settings.example.yaml to settings.local.yaml and fill in account IDs">Not configured</span>}
      <span className="sep" />
      <span className="chip" title="Data freshness per source">
        {fresh == null ? <><Missing why="backend not reachable" /> sources</> :
          fresh.map((f, i) => (
            <span key={f.source} title={f.error ?? (f.last_ok ? `last update ${f.last_ok}` : "never fetched")} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
              {i > 0 && " · "}<Dot tone={tone[f.state]} />{f.label} {f.state === "missing" ? <Missing why="never fetched" /> : f.state === "failed" ? "failed" : age(f.age_min)}
            </span>
          ))}
      </span>
      <span className="sep" />
      {QUOTES.map((q) => <span key={q} className="num">{q} <Missing why="market data arrives with the Market chunk (C4)" /></span>)}
      <span className="spacer" />
      {shell ? (
        <>
          <span className="num"><b>{shell.et} ET</b> · {shell.melbourne} MEL · {SESSION[shell.session]}</span>
          {shell.minutes_to_last_hour != null && (
            <span className="lh" title="At 14:30 ET the app opens on Index">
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
