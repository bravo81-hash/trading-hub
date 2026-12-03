// Learn and Quiz (M2): what each Stocks pattern did historically, and a quiz on past cases.
import { useMemo, useState } from "react";
import { Banner, Panel, Pill, Table, Tag, Tile, Tone } from "../../ui/components";
import { Chart } from "../../ui/Chart";
import { day, num, pct, signClass } from "../../ui/fmt";
import { Explain, Grid, MissingBanner, Obj, SourceChips, tok, useReview } from "./common";

export default function Learn({ demo, setDemo, tick, mode }: { demo: boolean; setDemo: (d: boolean) => void; tick: number; mode: "learn" | "quiz" }) {
  return mode === "learn" ? <Patterns demo={demo} setDemo={setDemo} tick={tick} /> : <Quiz demo={demo} setDemo={setDemo} tick={tick} />;
}

function Patterns({ demo, setDemo, tick }: { demo: boolean; setDemo: (d: boolean) => void; tick: number }) {
  const [pat, setPat] = useState("BRK26");
  const { data: p, err } = useReview<Obj>(`learn?pattern=${pat}`, demo, tick);
  const rows: Obj[] = p?.summary ?? [];
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <SourceChips p={p} label="Learn" />
        {p?.source?.frames && <span className="muted">{p.source.frames}</span>}
        <Tag kind="heuristic" />
      </div>
      <MissingBanner p={p} err={err} demo={demo} onDemo={() => setDemo(true)} />
      {p?.status === "ok" && (
        <>
          <div className="subtabs" role="tablist">
            {Object.entries(p.patterns as Obj).map(([k, label]) => <button key={k} role="tab" aria-selected={k === pat} className={k === pat ? "on" : ""} onClick={() => setPat(k)} title={String(label)}>{k}</button>)}
          </div>
          <Banner tone="b" title={p.label}>{p.explainer}</Banner>
          <div className="tiles">
            <Tile label="Past instances" info="Times the pattern fired in the history scanned, with signals under 10 days apart counted once." value={num(p.instances)} />
            {rows.map((r) => <Tile key={r.horizon} label={`After ${r.horizon}`} info="Average return after the pattern against the average of all days, and the edge between them." value={r.n ? `${pct(r["avg %"], true, 2)}` : null} why="no instances" valueClass={signClass(r["avg %"])} sub={`edge ${pct(r["edge vs base %"], true, 2)} · ${num(r["% higher"], 0)}% higher · n ${r.n}`} />)}
          </div>
          <Grid cols="minmax(0,1.3fr) minmax(0,1fr)">
            <Panel title="What happened next" info="Average return after the pattern against the average of all days (the base rate). 'Higher' is the share of instances that ended up.">
              <Table rowKey={(r: Obj) => r.horizon} rows={rows} columns={[
                { key: "h", label: "Horizon", render: (r: Obj) => r.horizon }, { key: "n", label: "Instances", align: "r", render: (r: Obj) => <span className="num">{r.n}</span> },
                { key: "a", label: "Average", align: "r", render: (r: Obj) => <span className={`num ${signClass(r["avg %"])}`}>{pct(r["avg %"], true, 2)}</span> },
                { key: "b", label: "All days", align: "r", render: (r: Obj) => <span className="num">{pct(r["base avg %"], true, 2)}</span> },
                { key: "e", label: "Edge", align: "r", render: (r: Obj) => <span className={`num ${signClass(r["edge vs base %"])}`}>{pct(r["edge vs base %"], true, 2)}</span> },
                { key: "u", label: "Higher", align: "r", render: (r: Obj) => <span className="num">{num(r["% higher"], 0)}% <span className="dim">vs {num(r["base % higher"], 0)}%</span></span> },
              ]} />
            </Panel>
            <Panel title="Edge vs all days" info="Pattern average minus the all-days average, by horizon.">
              <Chart style={{ height: 180 }} option={{ tooltip: { trigger: "axis" }, grid: { left: 44, right: 12, top: 10, bottom: 24 }, xAxis: { type: "category", data: rows.map((r) => r.horizon) }, yAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
                series: [{ type: "bar", data: rows.map((r) => ({ value: r["edge vs base %"], itemStyle: { color: r["edge vs base %"] >= 0 ? tok("green") : tok("red") } })) }] }} />
            </Panel>
          </Grid>
          <Explain title="How to use this">A pattern is a description of past bars, not a prediction. Read the edge against the all-days row and the number of instances: a handful of cases says almost nothing. These are the same patterns the Stocks scanner flags.</Explain>
        </>
      )}
    </>
  );
}

