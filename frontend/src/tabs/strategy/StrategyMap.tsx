// Strategy map (6 Dec 2026, Bhavik picked the mock in docs/design/MOCK_STRATEGY_MAP.html). Stocks: chart state x IV regime,
// filled by the structurer's own plan() so it can't disagree with the cards. Index: the two validated vol gates as axes.
// 7 Dec 2026 (Grok polish): tinted quadrants, family-coloured dots, a glowing live marker with its trail, row/column
// crosshair, SMSF flags from the account picker, and a full-bleed index plot. Large text, detail in tooltips, one screen.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Missing, Pill } from "../../ui/components";
import { go } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet, type J } from "../market/data";
import { ivTone, stateTone } from "../stocks/data";

const BANDS: [number, number][] = [[0, 30], [30, 70], [70, 100]];   // IV percentile bands: Cheap < 30, Rich > 70 (iv_regime)
const ROW_TINT = ["green", "amber", "green", "blue", "red"];          // Breakout, Extended, Pullback, Range, Down
const COL_TINT = ["teal", "blue", "violet"];                          // Cheap, Normal, Rich IV
const FAM: Record<string, string> = { debit: "Debit · PMCC", credit: "Credit", combo: "4-leg combo" };

function stockXY(p: J, nRows: number): { x: number; y: number } | null {
  if (p?.col == null || p?.row == null) return null;
  const [lo, hi] = BANDS[p.col];
  const f = p.pctile != null ? Math.min(1, Math.max(0, (p.pctile - lo) / (hi - lo))) : 0.5;
  return { x: ((p.col + 0.8 + 0.13 * f) / 3) * 100, y: ((p.row + 0.86) / nRows) * 100 };   // bottom-right of the cell: clear of the names
}

