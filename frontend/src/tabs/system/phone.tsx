// System → Phone: set up the phone companion (private GitHub repo + token), pair the phone by QR code, see the sync
// state and the notes written on the phone. The token and the key never show here except inside the QR code.
import qrcode from "qrcode-generator";
import { useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Missing, Panel, Pill, Table, Tile } from "../../ui/components";
import { timeET } from "../../ui/fmt";
import { useGet, type J } from "../market/data";

function Qr({ text }: { text: string }) {
  const svg = useMemo(() => {
    const q = qrcode(0, "L");
    q.addData(text);
    q.make();
    return q.createSvgTag({ cellSize: 4, margin: 4, scalable: true });
  }, [text]);
  return <div style={{ width: 280, maxWidth: "100%", background: "#fff", borderRadius: 8, padding: 6 }} dangerouslySetInnerHTML={{ __html: svg }} />;
}

export function PhoneSync() {
  const [gen, setGen] = useState(0);
  const s = useGet("/api/phone/status", gen);
  const inbox = useGet("/api/phone/inbox", gen);
  const [repo, setRepo] = useState("");
  const [token, setToken] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [link, setLink] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const d = s.data, c = d?.config, sy = d?.sync;
  const run = (p: Promise<unknown>, ok?: string) => { setBusy(true); p.then((r: J) => { setMsg(ok ?? (r?.error || (r?.pushed ? `Sent (${Math.round((r.bytes ?? 0) / 1024)} kB)` : r?.why) || "Done")); })
    .catch((e) => setMsg(e.message)).finally(() => { setBusy(false); setGen((g) => g + 1); }); };
  const save = () => run(postJSON<J>("/api/phone/setup", { repo: repo || c?.repo, token: token || undefined }).then((r) => {
    setToken("");
    const where = r?.token_in === "file" ? "data/phone_secrets.json (no OS keyring found)" : r?.token_in === "keyring" ? "the OS keyring" : null;
    return { why: where ? `Saved. The token is in ${where}.` : "Saved." };
  }));
  return (
    <>
      <Banner tone="b" title="Phone companion">The hub sends an encrypted copy of what it shows (book, plans, risk graphs, market, journal) to a private GitHub repository every few minutes. The phone app reads it when this PC is off, and its notes come back here. The phone can never trade or change anything on the hub.</Banner>
      <div className="tiles">
        <Tile label="Sync" value={d ? (d.ready ? (c.enabled ? "On" : "Off") : "Not set up") : null} why={s.err ?? "loading"} valueClass={d?.ready && c?.enabled ? "up" : ""} sub={c?.repo || "no repository"} />
        <Tile label="Last sent" value={sy?.last_push ? timeET(sy.last_push, true) : d ? "never" : null} why="loading" sub={sy?.bytes ? `${Math.round(sy.bytes / 1024)} kB encrypted · every ${c?.every_min} min` : undefined} />
        <Tile label="Last error" value={d ? (sy?.last_error ? "Yes" : "None") : null} why="loading" valueClass={sy?.last_error ? "dn" : "up"} sub={sy?.last_error ?? undefined} />
        <Tile label="Notes from the phone" value={d ? String(d.open_notes) : null} why="loading" sub="open (not marked done)" />
      </div>
      <div className="grid2">
        <Panel title="Set up" info="One time. Make the repository private: the hub refuses to send to a public one.">
          <ol className="note" style={{ paddingLeft: 18, display: "grid", gap: 4 }}>{(d?.how ?? []).map((h: string) => <li key={h}>{h}</li>)}</ol>
          <div style={{ display: "grid", gap: 6, marginTop: 10, maxWidth: 460 }}>
            <input className="input" placeholder={c?.repo || "owner/hub-phone-sync"} value={repo} onChange={(e) => setRepo(e.target.value.trim())} />
            <input className="input" type="password" autoComplete="off" placeholder={d?.config?.token ? "Token saved (paste a new one to replace it)" : "Fine-grained token (github_pat_…)"} value={token} onChange={(e) => setToken(e.target.value.trim())} />
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button className="btn" disabled={busy || (!repo && !token)} onClick={save}>Save</button>
              <button className="btn" disabled={busy || !d?.ready} onClick={() => run(postJSON("/api/phone/sync"))}>Sync now</button>
              <button className="btn" disabled={busy || !d?.ready} onClick={() => postJSON<J>("/api/phone/pair").then((r) => setLink(r.url)).catch((e) => setMsg(e.message))}>Pair phone</button>
            </div>
            {msg && <div className="note">{msg}</div>}
          </div>
        </Panel>
        <Panel title="Pair the phone" info="Scan with the phone camera. The code holds the repository, token and key in the link's #part, which the browser never sends anywhere. Then use the browser menu: Add to home screen.">
          {link ? (
            <div style={{ display: "flex", gap: 12, alignItems: "flex-start", flexWrap: "wrap" }}>
              <Qr text={link} />
              <div className="note" style={{ maxWidth: 260 }}>
                <p>Open the camera on the phone and point it at the code. The app opens already paired.</p>
                <p style={{ marginTop: 6 }}>Anyone who sees this code can read your phone copy: close it when done.</p>
                <button className="btn" style={{ marginTop: 8 }} onClick={() => setLink(null)}>Hide code</button>
                <button className="btn" style={{ marginTop: 8, marginLeft: 6 }} onClick={() => { if (confirm("Make a new key? The phone must be paired again.")) { run(postJSON("/api/phone/rotate-key"), "New key made: pair the phone again."); setLink(null); } }}>New key</button>
              </div>
            </div>
          ) : <Missing why={d?.ready ? "Press Pair phone to show the code" : "Set up first"} />}
        </Panel>
      </div>
      <Panel title="Notes from the phone" info="Written on the phone while this PC was off. Mark them done once handled.">
        <Table rows={inbox.data?.notes} rowKey={(n: J) => n.id} missingWhy={inbox.err ?? "loading"} empty="No notes yet." columns={[
          { key: "k", label: "", render: (n: J) => <Pill tone={n.done_at ? "n" : n.kind === "flag" ? "a" : "b"}>{n.kind}</Pill> },
          { key: "r", label: "About", render: (n: J) => <b>{n.ref ?? "—"}</b> },
          { key: "t", label: "Note", render: (n: J) => <span>{n.text || "—"}{n.tag ? <span className="muted"> · {n.tag}</span> : null}</span> },
          { key: "w", label: "Written", render: (n: J) => <span className="note">{n.created ? timeET(n.created, true) : "—"}</span> },
          { key: "d", label: "", render: (n: J) => <button className="btn" onClick={() => run(postJSON(`/api/phone/inbox/${encodeURIComponent(n.id)}`, { done: !n.done_at }), n.done_at ? "Reopened" : "Marked done")}>{n.done_at ? "Reopen" : "Done"}</button> }]} />
      </Panel>
    </>
  );
}
