// Check a desk-page plan (13 Dec 2026). The Options Live Trading Desk study page copies one plan as JSON ("Copy for hub");
// pasted here, the hub runs its own checks on it: hub rule or REJECTED, today's VIX gates, the day's verdict, SMSF and
// earnings. Read-only: nothing is stored or staged. The hub wins when the two disagree.
import { useState } from "react";
import { postJSON } from "../../ui/api";
import { Pill } from "../../ui/components";
import type { Tone } from "../../ui/components";
import type { J } from "../market/data";

const TONE: Record<string, { tone: Tone; label: string }> = {
  pass: { tone: "g", label: "PASS" }, fail: { tone: "r", label: "FAIL" }, warn: { tone: "a", label: "WARN" },
  missing: { tone: "n", label: "MISSING" }, info: { tone: "b", label: "INFO" }, error: { tone: "r", label: "ERROR" } };

export function PlanCheck({ account }: { account: string }) {
  const [text, setText] = useState("");
  const [out, setOut] = useState<J | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true); setErr(null);
    try { setOut(await postJSON<J>("/api/desk/plan-check", { plan: text, account })); }
    catch (e) { setErr(String((e as Error).message ?? e)); setOut(null); }
    finally { setBusy(false); }
  };
  const t = out ? TONE[out.status] ?? TONE.missing : null;
  return (
    <div style={{ display: "grid", gap: 10, fontSize: 12.5 }}>
      <div className="muted">Paste a plan from the <b>Copy for hub</b> button of your own desk file, the one saved on your computer. The hub checks it with its own rules and data;
        the page's numbers are stand-ins. Nothing is stored or staged.</div>
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} spellCheck={false}
        placeholder='{"kind":"desk-plan","v":1,"sym":"AAPL","strat":"wheel",...}'
        style={{ width: "100%", fontFamily: "var(--mono, monospace)", fontSize: 11.5, resize: "vertical" }} />
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <button className="btn" disabled={busy || !text.trim()} onClick={run}>{busy ? "Checking…" : "Check with the hub"}</button>
        {text && <button className="btn" onClick={() => { setText(""); setOut(null); setErr(null); }}>Clear</button>}
        {err && <span className="dn">{err}</span>}
      </div>
      {out && t && <>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}><Pill tone={t.tone}>{t.label}</Pill><b>{out.summary}</b></div>
        <div style={{ display: "grid", gap: 6 }}>
          {(out.rows ?? []).map((r: J, i: number) => {
            const rt = TONE[r.status] ?? TONE.missing;
            return (
              <div key={i} style={{ display: "grid", gridTemplateColumns: "84px 72px minmax(0, 1fr)", gap: 8, alignItems: "baseline" }}>
                <span className="muted">{r.check}</span><Pill tone={rt.tone}>{rt.label}</Pill>
                <span>{r.text}{r.tag && <span className="muted"> · {r.tag}</span>}</span>
              </div>
            );
          })}
        </div>
      </>}
    </div>
  );
}