const ANSWERS: { id: string; tone: Tone; hint: string }[] = [
  { id: "LONG", tone: "g", hint: "A graded long setup fired on this bar" },
  { id: "BEAR WATCH", tone: "r", hint: "Quiet slide or failed light-volume rally: no new longs" },
  { id: "SKIP", tone: "n", hint: "Heavy selling at lows, or a light-volume breakout: don't chase" },
];

function Quiz({ demo, setDemo, tick }: { demo: boolean; setDemo: (d: boolean) => void; tick: number }) {
  const [seed, setSeed] = useState(7);
  const { data: p, err } = useReview<Obj>(`quiz?n=12&seed=${seed}`, demo, tick);
  const cases: Obj[] = useMemo(() => p?.cases ?? [], [p]);
  const [i, setI] = useState(0);
  const [picked, setPicked] = useState<string | null>(null);
  const [score, setScore] = useState({ right: 0, done: 0 });
  const c = cases[i] ?? null;
  const answer = (a: string) => { if (picked || !c) return; setPicked(a); setScore((s) => ({ right: s.right + (a === c.answer ? 1 : 0), done: s.done + 1 })); };
  const next = () => { setPicked(null); if (i + 1 >= cases.length) { setSeed((s) => s + 1); setI(0); } else setI(i + 1); };
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <SourceChips p={p} label="Quiz" />
        {p?.source?.frames && <span className="muted">{p.source.frames}</span>}
        <span className="spacer" />
        <span className="chip" title="Right answers this session">Score {score.right} / {score.done}</span>
      </div>
      <MissingBanner p={p} err={err} demo={demo} onDemo={() => setDemo(true)} />
      {p?.status === "ok" && c && (
        <Grid cols="minmax(0,1.2fr) minmax(0,1fr)">
          <Panel title={`Case ${i + 1} of ${cases.length}`} info="A real past bar from the scanned history. Decide what the Stocks scanner's rules would say, then reveal.">
            <div style={{ display: "grid", gap: 10 }}>
              <div style={{ fontSize: 22, fontWeight: 650 }}>{c.ticker} <span className="muted" style={{ fontSize: 14 }}>on {day(c.date)}</span></div>
              <div className="muted">What would the rules say on this bar?</div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {ANSWERS.map((a) => (
                  <button key={a.id} className="btn" disabled={!!picked} onClick={() => answer(a.id)} title={a.hint}
                    style={picked ? { borderColor: a.id === c.answer ? "var(--green)" : a.id === picked ? "var(--red)" : undefined } : undefined}>{a.id}</button>
                ))}
              </div>
              {picked && (
                <Banner tone={picked === c.answer ? "g" : "r"} title={picked === c.answer ? "Right" : `Not quite: the rules say ${c.answer}`}>
                  <Pill tone="b">{c.code}</Pill> {c.explainer}
                </Banner>
              )}
              {picked && <button className="btn" onClick={next}>{i + 1 >= cases.length ? "New set" : "Next case"}</button>}
            </div>
          </Panel>
          <Panel title="The three answers" info="The v2 scanner rules, in plain English.">
            <Table rowKey={(r) => r.id} rows={ANSWERS} columns={[
              { key: "a", label: "Answer", render: (r) => <Pill tone={r.tone}>{r.id}</Pill> }, { key: "h", label: "When", render: (r) => <span className="muted">{r.hint}</span> },
            ]} />
          </Panel>
        </Grid>
      )}
      {p?.status === "ok" && !c && <Banner tone="n" title="No cases in the scanned history yet" />}
      <Explain title="About the quiz">Cases are balanced across the three answers and de-duplicated. Bar-by-bar replay needs the Stocks tab's price history (C6); until it is merged the quiz runs on demo bars.</Explain>
    </>
  );
}
