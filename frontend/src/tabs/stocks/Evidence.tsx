// G3: walk-forward evidence per pattern x size. Validated numbers only, with the survivor-bias caveat in an expander.
import { Panel, Tag, Column, Table, V } from "../../ui/components";
import { num, pct, signClass } from "../../ui/fmt";
import { Fresh, ok, useGet } from "./data";
import { Err } from "./parts";
import type { Evidence, EvidenceRow } from "./types";

const SIZES = ["small", "mid", "large", "all"] as const;
const edge = (v: unknown) => (ok(v) ? v : null);

export function EvidenceView({ bump }: { bump: unknown }) {
  const { data, err } = useGet<Evidence>("/api/stocks/evidence", bump);
  const cols: Column<EvidenceRow>[] = [
    { key: "p", label: "Pattern", render: (r) => <>{String(r.Pattern)}<span className="rule">{String(r.Code)}</span></> },
    { key: "k", label: "Kind", render: (r) => <span className="muted">{String(r.Kind)}</span> },
    ...SIZES.flatMap((s) => [
      { key: `${s}n`, label: `${s} n`, align: "r" as const, render: (r: EvidenceRow) => <V v={num(edge(r[`${s} n`]), 0)} why="no past calls" /> },
      { key: `${s}e`, label: `${s} edge`, align: "r" as const, title: "Average 20-day return after the call", render: (r: EvidenceRow) => <V v={pct(edge(r[`${s} edge`]), true, 2)} why="no past calls for this size" className={signClass(edge(r[`${s} edge`]))} /> },
    ]),
  ];
  return (
    <>
      <Err e={err} title="Evidence not loaded" />
      <Panel title="Walk-forward evidence" info="How past calls of each pattern did over the next 20 trading days, split by company size. Survivor-biased, close-to-close, before costs: a guide to which rules held up, not a forecast."
        right={<span style={{ display: "flex", gap: 6, alignItems: "center" }}><Tag kind="validated" /><Fresh src="stocks_bars" label="Bars" /></span>}>
        <div className="note" style={{ marginBottom: 6 }}>{data?.label} · {data?.n_tickers} tickers · generated {data?.generated}</div>
        <Table columns={cols} rows={data?.status === "ok" ? data.rows : null} rowKey={(r) => String(r.Code)} missingWhy={err ?? "no evidence generated yet"} />
        {data?.caveat && <details style={{ marginTop: 8 }}><summary className="muted" style={{ cursor: "pointer", fontSize: 12 }}>Read before trusting these numbers</summary><div className="muted" style={{ marginTop: 4, fontSize: 12 }}>{data.caveat}</div></details>}
      </Panel>
    </>
  );
}
