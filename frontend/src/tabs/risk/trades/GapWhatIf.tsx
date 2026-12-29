// C7: overnight gap table/heatmap (both IV modes), the futures row and the ±2σ overnight figure.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Banner, HeatTable, Panel, Tile } from "../../../ui/components";
import { FitChart } from "../../../ui/fit";
import { day, num, pct, pnl, signClass, timeET } from "../../../ui/fmt";
import { useHub } from "../../../shell/context";
import { Head, State, grid, tok } from "./common";
import { GapResp, useRisk } from "./data";

type Mode = "strike" | "moneyness";
// ±2σ tiles (9 Dec): same model as the grid's default cell, IVs move with the index (IV pts in the tooltip) and the smile slides
const ON_INFO = (flat: number | undefined, dv: number | undefined, joint: boolean | undefined) =>
  `σ = VIX ÷ √365 (an overnight slice).${joint ? ` IVs move with the index as in the grid's joint column (${num(dv, 1, true)} IV pts at 2σ).` : ""}${flat != null ? ` With IVs flat: ${pnl(flat)}.` : ""}`;
const MODE_TEXT: Record<Mode, string> = {
  moneyness: "Sticky moneyness: the smile slides with the index (OD's default and the stress check).",
  strike: "Sticky strike: every strike keeps today's IV.",
};

