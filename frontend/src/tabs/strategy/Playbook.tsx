// Strategy playbooks (12 Dec 2026, Bhavik: text only). The hub's own rule next to an outside teacher's playbook, from
// backend desk/playbooks.yaml. Where they differ the hub rule is the rule; the playbook reads "reference, not tested".
// Nothing here feeds a verdict, a size or a check. Shown on Ideas › Strategies and a Stocks structure's card.
import { Fragment, useEffect, useState } from "react";
import { Missing, Pill, Tag, type Tone } from "../../ui/components";
import { useGet } from "../stocks/data";

type Where = "index" | "stocks" | "held";
type Text = { entry?: string; target?: string; defense?: string; best_time?: string; worst_time?: string };
export type Playbook = {
  id: string; name: string; where: Partial<Record<Where, string[]>>; verdict: "agrees" | "differs" | "own"; verdict_label: string;
  hub_rule: Text & { status: "tested" | "judgement" | "own"; basis: string }; playbook: Text & { source: string }; differences: string[];
};

/** The playbooks shown on one screen: `where` the screen, `scope` a rule-card id or structure key (all of `where` when absent). */
export function usePlaybooks(where: Where, scope?: string | null) {
  const g = useGet<{ status: string; rows: Playbook[] }>("/api/desk/playbooks");
  const rows = (g.data?.rows ?? []).filter((r) => (r.where[where] ?? []).length > 0 && (!scope || (r.where[where] ?? []).includes(scope)));
  return { rows, loaded: !!g.data, err: g.err };
}

const VT: Record<Playbook["verdict"], Tone> = { agrees: "g", differs: "a", own: "n" };
const LINES: [keyof Text, string][] = [["entry", "Entry"], ["target", "Profit target"], ["defense", "Defense / stop"], ["best_time", "Best time"], ["worst_time", "Worst time"]];

function Lines({ t }: { t: Text }) {
  return (
    <dl style={{ display: "grid", gridTemplateColumns: "92px minmax(0, 1fr)", gap: "3px 8px", margin: 0, fontSize: 12 }}>
      {LINES.filter(([k]) => t[k]).map(([k, label]) => <Fragment key={k}><dt className="muted">{label}</dt><dd style={{ margin: 0, overflowWrap: "anywhere" }}>{t[k]}</dd></Fragment>)}
    </dl>
  );
}

/** What the two disagree on, or a note about them. */
export function Differences({ p }: { p: Playbook }) {
  if (!p.differences.length) return null;
  return (
    <div className="card" style={{ fontSize: 12 }}>
      <b>{p.verdict === "differs" ? "Where they differ (the hub rule wins)" : "Notes"}</b>
      <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>{p.differences.map((d) => <li key={d}>{d}</li>)}</ul>
    </div>
  );
}

/** One playbook: hub rule (left, the rule) and the outside playbook (right, reference). */
export function PlaybookCard({ p, bare }: { p: Playbook; bare?: boolean }) {
  const h = p.hub_rule;
  return (
    <div style={{ display: "grid", gap: 8 }}>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: 10 }}>
        <div className="card" style={{ display: "grid", gap: 6, alignContent: "start" }}>
          <div style={{ display: "flex", gap: 6, alignItems: "center" }}><b>Hub rule</b><Pill tone="b">the rule</Pill>
            {h.status === "tested" ? <Tag kind="validated" /> : <Tag kind="heuristic" />}</div>
          <div className="note">{h.basis}</div>
          <Lines t={h} />
        </div>
        <div className="card" style={{ display: "grid", gap: 6, alignContent: "start" }}>
          <div style={{ display: "flex", gap: 6, alignItems: "center" }}><b>Playbook</b><Pill tone={VT[p.verdict]}>{p.verdict_label}</Pill></div>
          <div className="note">{p.playbook.source}</div>
          {p.verdict === "own" ? <div className="muted" style={{ fontSize: 12 }}>No outside playbook: the hub rule on the left is the whole card.</div> : <Lines t={p.playbook} />}
        </div>
      </div>
      {!bare && <Differences p={p} />}
      <div className="note">Reference text only: it changes no verdict, size or check. Edit it in backend/trading_hub/desk/playbooks.yaml.</div>
    </div>
  );
}

/** Playbooks for a screen, with chips when there is more than one. */
export function PlaybookView({ where, scope }: { where: Where; scope?: string | null }) {
  const { rows, loaded, err } = usePlaybooks(where, scope);
  const [id, setId] = useState<string | null>(null);
  useEffect(() => setId(null), [where, scope]);
  if (!loaded) return <p className="muted">{err ? <><Missing why={err} /> {err}</> : "Loading…"}</p>;
  if (!rows.length) return <p className="muted">No playbook for this strategy yet.</p>;
  const p = rows.find((r) => r.id === id) ?? rows[0];
  return (
    <div style={{ display: "grid", gap: 8 }}>
      {rows.length > 1 && <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>{rows.map((r) => (
        <button key={r.id} className={`chip ${r.id === p.id ? "on" : ""}`} style={{ borderColor: r.id === p.id ? "var(--blue)" : undefined }} onClick={() => setId(r.id)}>{r.name}</button>
      ))}</div>}
      <PlaybookCard p={p} />
    </div>
  );
}
