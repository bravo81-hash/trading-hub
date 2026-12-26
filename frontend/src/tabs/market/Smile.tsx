// Market › Volatility › By strike & skew (E7): today against the recorded days. Describes only; no gate or size reads it.
import { useState } from "react";
import { Info, Missing, Panel, SubTabs, Tag } from "../../ui/components";
import { FitChart } from "../../ui/fit";
import { day, num, timeET } from "../../ui/fmt";
import { MEASURES, type Key, type Smile as Data, histOption, reading, strikeOption } from "../../ui/smile";
import { tok, useGet } from "./data";

export function Smile() {
  const [sym, setSym] = useState<"SPX" | "RUT">("SPX"), [tenor, setTenor] = useState("45"), [k, setK] = useState<Key>("skew");
  const q = useGet(`/api/market/smile?symbol=${sym}&tenor=${tenor}`), d = q.data as Data | null;
  const pick = <span style={{ display: "flex", gap: 8 }}>
    <SubTabs items={[{ id: "SPX", label: "SPX" }, { id: "RUT", label: "RUT" }]} value={sym} onChange={setSym} />
    <SubTabs items={["14", "30", "45", "60", "90"].map((t) => ({ id: t, label: `${t}d` }))} value={tenor} onChange={setTenor} />
  </span>;
  if (!d || d.why || !d.today) return <Panel title="Volatility by strike" right={pick}><p className="muted">{q.err || d?.why ? <><Missing why={q.err ?? d?.why ?? ""} /> {q.err ?? d?.why}</> : "Loading…"}</p></Panel>;
  const m = MEASURES.find((x) => x.key === k)!, say = reading(d.read[k], k), rings = d.hist.filter((h) => h.off).length;
  return (
    <div className="smile">
      <Panel title={`${sym} volatility by strike · ${tenor} days to expiry`} right={pick}
        info="Each line is one day's option quotes, in volatility points, at the same time to expiry and with strikes as a % of the forward price, so days compare. Shaded: where eight in ten recorded days fell.">
        <FitChart height={380} min={200} option={strikeOption(d, tok)} />
        <div className="note">Latest quotes {timeET(d.taken, true)} · {d.usual_days} earlier days make the usual range{d.past.filter((p) => !p.iv).map((p) => ` · ${p.label.toLowerCase()} (${day(p.date)}) not recorded`).join("")}
          {d.late.length > 0 && ` · ${d.late.map((x) => day(x)).join(", ")} left out: taken hours after the close`}</div>
      </Panel>
      <Panel title="Against the recorded days" right={<Tag kind="heuristic" />}
        info="Describes what options cost now. It isn't a signal: nine readings like these were tested on the index trades and none added anything steady to them, so no gate or size uses these.">
        <div className="smile-pick">
          {MEASURES.map((x) => { const r = d.read[x.key], s = reading(r, x.key); return (
            <button key={x.key} className={k === x.key ? "sel" : ""} aria-pressed={k === x.key} onClick={() => setK(x.key)} title={x.what}>
              <span>{x.label}</span><b className={`num ${s.far ? "wa" : ""}`}>{num(r?.now, 1) ?? "—"}</b><small>{r?.usual == null ? "usual not known" : `usual ${num(r.usual, 1)}`}</small>
            </button>); })}
        </div>
        <p className="smile-say"><b>{m.label}.</b> {say.text} <Info text={m.what} /></p>
        <FitChart height={260} min={130} option={histOption(d, k, tok)} />
        <div className="note">{d.days} recorded days{d.imported ? `, ${d.imported} of them from the old options-desk app` : ""}{rings ? " · ring: taken hours from the close, not counted as usual" : ""}</div>
      </Panel>
    </div>
  );
}
