// System (C9): Update all and the timer (N3/A14), feed health, TWS test (F13), settings (N9, G15), sharing (L1 e-mail,
// L3 public market page, L4 encrypted offline file), self-update (N8) and the guide (M1).
import { useEffect, useState } from "react";
import { getToken, postJSON } from "../../ui/api";
import { Banner, FreshChip, Missing, Panel, Pill, SubTabs, Table, Tag, Tile } from "../../ui/components";
import type { FreshState, Tone } from "../../ui/components";
import { timeET } from "../../ui/fmt";
import { useGet, type J } from "../market/data";
import { go, useRoute } from "../../ui/route";
import { Guide } from "./guide";
import { PhoneSync } from "./phone";
import { Settings } from "./settings";
import { DataSources } from "./sources";

type Part = "health" | "sources" | "settings" | "sharing" | "phone" | "guide";
const ST: Record<string, Tone> = { done: "g", partial: "a", failed: "r", skipped: "n", running: "b", waiting: "n" };

export default function SystemTab() {
  const { sub } = useRoute();
  const part: Part = (["health", "sources", "settings", "sharing", "phone", "guide"] as Part[]).includes(sub as Part) ? (sub as Part) : "health";
  const setPart = (p: Part) => go("system", p);
  return (
    <>
      <SubTabs items={[{ id: "health", label: "Health & updates" }, { id: "sources", label: "Data sources" }, { id: "settings", label: "Settings" }, { id: "sharing", label: "Sharing" }, { id: "phone", label: "Phone" }, { id: "guide", label: "Guide" }]}
        value={part} onChange={setPart} />
      {part === "health" && <Health />}
      {part === "sources" && <DataSources />}
      {part === "settings" && <Settings />}
      {part === "sharing" && <Sharing />}
      {part === "phone" && <PhoneSync />}
      {part === "guide" && <Guide />}
    </>
  );
}

function Health() {
  const [gen, setGen] = useState(0);
  const u = useGet("/api/system/update", gen);
  const f = useGet("/api/freshness", gen);
  const a = useGet("/api/system/about");
  const [msg, setMsg] = useState<string | null>(null);
  const running = !!u.data?.running;
  useEffect(() => { if (!running) return; const t = setTimeout(() => setGen((g) => g + 1), 2000); return () => clearTimeout(t); }, [running, gen]);
  const start = () => postJSON<J>("/api/system/update").then((r) => { setMsg(r.started ? null : r.detail); setGen((g) => g + 1); }).catch((e) => setMsg(e.message));
  const d = u.data;
  // failed or stale is a problem; "missing" is a source that hasn't run yet (it runs from its own page or in US hours)
  const bad = ((f.data ?? []) as FreshState[]).filter((x) => x.state === "failed" || x.state === "stale");
  const notRun = ((f.data ?? []) as FreshState[]).filter((x) => x.state === "missing");
  return (
    <>
      {a.data?.demo && <Banner tone="a" title="Demo data">Risk is reading a synthetic book (risk.demo_inputs). Remove it from settings.local.yaml for live data.</Banner>}
      <div className="tiles">
        <Tile label="Last update" value={d?.finished ? timeET(d.finished, true) : null} why="never run" sub={d?.source ? `${d.source} · session ${d.session}` : undefined} />
        <Tile label="Next automatic" value={d?.next_auto ? timeET(d.next_auto, true) : d ? "off" : null} why="not loaded"
          sub={d ? `every ${d.every.open_min} min open · ${d.every.closed_min} min closed` : undefined} />
        <Tile label="Sources failing" info="Failed or out of date. Sources not run yet are counted apart: they run from their own page (Stocks, Review) or in US market hours (index chain, surface recorder)."
          value={f.data ? String(bad.length) : null} why={f.err ?? "loading"} valueClass={bad.length ? "dn" : "up"}
          sub={f.data ? `of ${f.data.length}${notRun.length ? ` · ${notRun.length} not run yet` : ""}` : undefined} />
        <div className="panel kpi">
          <div className="lab">Update all</div>
          <button className="btn" onClick={start} disabled={running} style={{ marginTop: 6 }}>{running ? "Updating…" : "Check now"}</button>
          <div className="sub">{msg ?? "TWS steps first, then the web sources"}</div>
        </div>
      </div>
      <div className="grid2">
        <Panel title="Update steps" info="One step at a time. TWS steps are skipped while TWS is not connected; each failure says why.">
          <Table rows={d?.steps} rowKey={(s: J) => s.key} missingWhy={u.err ?? "never run"} empty="No update has run yet: press Check now." columns={[
            { key: "s", label: "", render: (s: J) => <Pill tone={ST[s.state] ?? "n"}>{s.state}</Pill> },
            { key: "l", label: "Step", render: (s: J) => <><b>{s.label}</b> <span className="muted">{s.feeds}</span></> },
            { key: "d", label: "Detail", render: (s: J) => <span className="note">{s.detail}{s.secs != null ? ` (${s.secs}s)` : ""}</span> }]} />
        </Panel>
        <Panel title="Data sources" info="Every source the hub reads, with its age and last error. Missing means never fetched, not zero." link={{ label: "Dates & refresh", onClick: () => go("system", "sources") }}>
          {f.data ? <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>{(f.data as FreshState[]).map((x) => <FreshChip key={x.label} f={x} />)}</div> : <Missing why={f.err ?? "loading"} />}
        </Panel>
      </div>
      <div className="grid2">
        <TwsTest />
        <Updater />
      </div>
    </>
  );
}

