// Strategy map (6 Dec 2026, Bhavik picked the mock in docs/design/MOCK_STRATEGY_MAP.html). Stocks: chart state x IV regime,
// filled by the structurer's own plan() so it can't disagree with the cards. Index: the two validated vol gates as axes.
// A blue dot is "you are here" with a trail of the four sessions before. Large text, detail in tooltips, fits one screen.
import { useEffect, useState } from "react";
import { Missing, Pill } from "../../ui/components";
import { go } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet, type J } from "../market/data";

const BANDS: [number, number][] = [[0, 30], [30, 70], [70, 100]];   // IV percentile bands: Cheap < 30, Rich > 70 (iv_regime)

function stockXY(p: J, nRows: number): { x: number; y: number } | null {
  if (p?.col == null || p?.row == null) return null;
  const [lo, hi] = BANDS[p.col];
  const f = p.pctile != null ? Math.min(1, Math.max(0, (p.pctile - lo) / (hi - lo))) : 0.5;
  return { x: ((p.col + 0.74 + 0.2 * f) / 3) * 100, y: ((p.row + 0.5) / nRows) * 100 };
}

function StocksMap({ onOpen }: { onOpen?: (t: string) => void }) {
  const [t, setT] = useState<string | null>(null);
  const r = useGet(`/api/stocks/strategy-map${t ? `?ticker=${encodeURIComponent(t)}` : ""}`);
  const d: J | null = r.data;
  useEffect(() => { if (!t && d?.ticker) setT(d.ticker); }, [d?.ticker, t]);
  const rows: string[] = d?.rows ?? [];
  const cols: string[] = d?.cols ?? ["Cheap", "Normal", "Rich"];
  const now = d?.now ? stockXY(d.now, rows.length || 5) : null;
  const pts = [...(d?.trail ?? []).map((p: J) => stockXY(p, rows.length || 5)).filter(Boolean), now].filter(Boolean) as { x: number; y: number }[];
  const open = () => (onOpen && d?.ticker ? onOpen(d.ticker) : go("stocks", "ideas"));
  return (
    <section className="panel smap">
      <div className="smap-h">
        <h3>Stocks: chart × IV</h3>
        <span className="smap-sel">
          {d?.tickers?.length ? <select value={t ?? ""} onChange={(e) => setT(e.target.value)}>{d.tickers.map((x: string) => <option key={x}>{x}</option>)}</select> : null}
          {d?.now && <span title={d.now.basis}>{d.now.state} · {d.now.regime ?? "IV unknown"}{d.now.pctile != null ? ` · IV pctl ${d.now.pctile}` : ""}</span>}
        </span>
      </div>
      {d?.status === "missing" && <div className="note">{d.why}</div>}
      {r.err && !d && <div className="note">{r.err}</div>}
      <div className="smap-grid" style={{ gridTemplateRows: `auto repeat(${rows.length || 5}, 1fr)` }}>
        <span />
        {cols.map((c) => <span key={c} className="smap-ax">{c.toUpperCase()} IV</span>)}
        {rows.map((rl, i) => [
          <span key={`l${i}`} className="smap-ax smap-rl">{rl.toUpperCase()}</span>,
          ...cols.map((_c, j) => {
            const here = d?.now?.row === i && d?.now?.col === j;
            const items: J[] = d?.grid?.[i]?.[j] ?? [];
            return (
              <div key={`${i}${j}`} className={`smap-cell ${here ? "here" : ""}`}>
                {items.length === 0 ? <span className="smap-none">no structure</span> : items.slice(0, 4).map((x) => (
                  <button key={x.key} className={`smap-it ${x.caution ? "caution" : ""}`} title={`${x.full}${x.hedge_only ? " (hedge panel only)" : ""}${x.caution ? ": not recommended" : ""}`} onClick={open}>
                    {here && <i className="smap-dot" />}{x.name}{x.tag && <em>{x.tag}</em>}
                  </button>
                ))}
              </div>
            );
          }),
        ])}
        {pts.length > 0 && (
          <div className="smap-overlay">
            <svg viewBox="0 0 100 100" preserveAspectRatio="none"><polyline points={pts.map((p) => `${p.x},${p.y}`).join(" ")} fill="none" stroke="var(--blue)" strokeWidth="2" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" /></svg>
            {(d?.trail ?? []).map((p: J, k: number) => { const q = stockXY(p, rows.length || 5); return q && <span key={k} className="smap-tr" style={{ left: `${q.x}%`, top: `${q.y}%`, opacity: 0.35 + 0.15 * k }} title={`${p.date}: ${p.state}, ${p.regime}`} />; })}
            {now && <span className="smap-now" style={{ left: `${now.x}%`, top: `${now.y}%` }} title={`${d?.ticker} today: ${d?.now?.state}, ${d?.now?.basis}`} />}
          </div>
        )}
      </div>
      <div className="smap-leg">
        <span><i className="lg now" />{d?.ticker ?? "ticker"} today · trail = 4 sessions{d?.trail_missing?.length ? <span title={d.trail_missing.join("\n")}> ({d.trail_missing.length} days with no saved IV <Missing why={d.trail_missing.join("; ")} />)</span> : null}</span>
        <span><i className="lg fit" />fits now</span><span><i className="lg warn" />not recommended</span>
      </div>
    </section>
  );
}