function StocksMap({ onOpen }: { onOpen?: (t: string) => void }) {
  const { account } = useHub();
  const smsfOn = account === "SMSF";
  const [t, setT] = useState<string | null>(null);
  const r = useGet(`/api/stocks/strategy-map${t ? `?ticker=${encodeURIComponent(t)}` : ""}`);
  const d: J | null = r.data;
  useEffect(() => { if (!t && d?.ticker) setT(d.ticker); }, [d?.ticker, t]);
  const rows: string[] = d?.rows ?? ["Breakout", "Extended", "Pullback", "Range", "Down"];
  const cols: string[] = d?.cols ?? ["Cheap", "Normal", "Rich"];
  const n = rows.length;
  const nr = d?.now?.row, nc = d?.now?.col;
  const now = d?.now ? stockXY(d.now, n) : null;
  const trail: J[] = d?.trail ?? [];
  const pts = [...trail.map((p) => stockXY(p, n)), now].filter(Boolean) as { x: number; y: number }[];
  const open = () => (onOpen && d?.ticker ? onOpen(d.ticker) : go("stocks", "ideas"));
  return (
    <section className="panel smap">
      <div className="smap-h">
        <h3>Stocks <span className="dim">· chart × IV</span></h3>
        <span className="smap-sel">
          {d?.tickers?.length ? <select value={t ?? ""} onChange={(e) => setT(e.target.value)}>{d.tickers.map((x: string) => <option key={x}>{x}</option>)}</select> : null}
          {d?.now && <span className="smap-chips" title={d.now.basis}>
            <Pill tone={stateTone(d.now.state ?? "")}>{rows[nr] ?? d.now.state}</Pill>
            <Pill tone={d.now.regime ? ivTone(d.now.regime) : "n"}>{d.now.regime ? `${d.now.regime} IV` : "IV ?"}{d.now.pctile != null ? ` ${Math.round(d.now.pctile)}%` : ""}</Pill>
          </span>}
        </span>
      </div>
      {d?.status === "missing" && <div className="note">{d.why}</div>}
      {r.err && !d && <div className="note">{r.err}</div>}
      <div className="smap-grid" style={{ gridTemplateRows: `24px repeat(${n}, minmax(0, 1fr))` }}>
        <span />
        {cols.map((c, j) => <span key={c} className={`smap-ax smap-ch c-${COL_TINT[j]} ${j === nc ? "on" : ""}`}>{c.toUpperCase()} IV</span>)}
        {rows.map((rl, i) => [
          <span key={`l${i}`} className={`smap-ax smap-rl r-${ROW_TINT[i] ?? "blue"} ${i === nr ? "on" : ""}`}>{rl.toUpperCase()}</span>,
          ...cols.map((_c, j) => {
            const here = nr === i && nc === j;
            const cross = !here && (nr === i || nc === j);
            const items: J[] = d?.grid?.[i]?.[j] ?? [];
            return (
              <div key={`${i}${j}`} className={`smap-cell r-${ROW_TINT[i] ?? "blue"} c-${COL_TINT[j]} ${here ? "here" : cross ? "cross" : ""}`}>
                {items.length === 0 ? <span className="smap-none">—</span> : items.slice(0, 4).map((x, k) => (
                  <button key={x.key} className={`smap-it f-${x.family ?? "debit"} ${x.caution ? "caution" : ""} ${here && k === 0 ? "best" : ""}`}
                    title={`${x.full}${here && k === 0 ? " · the structurer's first choice here" : ""}${x.hedge_only ? " · Hedge panel only" : ""}${x.caution ? " · not recommended" : ""}${x.smsf === "Check" ? " · SMSF: confirm IBKR accepts the 4-leg combo in its order preview" : ""}`}
                    onClick={open}>
                    <i className="smap-dot" />{x.name}{smsfOn && x.smsf === "Check" && <b className="smap-chk">SMSF?</b>}{x.tag && <em>{x.tag}</em>}
                  </button>
                ))}
              </div>
            );
          }),
        ])}
        {pts.length > 0 && (
          <div className="smap-overlay" style={{ top: 28 }}>
            <svg viewBox="0 0 100 100" preserveAspectRatio="none">
              <polyline points={pts.map((p) => `${p.x},${p.y}`).join(" ")} fill="none" stroke="var(--blue)" strokeWidth="2.5" strokeLinecap="round" strokeDasharray="1 6" strokeOpacity="0.55" vectorEffect="non-scaling-stroke" />
            </svg>
            {trail.map((p: J, k: number) => { const q = stockXY(p, n); return q && <span key={k} className="smap-tr" style={{ left: `${q.x}%`, top: `${q.y}%`, opacity: 0.3 + (0.6 * (k + 1)) / (trail.length + 1) }} title={`${p.date}: ${p.state} · ${p.regime} IV${p.pctile != null ? ` ${Math.round(p.pctile)}%` : ""}`} />; })}
            {now && <span className="smap-now" style={{ left: `${now.x}%`, top: `${now.y}%` }} title={`${d?.ticker} today: ${d?.now?.state} · ${d?.now?.basis ?? ""}`} onClick={open} />}
          </div>
        )}
      </div>
      <div className="smap-leg">
        <span><i className="lg now" />{d?.ticker ?? "ticker"} today{trail.length ? ` + ${trail.length} sessions` : ""}{d?.trail_missing?.length ? <span title={d.trail_missing.join("\n")}> · {d.trail_missing.length}d no IV <Missing why={d.trail_missing.join("; ")} /></span> : null}</span>
        {Object.entries(FAM).map(([k, v]) => <span key={k}><i className={`lg f-${k}`} />{v}</span>)}
        <span><i className="lg warn" />Not recommended</span>
        {smsfOn && <span title="Same-expiry 4-leg combos: confirm in IBKR's order preview"><b className="smap-chk">SMSF?</b> check</span>}
      </div>
    </section>
  );
}

// index axes: VIX/VIX3M on x (0.70-1.10), VIX9D/VIX on y (0.75-1.15, up = more front stress)
const X0 = 0.7, X1 = 1.1, Y0 = 0.75, Y1 = 1.15;

function useSize<T extends HTMLElement>(): [React.RefObject<T>, { w: number; h: number }] {
  const ref = useRef<T>(null);
  const [s, setS] = useState({ w: 640, h: 380 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => { const { width, height } = e.contentRect; if (width > 50 && height > 50) setS({ w: Math.round(width), h: Math.round(height) }); });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, s];
}

