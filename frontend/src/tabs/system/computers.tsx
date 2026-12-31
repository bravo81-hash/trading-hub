// System → Computers (30 Dec 2026): one hub, two computers. Which one runs it, how new the other one's copy is, and moving it over.
import { useEffect, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Missing, Panel, Pill } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { timeET } from "../../ui/fmt";
import { useGet, type J } from "../market/data";

const ago = (s: number | null | undefined) => (s == null ? null : s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 172_800 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86_400)} days ago`);
/** "Mac" and "PC" read better with "the"; a name of his own does not. */
const the = (n: string) => (/^(mac|pc|laptop|desktop)$/i.test(n) ? `the ${n}` : n), The = (n: string) => { const x = the(n); return x[0].toUpperCase() + x.slice(1); };
const iso = (epoch: number | null | undefined) => (epoch ? new Date(epoch * 1000).toISOString() : null);

/** What the other computer is doing, in one word and a colour. */
export function otherState(o: J): { tone: Tone; word: string } {
  if (!o) return { tone: "n", word: "not linked yet" };
  if (!o.on) return { tone: "n", word: "off" };
  if (o.problem) return { tone: "a", word: "has a problem" };
  return o.behind ? { tone: "b", word: "getting the newest copy" } : { tone: "g", word: "ready to take over" };
}

function Box({ name, hub, tone, word, rows }: { name: string; hub?: boolean; tone: Tone; word: string; rows: [string, string | null, string?][] }) {
  return (
    <div className={`twin-box${hub ? " on" : ""}`}>
      <svg viewBox="0 0 48 40" width="54" height="45" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round"><rect x="3" y="3" width="42" height="27" rx="3" /><path d="M18 37h12M24 30v7" />{hub && <path d="M10 21l7-7 6 5 9-10 6 5" />}</svg>
      <div className="twin-name"><b>{name}</b><Pill tone={tone}>{word}</Pill></div>
      <dl>{rows.map(([k, v, why]) => <div key={k}><dt>{k}</dt><dd>{v ?? <Missing why={why ?? "not known yet"} />}</dd></div>)}</dl>
    </div>
  );
}

export function Computers() {
  const [gen, setGen] = useState(0);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const g = useGet("/api/twin", gen), d = g.data;
  useEffect(() => { const t = setInterval(() => { if (!document.hidden) setGen((x) => x + 1); }, 10_000); return () => clearInterval(t); }, []);
  const run = (url: string, body?: unknown, ok?: string) => { setBusy(true); setMsg(null); postJSON<J>(url, body).then(() => setMsg(ok ?? null)).catch((e) => setMsg(e.message)).finally(() => { setBusy(false); setGen((x) => x + 1); }); };
  if (!d) return <Missing why={g.err ?? "loading"} />;
  if (!d.on) return (
    <div className="grid2">
      <Panel title="Use the hub on two computers">
        <p>The hub runs on one computer. The other one keeps the newest copy of everything and takes over when the first goes off, so your plans, notes, tickets and history are on both.</p>
        <p style={{ marginTop: 8 }}>The copy is encrypted and goes to the private GitHub repository your phone copy uses.</p>
        <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="This computer's name, e.g. Mac" aria-label="This computer's name" maxLength={20} />
          <button className="btn" disabled={busy} onClick={() => run("/api/twin/on", { name: name || undefined })}>Turn it on</button>
        </div>
        {msg && <p className="note" role="status">{msg}</p>}
      </Panel>
      <Panel title="Then, on the other computer">
        <p>With both on and Tailscale connected, run this in its trading-hub/backend folder:</p>
        <p className="mono" style={{ margin: "8px 0" }}>python -m trading_hub twin join {location.protocol === "https:" ? location.origin : "https://<this computer>.ts.net"}</p>
        <p className="note">It gets the key over the private link and fetches its first copy.</p>
      </Panel>
    </div>
  );
  const o = d.other, st = otherState(o), sent = iso(d.sent), left = d.left && !d.left.seen ? d.left : null;
  const move = () => { if (confirm(`Move the hub to ${the(o.name)}? Orders you staged but have not transmitted are removed by TWS: transmit or cancel them first.`)) run("/api/twin/move", undefined, `Asked. ${The(o.name)} starts the hub in about a minute, and this page then says so.`); };
  return (
    <>
      {d.warn && <Banner tone="r" title={d.warn}>The hub here keeps working. {o ? The(o.name) : "The other computer"} would start with the last copy that went out.</Banner>}
      {d.sending === false && <Banner tone="a" title="New orders wait until GitHub says that this computer still has the hub">The other computer may have started its hub meanwhile. Orders already in TWS stay there. If the other one is off, Stage has a button to send from here.</Banner>}
      {left && <Banner tone="a" title={`${left.on ? The(left.on) : "The other computer"} went off before it had sent everything`}>
        {Object.entries(left.his as Record<string, number>).map(([k, n]) => `${k} (${n})`).join(", ")}. That is kept there in data/left-behind/{left.file}. Check here whether something is missing and type it again.{" "}
        <button className="btn" onClick={() => run("/api/twin/left-seen", { at: left.at })}>I've checked</button></Banner>}
      {d.lost_keys?.length > 0 && <Banner tone="a" title={`Not saved on this computer: ${(d.lost_keys as string[]).join(", ")}`}>Enter {d.lost_keys.length === 1 ? "it" : "them"} again under System.</Banner>}
      <Panel title="Where the hub runs" info="One computer at a time, so your orders and plans can never be in two places. When the hub's computer is silent for a while the other one takes over by itself: 4 minutes when that is the PC, half an hour when it is the Mac, so a bad connection on the road does not take the hub away from you."
        right={o && <button className="btn" disabled={busy || d.closing || !o.on} title={o.on ? undefined : `${The(o.name)} is off`} onClick={move}>Move it to {the(o.name)}</button>}>
        <div className="twin">
          <Box name={d.name} hub tone="g" word="runs the hub" rows={[["Copy sent", sent ? timeET(sent, true) : null, d.error ?? "the first copy is on its way"], ["Here since", d.took ? timeET(d.took, true) : "the two were linked"], ["Came from", d.from ?? "nowhere, it started here"]]} />
          <div className={`twin-line ${d.warn || d.error ? "bad" : o?.on ? "ok" : ""}`} aria-hidden="true"><span>{d.error ? "copy not sent" : !o ? "no copy there yet" : o.on ? "copy" : "copy waits on GitHub"}</span></div>
          <Box name={o?.name ?? "The other computer"} tone={st.tone} word={st.word} rows={[["Seen", o ? ago(o.seen_s) : null, "run the join command there (docs/MAC.md)"], ["Has the copy of", o?.have ? timeET(o.have, true) : null, "no copy yet"],
            ["Has the stock scan of", o?.ideas ? `${timeET(iso(o.ideas)!, true)}${o.ideas_behind ? ", a newer one is on its way" : ""}` : null, o?.ideas_behind ? "on its way" : "no scan has gone there yet"],
            ["Version", o ? (o.same_version ? "the same as here" : "another one, it follows by itself") : null, "not linked yet"]]} />
        </div>
        {o?.problem && <p className="note">{The(o.name)} says: {o.problem}</p>}
        {d.error && <p className="note">GitHub: {d.error}. It is tried again every few seconds.</p>}
        {msg && <p className="note" role="status">{msg}</p>}
      </Panel>
      <div className="grid2">
        <Panel title="When this one goes off">
          <ul className="note twin-list"><li>{o ? The(o.name) : "The other computer"} takes over by itself after about {d.after} minutes, if it is on and has internet. Moving it yourself is faster and loses nothing.</li>
            <li>What you typed goes out within about 15 seconds, everything else within 5 minutes. A sudden power cut can leave those last moments on this computer: they are kept, and the hub tells you.</li></ul>
        </Panel>
        <Panel title="After a move" right={<button className="btn" disabled={busy} onClick={() => run("/api/twin/send", undefined, "Sent.")}>Send a copy now</button>}>
          <ul className="note twin-list"><li>TWS removes orders that were staged but not transmitted. A ticket that was on its way is marked failed: look in TWS before you send it again.</li>
            <li>The last stock scan goes along when it is there already (see above). If not, Find ideas has to run once.</li></ul>
        </Panel>
      </div>
    </>
  );
}