function TwsTest() {
  const [r, setR] = useState<J | null>(null);
  const [busy, setBusy] = useState(false);
  const run = () => { setBusy(true); fetch("/api/system/tws-test").then((x) => x.json()).then(setR).finally(() => setBusy(false)); };
  return (
    <Panel title="Test TWS connection" right={<button className="btn" onClick={run} disabled={busy}>{busy ? "Testing…" : "Run test"}</button>}
      info="Port, the hub's read-only session, then one SPX quote. Read-only: a quote request, never an order.">
      {!r ? <p className="muted">Not run yet.</p> : (
        <Table rows={r.checks} rowKey={(c: J) => c.check} columns={[
          { key: "o", label: "", render: (c: J) => <Pill tone={c.ok === null ? "n" : c.ok ? "g" : "r"}>{c.ok === null ? "not tried" : c.ok ? "OK" : "fail"}</Pill> },
          { key: "c", label: "Check", render: (c: J) => <b>{c.check}</b> },
          { key: "d", label: "Result", render: (c: J) => <span className="note">{c.detail}</span> }]} />)}
    </Panel>
  );
}

function Updater() {
  const [gen, setGen] = useState(0);
  const [fetchIt, setFetch] = useState(false);
  const c = useGet(`/api/system/updater?fetch=${fetchIt}`, gen);
  const [msg, setMsg] = useState<string | null>(null);
  const d = c.data;
  const pull = () => postJSON<J>("/api/system/updater").then((r) => { setMsg(r.detail); setGen((g) => g + 1); }).catch((e) => setMsg(e.message));
  return (
    <Panel title="Software update" right={<button className="btn" onClick={() => { setFetch(true); setGen((g) => g + 1); }}>Check for updates</button>}
      info="Fast-forward only: never merges, rebases or discards local changes. Restart the hub afterwards.">
      {!d ? <Missing why={c.err ?? "loading"} /> : !d.ok ? <Banner tone="a" title={d.error} /> : (
        <>
          <p><b>{d.branch}</b> <span className="muted">{d.head}</span></p>
          <p>{d.behind ? <Pill tone="a">{d.behind} update(s) waiting</Pill> : <Pill tone="g">up to date{fetchIt ? "" : " (as of the last fetch)"}</Pill>}
            {d.dirty && <> <Pill tone="r">local changes</Pill></>}{d.ahead > 0 && <> <Pill tone="r">{d.ahead} local commit(s)</Pill></>}</p>
          {d.incoming?.length > 0 && <ul className="note">{(d.incoming as string[]).map((x) => <li key={x}>{x}</li>)}</ul>}
          {d.behind > 0 && <button className="btn" onClick={pull} disabled={d.dirty || d.ahead > 0}>Update now</button>}
        </>)}
      {msg && <p className="note">{msg}</p>}
    </Panel>
  );
}

function Sharing() {
  const [pw, setPw] = useState("");
  const [msg, setMsg] = useState<Record<string, string>>({});
  const say = (k: string, v: string) => setMsg((m) => ({ ...m, [k]: v }));
  const offline = async () => {
    say("off", "Building…");
    const r = await fetch("/api/system/offline", { method: "POST", headers: { "Content-Type": "application/json", "X-Hub-Token": getToken() }, body: JSON.stringify({ passphrase: pw }) });
    if (!r.ok) { say("off", (await r.json().catch(() => ({}))).detail ?? r.statusText); return; }
    const name = /filename="([^"]+)"/.exec(r.headers.get("content-disposition") ?? "")?.[1] ?? "trading-hub_offline.html";
    const url = URL.createObjectURL(await r.blob());
    const el = document.createElement("a"); el.href = url; el.download = name; el.click(); URL.revokeObjectURL(url);
    const miss = r.headers.get("x-missing");
    say("off", `Saved ${name} (${r.headers.get("x-views")} views${miss ? `; missing: ${miss}` : ""}).`); setPw("");
  };
  const email = () => { say("mail", "Sending…"); postJSON<J>("/api/system/report/send").then((r) => say("mail", r.detail)).catch((e) => say("mail", e.message)); };
  const site = () => { say("site", "Building…"); postJSON<J>("/api/system/public-site").then((r) => say("site", `Built ${r.file}: ${r.views} views${r.missing.length ? `, missing ${r.missing.join(", ")}` : ""}.`)).catch((e) => say("site", e.message)); };
  return (
    <div className="grid2">
      <Panel title="Session report e-mail" right={<Tag kind="read-only" />} info="TWS Matcher's report: IBKR vs ONE, risk per account, today's P&L. Aliases only; refused if an account ID or e-mail address would be in it.">
        <p className="note">Set from/to under Settings. The Gmail app password goes in the OS keyring (service trading-hub, user smtp), never in a file.</p>
        <p><a href="/api/system/report/preview" target="_blank" rel="noreferrer">Preview</a> · <button className="btn" onClick={email}>Send now</button></p>
        {msg.mail && <p className="note">{msg.mail}</p>}
      </Panel>
      <Panel title="Encrypted offline file" info="Every private view in one HTML file for the work PC. It opens offline and decrypts in the browser; your passphrase is used once and not kept.">
        <p><input className="input" type="password" placeholder="Passphrase (12+ characters)" value={pw} onChange={(e) => setPw(e.target.value)} />{" "}
          <button className="btn" onClick={offline} disabled={pw.length < 12}>Build and save</button></p>
        {msg.off && <p className="note">{msg.off}</p>}
      </Panel>
      <Panel title="Public market page" info="Market data only (no positions, P&L, plans, journal or held names), checked for account IDs and e-mail addresses before it is written. Publishing it is a separate step.">
        <p><button className="btn" onClick={site}>Build site/build/index.html</button></p>
        {msg.site && <p className="note">{msg.site}</p>}
      </Panel>
    </div>
  );
}