function IndexMap() {
  const { account } = useHub();
  const acct = account && account !== "All" ? `?account=${encodeURIComponent(account)}` : "";
  const r = useGet(`/api/index/strategy-map${acct}`);
  const d: J | null = r.data;
  const [box, { w: W, h: H }] = useSize<HTMLDivElement>();
  const L = 58, R = W - 14, T = 10, B = H - 46;
  const sx = (v: number) => L + ((Math.min(X1, Math.max(X0, v)) - X0) / (X1 - X0)) * (R - L);
  const sy = (v: number) => B - ((Math.min(Y1, Math.max(Y0, v)) - Y0) / (Y1 - Y0)) * (B - T);
  const lim = d?.limits ?? { term: 0.9, front: 0.96 };
  const gx = sx(lim.term), gy = sy(lim.front);
  const fam = (f: string) => (d?.families ?? []).find((x: J) => x.family === f) ?? {};
  const cx = L + Math.min(40, (gx - L) * 0.12);
  const spots: [string, number, number][] = [["a14", cx, gy + (B - gy) * 0.45], ["f49", cx, T + (gy - T) * 0.32], ["put_bwb", cx, T + (gy - T) * 0.68]];
  const tr = (d?.trail ?? []).filter((p: J) => p.term != null && p.front != null);
  const now = d?.now?.term != null && d?.now?.front != null ? d.now : null;
  const line = [...tr, ...(now ? [now] : [])].map((p: J) => `${sx(p.term)},${sy(p.front)}`).join(" ");
  const nowRight = now ? sx(now.term) > R - 150 : false;
  return (
    <section className="panel smap">
      <div className="smap-h">
        <h3>Index <span className="dim">· vol term × front</span></h3>
        <span className="smap-sel">SPX / RUT <span className="smap-vix">VIX {d?.now?.vix != null ? d.now.vix.toFixed(1) : <Missing why="no VIX level" />}</span></span>
      </div>
      <div className="smap-gates">
        {(d?.gates ?? []).map((g: J) => (
          <span key={g.name} title={g.name === "SKEW" ? `Warning only: amber under ${g.limit} (backtest 2009-26)` : `Validated gate: under ${g.limit} (backtest 2009-26, held out of sample)`}>
            <Pill tone={g.value == null ? "n" : g.warn ? "a" : g.ok === false ? "r" : g.ok ? "g" : "n"}>
              {g.name === "SKEW" ? "SKEW" : g.name.replace("/", " / ")} <b className="num">{g.value != null ? (g.name === "SKEW" ? g.value.toFixed(0) : g.value.toFixed(3)) : "—"}</b> {g.name === "SKEW" ? (g.warn ? "⚠" : "") : g.ok ? "✓" : g.ok === false ? "✗" : ""}
            </Pill>
          </span>
        ))}
        {d?.account && <span className="smap-acct">{d.account}</span>}
      </div>
      {d?.status === "missing" && <div className="note">{d.why}</div>}
      {r.err && !d && <div className="note">{r.err}</div>}
      <div className="smap-plot" ref={box}>
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`}>
          <defs>
            <linearGradient id="smapBoth" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="var(--green)" stopOpacity="0.34" /><stop offset="1" stopColor="var(--green)" stopOpacity="0.12" /></linearGradient>
            <linearGradient id="smapTerm" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="var(--green)" stopOpacity="0.14" /><stop offset="1" stopColor="var(--teal)" stopOpacity="0.04" /></linearGradient>
            <linearGradient id="smapNo" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="var(--red)" stopOpacity="0.05" /><stop offset="1" stopColor="var(--red)" stopOpacity="0.2" /></linearGradient>
            <pattern id="smapHatch" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="10" stroke="var(--red)" strokeOpacity="0.12" strokeWidth="3" /></pattern>
            <filter id="smapGlow" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="4" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
          </defs>
          <rect x={L} y={T} width={R - L} height={B - T} rx="8" fill="var(--bg)" stroke="var(--line)" />
          <rect x={gx} y={T} width={R - gx} height={B - T} fill="url(#smapNo)" />
          <rect x={gx} y={T} width={R - gx} height={B - T} fill="url(#smapHatch)" />
          <rect x={L} y={T} width={gx - L} height={gy - T} fill="url(#smapTerm)" />
          <rect x={L} y={gy} width={gx - L} height={B - gy} fill="url(#smapBoth)" stroke="var(--green)" strokeOpacity="0.55" strokeWidth="1.5" />
          {[0.8, 1.0].map((v) => <g key={v}><line x1={sx(v)} y1={T} x2={sx(v)} y2={B} stroke="var(--line2)" /><text x={sx(v)} y={B + 17} className="smap-tx" textAnchor="middle">{v.toFixed(2)}</text></g>)}
          {[0.85, 1.05].map((v) => <g key={v}><line x1={L} y1={sy(v)} x2={R} y2={sy(v)} stroke="var(--line2)" /><text x={L - 7} y={sy(v) + 4} className="smap-tx" textAnchor="end">{v.toFixed(2)}</text></g>)}
          <line x1={gx} y1={T} x2={gx} y2={B} stroke="var(--muted)" strokeWidth="1.5" strokeDasharray="6 5" />
          <line x1={L} y1={gy} x2={R} y2={gy} stroke="var(--muted)" strokeWidth="1.5" strokeDasharray="6 5" />
          <text x={gx} y={B + 17} className="smap-tx gate" textAnchor="middle">{lim.term}</text>
          <text x={L - 7} y={gy + 4} className="smap-tx gate" textAnchor="end">{lim.front}</text>
          <text x={(L + R) / 2} y={B + 37} className="smap-tx" textAnchor="middle">VIX / VIX3M  →  backwardation</text>
          <text x={16} y={(T + B) / 2} className="smap-tx" textAnchor="middle" transform={`rotate(-90 16 ${(T + B) / 2})`}>VIX9D / VIX  →  front stress</text>
          <text x={L + 12} y={B - 12} className="smap-zone g">BOTH GATES</text>
          <text x={L + 12} y={T + 22} className="smap-zone t">TERM GATE</text>
          <text x={R - 12} y={T + 22} className="smap-zone r" textAnchor="end">NO NEW ENTRIES</text>
          {spots.map(([f, x, y]) => {
            const F: J = fam(f);
            const lit = F.fits === true;
            const st = lit ? "fits now" : F.fits === false ? "gate fails" : "gate data missing";
            return (
              <g key={f} className={`smap-fam ${lit ? "lit" : ""}`} opacity={lit ? 1 : 0.5} onClick={() => go("index", "board")} style={{ cursor: "pointer" }}>
                <title>{`${F.label ?? f}: ${st} (${F.why ?? ""})`}</title>
                {lit && <circle cx={x} cy={y} r="17" fill="var(--green)" opacity="0.18" />}
                <circle cx={x} cy={y} r={lit ? 10 : 8} fill={lit ? "var(--green)" : "none"} stroke={lit ? "none" : "var(--dim)"} strokeWidth="2.5" strokeDasharray={F.fits == null ? "3 3" : undefined} filter={lit ? "url(#smapGlow)" : undefined} />
                <text x={x + 20} y={y + 5} className="smap-nm">{F.label ?? f}</text>
                {F.tag && <text x={x + 20} y={y + 23} className="smap-tg">{F.tag}</text>}
              </g>
            );
          })}
          {line && <polyline points={line} fill="none" stroke="var(--blue)" strokeWidth="2.5" strokeLinecap="round" strokeDasharray="1 7" />}
          {tr.map((p: J, k: number) => (
            <circle key={k} cx={sx(p.term)} cy={sy(p.front)} r={4 + k * 0.6} fill="var(--blue)" opacity={0.3 + (0.6 * (k + 1)) / (tr.length + 1)}>
              <title>{`${p.date}: VIX/VIX3M ${p.term} · VIX9D/VIX ${p.front}`}</title>
            </circle>
          ))}
          {now && (
            <g>
              <circle cx={sx(now.term)} cy={sy(now.front)} r="11" fill="none" stroke="var(--blue)" strokeWidth="2" className="smap-ping" />
              <circle cx={sx(now.term)} cy={sy(now.front)} r="9" fill="var(--blue)" stroke="var(--bg)" strokeWidth="2.5" filter="url(#smapGlow)">
                <title>{`Today: VIX/VIX3M ${now.term} · VIX9D/VIX ${now.front}`}</title>
              </circle>
              <g transform={`translate(${sx(now.term) + (nowRight ? -16 : 16)}, ${sy(now.front) + 26})`}>
                <rect x={nowRight ? -112 : 0} y={-15} width="112" height="22" rx="11" fill="var(--blue-bg)" stroke="var(--blue)" strokeOpacity="0.6" />
                <text x={nowRight ? -56 : 56} y={1} textAnchor="middle" className="smap-nowtx">NOW {now.term.toFixed(2)} · {now.front.toFixed(2)}</text>
              </g>
            </g>
          )}
        </svg>
      </div>
      <div className="smap-leg">
        <span className="dim" title="The model can't price two expiries reliably (INDEX_BACKTESTS.md s2)">Untested</span>
        {(d?.untested ?? []).map((u: J) => <span key={u.family} className={`smap-un ${u.locked ? "locked" : ""}`} title={u.why} onClick={() => go("index", "cal")}>{u.locked ? "🔒 " : ""}{u.label}</span>)}
        <span style={{ marginLeft: "auto" }}><i className="lg now" />now + {tr.length}d</span>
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
