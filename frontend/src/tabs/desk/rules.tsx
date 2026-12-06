// Session → Brief → Rules: H2 rule book (every rule with what, why and who set it, numbers read from the code) and H5 PV's rules,
// setups and ITM diagonal plan. Limits are changed in Risk & P&L → Limits; this page only reads them.
import { useState } from "react";
import { go } from "../../ui/route";
import { Banner, Missing, Panel, Pill, SubTabs, Table, Tag, Tile } from "../../ui/components";
import { J, useGet } from "../market/data";

export function Rules() {
  const r = useGet("/api/desk/rules");
  const [q, setQ] = useState("");
  const [part, setPart] = useState<"book" | "stocks" | "exits" | "macro">("book");
  if (!r.data) return <Panel title="Rules"><Missing why={r.err ?? "loading"} /></Panel>;
  const s = q.trim().toLowerCase();
  const hit = (x: J) => !s || [x.name, x.rule, x.what, x.why, x.who].join(" ").toLowerCase().includes(s);
  const pv = r.data.stocks;
  return (
    <>
      <Panel title="Rule book" right={<input className="input" placeholder="Search rules…" value={q} onChange={(e) => setQ(e.target.value)} />}
        link={{ label: "Change your limits →", onClick: () => go("risk", "limits") }}>
        <SubTabs items={[{ id: "book", label: "Options desk (A14, F49, limits)" }, { id: "stocks", label: "Stocks (PV)" }, { id: "exits", label: "Stock exits" }, { id: "macro", label: "Macro & commodities" }]} value={part} onChange={setPart} />
      </Panel>
      {part === "book" && (r.data.sections as J[]).map((sec) => {
        const rows = (sec.rules as J[]).filter(hit);
        return rows.length ? <Panel key={sec.title} title={sec.title} info={sec.note || undefined}><Cards rows={rows} /></Panel> : null;
      })}
      {part === "exits" && (pv.error ? <Banner tone="a" title={pv.error} /> : (
        <Panel title="Stock and ETF exits" info="The plan on every long scanner pass and the status of every held stock. Advice only: the hub never places an exit." right={<span className="note">Labels say tested or judgement</span>}>
          <Cards rows={((pv.exits ?? []) as J[]).filter(hit)} />
        </Panel>))}
      {part === "macro" && (pv.error ? <Banner tone="a" title={pv.error} /> : (
        <Panel title="Macro, commodities and the support pullback" info="Weekly rules for commodity, Treasury, currency and EM ETFs, and how the drivers are used. Advice only." right={<span className="note">Labels say tested or judgement</span>}>
          <Cards rows={((pv.macro ?? []) as J[]).filter(hit)} />
        </Panel>))}
      {part === "stocks" && (pv.error ? <Banner tone="a" title={pv.error} /> : (
        <>
          <Panel title="Rules">
            <Table rows={(pv.rules as J[]).filter((x) => !s || `${x.rule} ${x.detail}`.toLowerCase().includes(s))} rowKey={(x) => x.code} columns={[
              { key: "c", label: "Code", render: (x) => <Pill tone="n">{x.code}</Pill> },
              { key: "r", label: "Rule", render: (x) => <b>{x.rule}</b> },
              { key: "d", label: "Detail", render: (x) => <span className="note">{x.detail}</span> }]} />
          </Panel>
          <Panel title="Setups">
            <Table rows={pv.setups} rowKey={(x: J) => x.setup} columns={[
              { key: "k", label: "Kind", render: (x: J) => <Pill tone={x.kind.startsWith("Long") ? "g" : x.kind.startsWith("No") ? "r" : "a"}>{x.kind}</Pill> },
              { key: "s", label: "Setup", render: (x: J) => <b>{x.setup}</b> },
              { key: "t", label: "Trigger", render: (x: J) => <span className="note">{x.trigger}</span> }]} />
          </Panel>
          <Panel title="ITM diagonal trade plan" right={<><Tag kind="model" /> <Pill tone="b">income tool</Pill></>} info={pv.itm_diag.validated}>
            <div className="tiles">{(pv.itm_diag.tiles as J[]).map((t) => <Tile key={t.label} label={t.label} value={t.value} sub={t.sub} info={t.why} />)}</div>
            <Table rows={pv.itm_diag.modes} rowKey={(x: J) => x.mode} columns={[
              { key: "m", label: "Short mode", render: (x: J) => <b>{x.mode}</b> },
              { key: "e", label: "Daily EMA 8 vs 21", render: (x: J) => x.ema },
              { key: "d", label: "Short delta", align: "r", render: (x: J) => <span className="num">{x.delta}</span> }]} />
            <div className="note">Finder checklist: {(pv.itm_diag.checklist as [string, string][]).map(([a, b]) => <span key={a} title={b}><Pill tone="g">{a}</Pill> </span>)}
              · net Δ ≤ {pv.itm_diag.net_delta_max.toFixed(2)}</div>
            <ul className="note">{(pv.itm_diag.manage as string[]).map((m) => <li key={m}>{m}</li>)}</ul>
          </Panel>
          <div className="note">{pv.survivor_note}</div>
        </>))}
    </>
  );
}

function Cards({ rows }: { rows: J[] }) {
  return (
    <div className="grid2">
      {rows.map((x) => (
        <div key={x.name} className="card">
          <b>{x.name}</b>
          <p>{x.rule}</p>
          <p className="note">{x.what}</p>
          <p className="note"><i>Why:</i> {x.why}</p>
          <div className="note"><Pill tone="n">{x.who}</Pill> {x.where && <span className="muted">{x.where}</span>}</div>
        </div>))}
    </div>
  );
}
