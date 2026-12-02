import { useState } from "react";
import { Chart } from "../ui/Chart";
import { Banner, Column, FreshChip, Panel, Pill, RuleId, SubTabs, Table, Tag, Tile, TwsText, V } from "../ui/components";
import { day, greek, money, pct, pnl, signClass, timeET } from "../ui/fmt";
import { useHub } from "../shell/context";

// #kit: every shared component with SAMPLE numbers, for style review. Not a real screen.
type Row = { sym: string; what: string; dte: number; pnl: number | null; delta: number | null };
const ROWS: Row[] = [
  { sym: "SPX", what: "A14 put BWB 5850/5800/5700", dte: 21, pnl: 412, delta: -3.2 },
  { sym: "RUT", what: "Calendar 2250P Jan/Feb", dte: 37, pnl: -188, delta: 1.4 },
  { sym: "IWM", what: "Diagonal (no Greeks yet)", dte: 64, pnl: null, delta: null },
];

export default function Kit() {
  const { openDrawer } = useHub();
  const [sub, setSub] = useState<"a" | "b">("a");
  const cols: Column<Row>[] = [
    { key: "sym", label: "Ticker", render: (r) => <b>{r.sym}</b> },
    { key: "what", label: "Trade", render: (r) => <>{r.what}<RuleId id="A14-3" /></> },
    { key: "dte", label: "DTE", align: "r", render: (r) => <span className="num">{r.dte}</span> },
    { key: "d", label: "Δ", align: "r", render: (r) => <V v={greek(r.delta)} why="TWS has no Greeks for this leg" /> },
    { key: "pnl", label: "P&L", align: "r", render: (r) => <V v={pnl(r.pnl)} why="no close price" className={signClass(r.pnl)} /> },
  ];
  return (
    <>
      <Panel title="UI kit (sample data)" info="Shared components from frontend/src/ui. Reviewers compare new screens against this page and docs/design/MOCK_DESK_FINAL.html.">
        <SubTabs items={[{ id: "a", label: "Tiles & table" }, { id: "b", label: "Chart", badge: 2 }]} value={sub} onChange={setSub} />
      </Panel>
      {sub === "a" ? (
        <>
          <div className="tiles">
            <Tile label="Open risk · % NAV" info="Worst case of open trades vs your limit" value={pct(6.8)} sub="limit 10% · 3.2% free" meter={{ fill: 0.68, tone: "a", limit: 1 }} />
            <Tile label="Today's P&L" value={pnl(1284)} valueClass="up" sub={<>IBKR check {pnl(1262)} · <span className="up">Δ $22 ok</span></>} />
            <Tile label="Margin headroom" value={money(48210)} sub="of $112,400" />
            <Tile label="Net Δ" value={greek(null)} why="Greeks not loaded" sub="missing is shown as missing" />
            <Tile label="Regime" value="Risk-on" sub={<><Tag kind="validated" /> <Tag kind="heuristic" /> <Tag kind="model" /> <Tag kind="live" /></>} />
            <Tile label="Reconciliation" value="Matched" sub={<><Pill tone="g">OK</Pill> <Pill tone="a">stale</Pill> <Pill tone="r">breach</Pill> <Pill tone="b">info</Pill> <Pill tone="n">n/a</Pill></>} />
          </div>
          <Banner tone="r" title="2 unsettled expiries in ONE">ONE's realised P&L for these trades is wrong until you settle them.</Banner>
          <Banner tone="g" title="All matched" />
          <Panel title="Do today" right={<FreshChip f={{ label: "IBKR", state: "stale", age_min: 7, error: null, last_ok: "14:02 ET" }} />} link={{ label: "All actions →", onClick: () => {} }}>
            <Table columns={cols} rows={ROWS} rowKey={(r) => r.sym} onRowClick={(r) => openDrawer({
              title: r.sym, sub: `${r.what} · expires ${day("2026-12-23")}`,
              body: <><p className="muted">Decision time {timeET("2026-12-02T19:30:00Z", true)}</p><TwsText text={"SELL 1 SPX BWB LMT 4.10 GTC\nALERT SPX <= 5880"} /></>,
            })} />
          </Panel>
        </>
      ) : (
        <Panel title="Equity curve (sample)">
          <Chart style={{ height: 220 }} option={{ xAxis: { type: "category", data: ["Mon", "Tue", "Wed", "Thu", "Fri"] }, yAxis: { type: "value" }, tooltip: { trigger: "axis" }, series: [{ type: "line", data: [100, 104, 103, 109, 112], areaStyle: { opacity: 0.08 } }] }} />
        </Panel>
      )}
    </>
  );
}
