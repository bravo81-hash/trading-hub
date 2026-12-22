// C9: capital use. Pace by entry-DTE bucket, the slow list, and splits by account / ticker / strategy / expiry.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { Banner, Column, Missing, Panel, Pill, Table, Tile, V } from "../../../ui/components";
import { day, money, num, pct, pnl, signClass } from "../../../ui/fmt";
import { useHub } from "../../../shell/context";
import { Head, ITabs, State, grid, tok, usePaged } from "./common";
import { Bucket, CapitalResp, SlowRow, Split, acctParam, useIbkrTotals, useRisk } from "./data";

type By = "by_account" | "by_ticker" | "by_strategy" | "by_expiry";
const BY: { id: By; label: string }[] = [{ id: "by_account", label: "Account" }, { id: "by_ticker", label: "Ticker" }, { id: "by_strategy", label: "Strategy" }, { id: "by_expiry", label: "Expiry" }];
const BENCH_WHY = "Benchmark pace comes from closed-trade history in Review (C7), not built yet.";

export default function CapitalView() {
  const { account, refreshTick, openDrawer } = useHub();
  const [by, setBy] = useState<By>("by_strategy");
  const [view, setView] = useState<"pace" | "slow" | "split">("pace");
  const { data, err } = useRisk<CapitalResp>("/api/risk/capital", { account: acctParam(account) }, refreshTick);
  const ok = data?.status === "ok" ? data : null;
  const ib = useIbkrTotals(account, refreshTick);
  const [slow, slowPager] = usePaged(ok?.slow, 12);
  const [split, splitPager] = usePaged(ok?.[by], 12);

  const pie = useMemo<echarts.EChartsOption>(() => {
    if (!ok) return {};
    const rows = ok[by];
    const colors = ["--blue", "--violet", "--teal", "--amber", "--green", "--red"].map(tok);
    return {
      tooltip: { trigger: "item", formatter: (p: unknown) => { const q = p as { name: string; value: number; percent: number }; return `${q.name}: ${money(q.value)} (${pct(q.percent)})`; } },
      series: [{ type: "pie", radius: ["48%", "78%"], center: ["50%", "52%"], label: { color: tok("--muted"), formatter: "{b}" }, itemStyle: { borderColor: tok("--panel"), borderWidth: 2 },
        data: rows.map((r, i) => ({ name: by === "by_expiry" ? day(r.key) ?? r.key : r.key, value: r.margin, itemStyle: { color: colors[i % colors.length] } })) }],
    };
  }, [ok, by]);

  const bucketCols: Column<Bucket>[] = [
    { key: "b", label: "Entry DTE", render: (b) => <b>{b.bucket}</b> },
    { key: "n", label: "Trades", align: "r", render: (b) => b.n },
    { key: "m", label: "Margin", align: "r", render: (b) => money(b.margin) },
    { key: "s", label: "Share", align: "r", render: (b) => pct(100 * b.share) },
    { key: "p", label: "P&L", align: "r", render: (b) => <span className={signClass(b.pnl)}>{pnl(b.pnl)}</span> },
    { key: "r", label: "Return", align: "r", render: (b) => <V v={pct(b.return_pct, true)} why="no margin" className={signClass(b.return_pct)} /> },
    { key: "d", label: "Avg days", align: "r", render: (b) => num(b.avg_days, 0) },
    { key: "so", label: "%/day so far", align: "r", render: (b) => <V v={pct(b.per_day_so_far, true, 2)} why="no days in trade" /> },
    { key: "pn", label: "%/day now (θ)", align: "r", render: (b) => <V v={pct(b.pace_now, true, 2)} why="not priced" /> },
    { key: "bm", label: "Benchmark", align: "r", render: (b) => <Missing why={b.benchmark ? `${BENCH_WHY} (the inputs carry ${pct(b.benchmark.per_day, true, 2)}/day from ${b.benchmark.n} closed trades, not yet checked against Review)` : BENCH_WHY} /> },
  ];
  const slowCols: Column<SlowRow>[] = [
    { key: "n", label: "Trade", render: (r) => <b>{r.name}</b> },
    { key: "a", label: "Acct", render: (r) => r.account },
    { key: "m", label: "Margin", align: "r", render: (r) => money(r.margin) },
    { key: "en", label: "Entry", render: (r) => <V v={day(r.entered)} why="no open date" /> },
    { key: "d", label: "DIT", align: "r", render: (r) => <V v={r.dit_now != null ? String(r.dit_now) : null} why="no open time" /> },
    { key: "p", label: "% margin", align: "r", render: (r) => <V v={pct(r.total_pct, true)} why="no margin" className={signClass(r.total_pct)} /> },
    { key: "pn", label: "%/day now", align: "r", render: (r) => <V v={pct(r.pace_now, true, 2)} why="not priced" /> },
    { key: "g", label: "$/day short of target", align: "r", render: (r) => <V v={money(r.gap_day)} why="not priced" /> },
    { key: "w", label: "Why slow", render: (r) => <>{r.slow_here && <Pill tone="a">pace now</Pill>} {r.slow_so_far && <Pill tone="n">so far</Pill>} {r.overstay && <Pill tone="r">overstay</Pill>}</> },
  ];
  const splitCols: Column<Split>[] = [
    { key: "k", label: BY.find((b) => b.id === by)!.label, render: (r) => <b>{by === "by_expiry" ? day(r.key) ?? r.key : r.key}</b> },
    { key: "n", label: "Trades", align: "r", render: (r) => r.n },
    { key: "m", label: "Margin", align: "r", render: (r) => money(r.margin) },
    { key: "s", label: "Share", align: "r", render: (r) => pct(100 * r.share) },
    { key: "p", label: "P&L", align: "r", render: (r) => <span className={signClass(r.pnl)}>{pnl(r.pnl)}</span> },
    { key: "t", label: "θ / day", align: "r", render: (r) => <span className={signClass(r.theta_day)}>{pnl(r.theta_day)}</span> },
  ];

  return (
    <>
      <Panel title="Capital use" info={ok ? `Pace = theta per day as % of margin. Target ${pct(ok.speed.target, false, 2)}/day, slow below ${pct(ok.speed.slow, false, 2)}/day (${ok.speed.source}).` : undefined}
        right={<><ITabs items={[{ id: "pace", label: "Pace by entry DTE" }, { id: "slow", label: <>Slow list{ok && ok.slow.length > 0 && <> <Pill tone="a">{ok.slow.length}</Pill></>}</> }, { id: "split", label: "Margin split" }]} value={view} onChange={setView} /><span style={{ marginLeft: "auto" }}><Head m={data} /></span></>}>
        <State m={data} err={err} />
        {ok && ok.partial_marks.length > 0 && <Banner tone="a" title={`Partial marks: ${ok.partial_marks.length} trade${ok.partial_marks.length > 1 ? "s have" : " has"} legs with no price, counted as nothing in these P&L totals`}>{ok.partial_marks.join(" · ")}</Banner>}
        {ok && (ok.skipped?.length ?? 0) > 0 && <Banner tone="a" title={`Partial: ${ok.skipped!.length} trade${ok.skipped!.length > 1 ? "s" : ""} not priced and left out of these totals`}>{ok.skipped!.join(" · ")}</Banner>}
        {ok && (
          <div className="tiles">
            <Tile label="Margin in use" value={money(ok.margin)} />
            <Tile label="Book pace" value={pct(ok.book_pace, false, 2)} why="no trade has a pace and a margin" sub={ok.pace_missing.length ? `θ / margin per day · partial: ${ok.pace_missing.length} without a margin or pace` : "θ / margin per day"} valueClass={ok.book_pace == null ? "" : ok.book_pace < ok.speed.slow ? "dn" : ok.book_pace >= ok.speed.target ? "up" : ""} />
            <Tile label="Theta / day (model)" info="The hub's own model, because pace is worked out trade by trade. IBKR's total for the same account is underneath; the other tabs show IBKR's." value={pnl(ok.theta_day)} valueClass={signClass(ok.theta_day)} sub={ib.t?.theta != null ? `IBKR says ${pnl(ib.t.theta)}` : `IBKR: ${ib.why}`} />
            <Tile label="Slow margin" value={money(ok.slow_margin)} sub={`${ok.slow_n} trades · ${pct(100 * ok.slow_share)} of margin`} meter={{ fill: ok.slow_share, tone: ok.slow_share > 0.3 ? "a" : "g" }} />
            <Tile label="$/day short of target" value={money(ok.gap_day)} sub="on the slow trades" />
          </div>
        )}
      </Panel>
      {ok && view === "pace" && (
        <Panel title="Pace by entry DTE">
          <Table columns={bucketCols} rows={ok.buckets} rowKey={(b) => b.bucket} />
        </Panel>
      )}
      {ok && view === "slow" && (
        <Panel title="Slow list" info="Trades earning below the slow pace now or so far; overstay = past this strategy's usual hold." right={slowPager}>
          <Table columns={slowCols} rows={slow} rowKey={(r) => r.id} empty="Nothing slow."
            onRowClick={(r) => openDrawer({ title: r.name, sub: `${r.account} · entered at ${r.entry_dte ?? "—"} DTE`, body: <SlowDetail r={r} /> })} />
        </Panel>
      )}
      {ok && view === "split" && (
        <Panel title="Margin split" right={<span style={{ display: "inline-flex", gap: 10, alignItems: "center" }}>{splitPager}<span className="subtabs" style={{ display: "inline-flex", gap: 4 }}>{BY.map((b) => <button key={b.id} className={b.id === by ? "on" : ""} onClick={() => setBy(b.id)}>{b.label}</button>)}</span></span>}>
          <div style={grid("minmax(0, 1fr) minmax(0, 1.4fr)")}>
            <Chart option={pie} style={{ height: 300 }} />
            <Table columns={splitCols} rows={split} rowKey={(r) => r.key} />
          </div>
        </Panel>
      )}
    </>
  );
}

function SlowDetail({ r }: { r: SlowRow }) {
  return (
    <div className="tiles">
      <Tile label="θ / day" value={pnl(r.theta_day)} why="not priced" />
      <Tile label="%/day so far" value={pct(r.per_day, true, 2)} why="no days in trade" />
      <Tile label="Usual hold" value={r.usual_hold != null ? `${r.usual_hold} d` : null} why="no closed-trade history for this strategy yet (Review, C7)" />
      <Tile label="Margin" value={money(r.margin)} />
    </div>
  );
}