export default function GapView() {
  const { account, refreshTick } = useHub();
  const [mode, setMode] = useState<Mode>("moneyness");
  const [who, setWho] = useState<string>("ALL");
  const { data, err } = useRisk<GapResp>("/api/risk/gap", {}, refreshTick);
  const ok = data?.status === "ok" ? data : null;
  const g = ok?.modes[mode];
  const pick = account !== "All" ? account : who;
  const cells = !g ? null : pick === "ALL" ? g.total : g.accounts.find((a) => a.label === pick)?.cells ?? null;
  const colName = (c: string | number) => (c === "joint" ? "IV joint" : c === 0 ? "IV flat" : `IV ${Number(c) > 0 ? "+" : "−"}${Math.abs(Number(c))}`);

  const bars = useMemo<echarts.EChartsOption>(() => {
    if (!ok || !cells) return {};
    const idx = ok.rows.map((_, i) => i);
    const flat = ok.vols.indexOf(0), joint = ok.vols.indexOf("joint");
    return {
      tooltip: { trigger: "axis", valueFormatter: (v) => pnl(v as number) ?? "—" },
      legend: { top: 0, right: 0 },
      grid: { left: 56, right: 10, top: 26, bottom: 40 },
      xAxis: { type: "category", data: ok.rows, axisLabel: { rotate: 30, fontSize: 11 } },
      yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${(v / 1000).toFixed(1)}k` } },
      series: [
        { name: "IV joint", type: "bar", data: idx.map((i) => ({ value: cells[i][joint], itemStyle: { color: tok(cells[i][joint] >= 0 ? "--green" : "--red") } })) },
        { name: "IV flat", type: "line", data: idx.map((i) => cells[i][flat]), lineStyle: { color: tok("--blue") }, itemStyle: { color: tok("--blue") }, symbol: "circle", symbolSize: 4 },
      ],
    };
  }, [ok, cells]);

  const on = data?.overnight ?? null;
  return (
    <>
      <Panel title="Overnight gap" info="Book repriced at the next open after an SPX gap; RUT gaps beta × SPX. Futures row uses each index's own overnight futures move." right={<Head m={data} extra={
        <span className="subtabs" style={{ display: "inline-flex", gap: 4 }}>
          {(["moneyness", "strike"] as Mode[]).map((m) => <button key={m} className={m === mode ? "on" : ""} onClick={() => setMode(m)} title={MODE_TEXT[m]}>{m === "moneyness" ? "Sticky moneyness" : "Sticky strike"}</button>)}
        </span>} />}>
        {(() => { const x = `${MODE_TEXT[mode]} ${ok && ok.slid.length > 0 ? `Smile from the recorder for ${ok.slid.join(", ")}. ` : ""}${mode === "moneyness" && ok && (ok.no_smile?.length ?? 0) > 0 ? `No recorded smile for ${ok.no_smile!.join(", ")}: those legs keep their own IV.` : ""}`;
          const n = pick === "ALL" ? ok : g?.accounts.find((a) => a.label === pick);
          const est = n?.guessed ? `Estimate: ${n.guessed} of ${n.legs} option legs have no live volatility, or none was recorded near their strikes. ` : "";
          return <div className="muted clip1" title={est + x}>{est && <b className="wa">{est}</b>}{x}</div>; })()}
      </Panel>
      <State m={data} err={err} />
      {ok && g && (
        <>
          {ok.unpriced_total > 0 && <Banner tone="a" title={`Partial: ${ok.unpriced_total} open trade${ok.unpriced_total > 1 ? "s" : ""} not priced and left out of these cells`}>The total and any account with unpriced trades understate the gap risk by those trades.</Banner>}
          <div className="tiles compact">
            <Tile label="Next open" value={timeET(ok.at)} sub={`${timeET(ok.at, true)?.split(" · ")[1] ?? ""} · ${day(ok.at) ?? ""}`} />
            <Tile label="Book gamma / 1%" value={pnl(on?.gamma_1pct)} why="no VIX in the inputs" valueClass={signClass(on?.gamma_1pct)} />
            <Tile label="−2σ overnight" info={ON_INFO(on?.down2_flat, on?.dv_down_pts, on?.joint)} value={pnl(on?.down2)} why="no VIX in the inputs" valueClass={signClass(on?.down2)} sub={on ? `SPX ${pct(-2 * on.sd_pct, true)} · VIX ${num(on.vix, 1)}` : undefined} />
            <Tile label="+2σ overnight" info={ON_INFO(on?.up2_flat, on?.dv_up_pts, on?.joint)} value={pnl(on?.up2)} why="no VIX in the inputs" valueClass={signClass(on?.up2)} sub={on ? `SPX ${pct(2 * on.sd_pct, true)}` : undefined} />
            <Tile label="SPX futures now" value={pct(ok.futures?.SPX, true)} why={ok.futures_why ?? "no overnight futures quote yet"} sub={[ok.futures?.RUT != null ? `RUT ${pct(ok.futures.RUT, true)}` : null, ok.futures_ts ? `as of ${timeET(ok.futures_ts)}` : null].filter(Boolean).join(" · ") || undefined} />
            <Tile label="Trades" value={String(ok.n_trades)} info={`RUT moves ${num(ok.beta, 1)}× SPX. "IV joint": IVs rise ${ok.joint[0]} pts per 1% fall and ease ${ok.joint[1]} pt per 1% rise.`} sub={`RUT beta ${num(ok.beta, 1)}`} />
          </div>
          <div style={grid("minmax(0, 1.15fr) minmax(0, 1fr)")}>
            <Panel title="Gap × IV heatmap" right={account === "All" ? (
              <select className="chip" value={who} onChange={(e) => setWho(e.target.value)} aria-label="account">
                <option value="ALL">All accounts</option>{g.accounts.map((a) => <option key={a.label}>{a.label}</option>)}
              </select>) : <span className="muted">{account}</span>}>
              {!cells ? <State m={null} err={pick !== "ALL" && g.accounts.find((a) => a.label === pick)?.unpriced ? "no priced trades in this account: not checked" : "no trades in this account"} /> : (
                <HeatTable corner="SPX gap"
                  cols={ok.vols.map((c) => ({ key: String(c), label: colName(c), title: c === "joint" ? "IV rises 1.5 pts per 1% fall, eases 1 pt per 1% rise" : undefined }))}
                  rows={ok.rows.map((r, i) => ({ key: r, label: r, strong: ok.gaps[i] == null, cells: cells[i], cellTitle: (j: number) => `${r}, ${colName(ok.vols[j])}`,
                    title: ok.gaps[i] == null ? (ok.futures ? "each index's own futures move" : "no futures quote: row shows no move") : undefined }))} />
              )}
            </Panel>
            <Panel title="Gap profile">
              <FitChart option={bars} height={330} />
            </Panel>
          </div>
        </>
      )}
    </>
  );
}
