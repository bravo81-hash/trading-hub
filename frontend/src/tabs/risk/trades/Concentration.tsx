// Risk → Concentration: how much of the book is one bet (docs/research/MACRO.md, 5 Dec 2026). Delta dollars from the risk
// book plus shares, beta-weighted to the S&P, and which macro ETFs would add something the book lacks. Advice only.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { Banner, Info, Pill, Tag, Tile } from "../../../ui/components";
import { money, num } from "../../../ui/fmt";
import { go } from "../../../ui/route";
import { useMacro } from "../../stocks/Macro";
import { tok } from "./common";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
const nn = (x: number | null | undefined, d = 0) => num(x, d) ?? "—";
const PER = 9;

export default function ConcentrationView() {
  const g = useMacro();
  const c: J = g.data?.concentration;
  const [page, setPage] = useState(0);
  const bars = useMemo<echarts.EChartsOption>(() => {
    const s: J[] = c?.sectors ?? [];
    const rev = [...s].reverse();
    return {
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } }, grid: { left: 150, right: 40, top: 6, bottom: 20 },
      xAxis: { type: "value", axisLabel: { formatter: (v: number) => `${v}%` } },
      yAxis: { type: "category", data: rev.map((x) => x.sector) },
      series: [{ type: "bar", data: rev.map((x) => ({ value: x.pct, itemStyle: { color: /index|Tech|Semis|Communication|Consumer/.test(x.sector) ? tok("--blue") : tok("--teal") } })),
        label: { show: true, position: "right", formatter: "{c}%", color: tok("--muted") } }],
    };
  }, [c]);
  if (!g.data) return <Banner tone="n" title={g.err ?? "Loading…"} />;
  if (!c || c.status !== "ok") return <Banner tone="n" title="No concentration figures yet">{c?.why ?? "The risk book hasn't run."} Nothing is shown as zero until it does.</Banner>;
  const rows: J[] = c.rows ?? [];
  const pages = Math.max(1, Math.ceil(rows.length / PER));
  const div: J[] = (g.data.rows ?? []).filter((r: J) => r.role === "diversifier").sort((a: J, b: J) => (a.status === "trend" ? -1 : 0) - (b.status === "trend" ? -1 : 0)).slice(0, 8);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10, height: "calc(100vh - 234px)", minHeight: 480 }}>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(5, minmax(0, 1fr))" }}>
        <Tile label="S&P-equivalent" info="Each ticker's delta dollars × its beta to SPY (last year). Above 1× NAV means a 1% S&P move moves the book more than 1% of NAV." value={c.spy_equiv_x_nav == null ? null : `${nn(c.spy_equiv_x_nav, 2)}× NAV`} why="no NAV in US$" sub={money(c.spy_equiv_usd) ?? undefined} />
        <Tile label="S&P explains" info="Share of the book's daily P&L swings (today's deltas, last 252 sessions) that the S&P explains: R² of the regression." value={c.r2_spy == null ? null : `${nn(100 * c.r2_spy)}%`} why="not enough history" sub={`corr S&P ${nn(c.corr_spy, 2)} · Nasdaq ${nn(c.corr_qqq, 2)}`} />
        <Tile label="US equity share" info="Delta dollars in stocks, sectors and indexes; metals, Treasuries and currencies excluded." value={`${nn(c.equity_pct)}%`} sub={`top 3 names ${nn(c.top3_pct)}%`} />
        <Tile label="S&P −10%" info="Each ticker moves by its beta, delta plus gamma, no change in volatility. The index structures' short gamma is most of the extra loss." value={money(c.spx_down10_usd)} sub={c.spx_down10_pct_nav == null ? undefined : `${nn(c.spx_down10_pct_nav, 1)}% of NAV`} valueClass="dn" />
        <Tile label="Typical day" info="One standard deviation of the daily P&L of today's deltas over the last year." value={money(c.daily_vol_usd)} sub={c.daily_vol_pct_nav == null ? undefined : `${nn(c.daily_vol_pct_nav, 2)}% of NAV`} />
      </div>
      <div style={{ flex: 1, minHeight: 0, display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1.2fr) minmax(0, 0.9fr)", gap: 10 }}>
        <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
          <b style={{ fontSize: 13 }}>Delta by sector <Info text={c.basis} /></b>
          <Chart option={bars} style={{ flex: 1, minHeight: 200 }} />
        </div>
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
          <table style={{ fontSize: 12.5 }}>
            <thead><tr><th>Ticker</th><th>Sector</th><th className="r">Delta $</th><th className="r">Share</th><th className="r" title="Beta to SPY, last year">Beta</th><th className="r" title="Delta $ × beta">S&P-eq $</th></tr></thead>
            <tbody>{rows.slice(page * PER, (page + 1) * PER).map((r) => (
              <tr key={r.ticker} title={r.proxy ? `Measured with ${r.proxy}` : undefined}>
                <td><b>{r.ticker}</b></td><td className="muted">{r.sector}</td>
                <td className="r">{money(r.delta_usd)}</td><td className="r">{nn(r.pct, 1)}%</td>
                <td className="r">{nn(r.beta, 2)}</td><td className="r">{money(r.spy_equiv_usd) ?? "—"}</td>
              </tr>))}
            </tbody>
          </table>
          <div className="muted" style={{ marginTop: "auto", display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>
            <button className="chip" disabled={page === 0} onClick={() => setPage(page - 1)}>‹</button>
            <span>Page {page + 1} of {pages}</span>
            <button className="chip" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>›</button>
            {(c.left_out?.length ?? 0) > 0 && <span style={{ color: "var(--amber)" }} title={(c.left_out as J[]).map((x) => `${x.ticker}: ${x.why}`).join("\n")}>{c.left_out.length} not counted</span>}
            <span style={{ marginLeft: "auto" }}>Snapshot of today's deltas <Tag kind="model" /></span>
          </div>
        </div>
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
          <b style={{ fontSize: 13 }}>What the book lacks <Info text="Macro ETFs whose daily correlation to your book is under 0.3. Trend-on names first: the 40-week rule is the tested way in. Gold and silver are not on this list: they move with your book this year." /></b>
          <table style={{ fontSize: 12.5 }}>
            <tbody>{div.map((r) => (
              <tr key={r.ticker} className="click" onClick={() => go("stocks", "macro")} title={r.name}>
                <td><b>{r.ticker}</b> <span className="muted">{r.name}</span></td>
                <td className="r">{nn(r.corr_book, 2)}</td>
                <td><Pill tone={r.status === "trend" ? "g" : r.status === "support" ? "a" : "n"}>{r.status === "trend" ? "trend on" : r.status === "support" ? "at support" : r.status === "down" ? "downtrend" : "no setup"}</Pill></td>
              </tr>))}
            </tbody>
          </table>
          <div className="muted" style={{ marginTop: "auto", fontSize: 12 }}>Open Stocks → Macro for levels <Tag kind="heuristic" /></div>
        </div>
      </div>
    </div>
  );
}