// index axes: VIX/VIX3M on x (0.70-1.10), VIX9D/VIX on y (0.75-1.15, up = more front stress)
const X0 = 0.7, X1 = 1.1, Y0 = 0.75, Y1 = 1.15, L = 64, R = 620, T = 16, B = 330;
const sx = (v: number) => L + ((Math.min(X1, Math.max(X0, v)) - X0) / (X1 - X0)) * (R - L);
const sy = (v: number) => B - ((Math.min(Y1, Math.max(Y0, v)) - Y0) / (Y1 - Y0)) * (B - T);

function IndexMap() {
  const { account } = useHub();
  const acct = account && account !== "All" ? `?account=${encodeURIComponent(account)}` : "";
  const r = useGet(`/api/index/strategy-map${acct}`);
  const d: J | null = r.data;
  const lim = d?.limits ?? { term: 0.9, front: 0.96 };
  const gx = sx(lim.term), gy = sy(lim.front);
  const fam = (f: string) => (d?.families ?? []).find((x: J) => x.family === f) ?? {};
  const spots: [string, number, number][] = [["a14", L + 22, gy + 50], ["f49", L + 22, T + 46], ["put_bwb", L + 22, T + 100]];
  const tr = (d?.trail ?? []).filter((p: J) => p.term != null && p.front != null);
  const now = d?.now?.term != null && d?.now?.front != null ? d.now : null;
  const line = [...tr, ...(now ? [now] : [])].map((p: J) => `${sx(p.term)},${sy(p.front)}`).join(" ");
  return (
    <section className="panel smap">
      <div className="smap-h"><h3>Index: vol term × front</h3><span className="smap-sel">SPX / RUT · VIX {d?.now?.vix != null ? d.now.vix.toFixed(1) : <Missing why="no VIX level" />}</span></div>
      <div className="smap-gates">
        {(d?.gates ?? []).map((g: J) => (
          <span key={g.name} title={g.name === "SKEW" ? "Warning only (backtest 2009-26)" : "Validated gate (backtest 2009-26, held out of sample)"}>
            <Pill tone={g.value == null ? "n" : g.warn ? "a" : g.ok === false ? "r" : g.ok ? "g" : "n"}>{g.name} {g.value != null ? (g.name === "SKEW" ? g.value.toFixed(0) : g.value.toFixed(3)) : "—"} {g.name === "SKEW" ? `amber < ${g.limit}` : `${g.ok ? "✓" : g.ok === false ? "✗" : ""} < ${g.limit}`}</Pill>
          </span>
        ))}
      </div>
      {d?.status === "missing" && <div className="note">{d.why}</div>}
      {r.err && !d && <div className="note">{r.err}</div>}
      <svg className="smap-svg" viewBox="0 0 640 372" preserveAspectRatio="xMidYMid meet">
        <rect x={L} y={T} width={R - L} height={B - T} rx="6" fill="var(--bg)" stroke="var(--line)" />
        <rect x={L} y={T} width={gx - L} height={B - T} rx="6" fill="var(--green-bg)" opacity="0.45" />
        <rect x={L} y={gy} width={gx - L} height={B - gy} rx="6" fill="var(--green-bg)" stroke="var(--green)" strokeOpacity="0.5" />
        <line x1={gx} y1={T} x2={gx} y2={B} stroke="var(--dim)" strokeDasharray="5 5" />
        <line x1={L} y1={gy} x2={R} y2={gy} stroke="var(--dim)" strokeDasharray="5 5" />
        <text x={gx} y={B + 18} className="smap-tx" textAnchor="middle">{lim.term}</text>
        <text x={L - 6} y={gy + 4} className="smap-tx" textAnchor="end">{lim.front}</text>
        <text x={(L + R) / 2} y={B + 38} className="smap-tx" textAnchor="middle">VIX / VIX3M → backwardation</text>
        <text x={14} y={(T + B) / 2} className="smap-tx" textAnchor="middle" transform={`rotate(-90 14 ${(T + B) / 2})`}>VIX9D / VIX → front stress</text>
        <text x={L + 10} y={B - 10} className="smap-tg">BOTH GATES · A14</text>
        <text x={L + 10} y={T + 18} className="smap-tg">TERM GATE ONLY · F49, PUT BWB</text>
        <text x={gx + 10} y={T + 18} className="smap-tg">NO NEW INDEX ENTRIES</text>
        {spots.map(([f, x, y]) => {
          const F: J = fam(f);
          const col = F.fits ? "var(--green)" : F.fits === false ? "var(--dim)" : "var(--dim)";
          return (
            <g key={f} className="smap-fam" opacity={F.fits === false ? 0.45 : 1} onClick={() => go("index", "board")} style={{ cursor: "pointer" }}>
              <title>{`${F.label ?? f}: ${F.fits ? "fits now" : F.fits === false ? "a gate fails" : "gate data missing"} (${F.why ?? ""})`}</title>
              <circle cx={x} cy={y} r="8" fill={col} />
              <text x={x + 16} y={y + 5} className="smap-nm">{F.label ?? f}</text>
              {F.tag && <text x={x + 16} y={y + 22} className="smap-tg">{F.tag}</text>}
            </g>
          );
        })}
        {line && <polyline points={line} fill="none" stroke="var(--blue)" strokeWidth="2" strokeDasharray="4 4" />}
        {tr.map((p: J, k: number) => <circle key={k} cx={sx(p.term)} cy={sy(p.front)} r="3.5" fill="var(--blue)" opacity={0.35 + 0.15 * k}><title>{`${p.date}: ${p.term} / ${p.front}`}</title></circle>)}
        {now && <g><circle cx={sx(now.term)} cy={sy(now.front)} r="9" fill="var(--blue)" stroke="var(--bg)" strokeWidth="2" />
          <text x={sx(now.term) + 14} y={sy(now.front) + 20} className="smap-nm" style={{ fill: "var(--blue)" }}>now</text></g>}
      </svg>
      <div className="smap-leg">
        <span className="dim" title="The model can't price two expiries reliably (INDEX_BACKTESTS.md s2)">Untested:</span>
        {(d?.untested ?? []).map((u: J) => <span key={u.family} className="smap-un" title={u.why} onClick={() => go("index", "cal")}>{u.label}{u.locked ? " 🔒" : ""}</span>)}
      </div>
    </section>
  );
}

export function StrategyMapView({ onOpenTicker }: { onOpenTicker?: (t: string) => void }) {
  return (
    <div className="smap-wrap">
      <StocksMap onOpen={onOpenTicker} />
      <IndexMap />
    </div>
  );
}
