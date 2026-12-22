// System → Settings (N9, G15): the behaviour switches, written to settings.ui.yaml. Account IDs and secrets are not here.
import { useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Missing, Panel, Pill } from "../../ui/components";
import { useGet, type J } from "../market/data";

export function Settings() {
  const [gen, setGen] = useState(0);
  const s = useGet("/api/system/settings", gen);
  const [edit, setEdit] = useState<Record<string, unknown>>({});
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  if (!s.data) return <Panel title="Settings"><Missing why={s.err ?? "loading"} /></Panel>;
  const fields = s.data.fields as J[];
  const groups = [...new Set(fields.map((f) => f.group))];
  const val = (f: J) => (f.key in edit ? edit[f.key] : f.value);
  const set = (k: string, v: unknown) => { setEdit((e) => ({ ...e, [k]: v })); setSaved(false); };
  const save = () => postJSON<J>("/api/system/settings", edit).then(() => { setEdit({}); setErr(null); setSaved(true); setGen((g) => g + 1); })
    .catch((e) => setErr(e.message));
  const n = Object.keys(edit).length;
  return (
    <>
      <div className="panel" style={{ display: "flex", gap: 10, alignItems: "center", padding: "6px 12px" }}>
        <span className="note" style={{ flex: 1 }}>{s.data.note} TWS settings take effect on restart; the rest at once.</span>
        {saved && <span className="up">Saved ✓</span>}
        {n > 0 && <button className="btn" onClick={() => setEdit({})}>Discard</button>}
        <button className={`btn ${n ? "primary" : ""}`} onClick={save} disabled={!n}>{n ? `Save ${n} change${n > 1 ? "s" : ""}` : "Nothing to save"}</button>
      </div>
      {err && <Banner tone="r" title="Not saved">{err}</Banner>}
      <div className="set-cols">
        {groups.map((g) => (
          <Panel key={g} title={g}>
            {fields.filter((f) => f.group === g).map((f) => (
              <div key={f.key} className="row" style={{ display: "flex", alignItems: "center", gap: 8, padding: "4px 0" }} title={f.why ?? f.key}>
                <span style={{ flex: 1 }}>{f.label} {f.changed_here && <Pill tone="b">set here</Pill>}</span>
                <Input f={f} v={val(f)} on={(v) => set(f.key, v)} />
              </div>))}
          </Panel>))}
      </div>
    </>
  );
}

function Input({ f, v, on }: { f: J; v: unknown; on: (v: unknown) => void }) {
  if (f.type === "bool") return <input type="checkbox" checked={v === true} onChange={(e) => on(e.target.checked)} />;
  if (f.type === "int") return <input className="input" type="number" min={f.min} max={f.max} style={{ width: 80 }} value={v == null ? "" : String(v)}
    onChange={(e) => on(e.target.value === "" ? null : Number(e.target.value))} />;
  if (f.type === "choice" || f.type === "account") return (
    <select className="input" value={v == null ? "" : String(v)} onChange={(e) => on(f.choices.find((c: unknown) => String(c) === e.target.value))}>
      {v == null && <option value="">not set</option>}
      {(f.choices as unknown[]).map((c) => <option key={String(c)} value={String(c)}>{String(c)}</option>)}
    </select>);
  return <input className="input" type={f.type === "repo" ? "text" : "email"} value={v == null ? "" : String(v)} onChange={(e) => on(e.target.value)} placeholder="not set" />;
}
