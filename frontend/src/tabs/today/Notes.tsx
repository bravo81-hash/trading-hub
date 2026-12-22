// Today › phone notes: what he wrote on the phone that doesn't belong to a trade on the list (those show on the trade).
import { useState } from "react";
import { postJSON } from "../../ui/api";
import { Pill, Table } from "../../ui/components";
import { timeET } from "../../ui/fmt";
import type { J } from "../market/data";
import { Foot, useToday, type Q } from "./ctx";

export function Notes({ q, shown }: { q: Q; shown: string[] }) {
  const { changed } = useToday();
  const [err, setErr] = useState<string | null>(null);
  const on = new Set(shown);
  const rows = q.data ? ((q.data.notes ?? []) as J[]).filter((n) => !n.done_at && !(n.kind === "flag" && on.has(n.ref))) : null;
  const done = (n: J) => postJSON(`/api/phone/inbox/${encodeURIComponent(n.id)}`, { done: true }).then(() => { setErr(null); changed(); }).catch((e) => setErr(e.message));
  return (
    <div className="td-body" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}>
      <div className="panel" style={{ minHeight: 0, overflow: "auto" }}>
        <div className="ph"><h3>From your phone</h3><span className="note">All notes, also the old ones: System › Phone</span></div>
        {err && <p className="dn">{err}</p>}
        <Table rows={rows} rowKey={(n: J) => n.id} missingWhy={q.err ?? "loading"} empty="No open notes." columns={[
          { key: "k", label: "", render: (n: J) => <Pill tone={n.kind === "flag" ? "a" : "b"}>{n.kind}</Pill> },
          { key: "r", label: "About", render: (n: J) => <b>{n.ref ?? "—"}</b> },
          { key: "t", label: "Note", render: (n: J) => <span>{n.text || "—"}{n.tag ? <span className="muted"> · {n.tag}</span> : null}</span> },
          { key: "w", label: "Written", render: (n: J) => <span className="note">{n.created ? timeET(n.created, true) : "—"}</span> },
          { key: "d", label: "", render: (n: J) => <button className="btn" onClick={() => done(n)}>Done</button> }]} />
      </div>
      <Foot />
    </div>
  );
}
