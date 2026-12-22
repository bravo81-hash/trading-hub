// Strategy map (6 Dec 2026, Bhavik picked the mock in docs/design/MOCK_STRATEGY_MAP.html). Stocks: chart state x IV regime,
// filled by the structurer's own plan() so it can't disagree with the cards. Index: the two validated vol gates as axes.
// 7 Dec 2026 (Grok polish): tinted quadrants, family-coloured dots, a glowing live marker with its trail, row/column
// crosshair, SMSF flags from the account picker, and a full-bleed index plot. Large text, detail in tooltips, one screen.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { EnginePill, engineShort, Missing, Pill } from "../../ui/components";
import { go, goWith } from "../../ui/route";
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

/** 8 Dec: a click opens that ticker with that structure on Stocks (#stocks/ticker?t=..&s=..), from any tab. A hedge-only
 * structure (the Down row) opens Held & rolls on the ticker instead. Before, the Index tab's copy fell back to Ideas with no
 * ticker and Stocks picked its first row (XLF). */
export function mapTarget(ticker: string | null | undefined, item: { key: string; hedge_only?: boolean }): { tab: string; sub: string; params: Record<string, string> } | null {
  if (!ticker) return null;
  return item.hedge_only ? { tab: "stocks", sub: "held", params: { t: ticker, s: item.key, v: "rolls" } }
    : { tab: "stocks", sub: "ticker", params: { t: ticker, s: item.key } };
}

// 13 Dec (sync audit #5): a regime-gated structure (jade) shows the snapshot's gate verdict, as the Structure cards do
const RG_WORD: Record<string, string> = { pass: "gates ✓", block: "blocked", missing: "gates ?" };
const RG_TONE: Record<string, "g" | "r" | "n"> = { pass: "g", block: "r", missing: "n" };
function GatePill({ g }: { g: J | null | undefined }) {
  if (!g) return null;
  return <span title={`${g.text ?? ""}${g.basis ? ` ${g.basis}.` : ""}`} style={{ marginLeft: 4 }}><Pill tone={RG_TONE[g.status] ?? "n"}>{RG_WORD[g.status] ?? g.status}</Pill></span>;
}

function StocksMap() {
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
  const open = (x: J) => { const g = mapTarget(d?.ticker, x); if (g) goWith(g.tab, g.sub, g.params); else go("stocks", "ideas"); };
  return (
    <section className="panel smap">
      <div className="smap-h">
        <h3>Stocks <span className="dim">· chart × IV</span></h3>
        <span className="smap-sel">
          {d?.tickers?.length || d?.indexes?.length ? (
            <select value={t ?? ""} onChange={(e) => (e.target.value.startsWith("idx:") ? go("index", "map") : setT(e.target.value))}>
              {(d.tickers ?? []).map((x: string) => <option key={x}>{x}</option>)}
              {d.indexes?.length ? <optgroup label="Indexes → Index map">{d.indexes.map((x: string) => <option key={x} value={`idx:${x}`}>{x}</option>)}</optgroup> : null}
            </select>) : null}
          {d?.now && <span className="smap-chips" title={d.now.basis}>
            <Pill tone={stateTone(d.now.state ?? "")}>{rows[nr] ?? d.now.state}</Pill>
            <Pill tone={d.now.regime ? ivTone(d.now.regime) : "n"}>{d.now.regime ? `${d.now.regime} IV` : "IV ?"}{d.now.pctile != null ? ` ${Math.round(d.now.pctile)}%` : ""}</Pill>
          </span>}
          {d?.regime_gate && <span className="smap-chips" title={`Jade lizard regime gates: ${d.regime_gate.text ?? ""}`}><span className="muted" style={{ fontSize: 12 }}>Jade</span><GatePill g={d.regime_gate} /></span>}
        </span>
      </div>
      {(d?.status === "missing" || d?.status === "index") && <div className="note">{d.why}{d.status === "index" && <> <a onClick={() => go("index", "map")}>Open the Index map →</a></>}</div>}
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
                  <button key={x.key} className={`smap-it f-${x.family ?? "debit"} ${x.caution ? "caution" : ""} ${x.blocked ? "caution" : ""} ${here && k === 0 ? "best" : ""}`}
                    title={`${x.full}${x.regime_gate ? ` · ${x.regime_gate.text}` : ""}${here && k === 0 ? " · the structurer's first choice here" : ""}${x.hedge_only ? " · Hedge panel only" : ""}${x.caution ? " · not recommended" : ""}${x.smsf === "Check" ? " · SMSF: confirm IBKR accepts the 4-leg combo in its order preview" : ""}`}
                    onClick={() => open(x)}>
                    <i className="smap-dot" />{x.name}{x.regime_gate && <GatePill g={x.regime_gate} />}{smsfOn && x.smsf === "Check" && <b className="smap-chk">SMSF?</b>}{x.tag && !x.regime_gate && <em>{x.tag}</em>}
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

// index axes: VIX/VIX3M on x (0.70-1.05), VIX9D/VIX on y (0.80-1.10, up = more front stress)
const X0 = 0.7, X1 = 1.05, Y0 = 0.8, Y1 = 1.1;
// 7 Dec 2026: every index structure, rated by the hub's own rules (board gates + FLY conditions + FLY's Rule-card verdict)
const ORDER = ["call_cal", "put_cal", "fly", "put_bwb", "f49", "a14"];
const ST_COL: Record<string, string> = { fit: "var(--green)", wait: "var(--amber)", skip: "var(--dim)", missing: "var(--dim)", locked: "var(--dim)" };
const ENG_COL: Record<string, string> = { ok: "var(--green)", wait: "var(--amber)", skip: "var(--red-text)", missing: "var(--dim)" };
const ST_WORD: Record<string, string> = { fit: "fits now", wait: "wait", skip: "skip", missing: "data missing", locked: "SMSF lock" };

/** Opens the Rule card for a structure (Index > Rule cards, preset to that card). */
export function openRuleCard(fam: string) {
  const det = fam === "a14" || fam === "f49" ? fam : "fly";
  sessionStorage.setItem("idx.detail", det);
  if (det === "fly") sessionStorage.setItem("idx.fly", fam);
  go("index", "detail");
}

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

const mark = (ok: boolean | null | undefined) => (ok === true ? "✓" : ok === false ? "✗" : "?");
const tone = (ok: boolean | null | undefined) => (ok === true ? "var(--green)" : ok === false ? "var(--red-text)" : "var(--dim)");

function HoverCard({ F, x, y, W, H }: { F: J; x: number; y: number; W: number; H: number }) {
  // pinned to the plot's top-right, clear of the structure column; one line per rule (the full text is in the Rule card)
  void x; void y;
  return (
    <div className="smap-card" style={{ left: Math.max(x + 232, W - 368), width: Math.min(360, W - Math.max(x + 232, W - 368) - 6), top: 6, maxHeight: H - 12 }}>
      <div className="smap-card-h"><b>{F.label}</b><EnginePill e={F.engine} style={{ marginLeft: "auto", marginRight: 6 }} /><span className={`smap-st st-${F.state}`}>{ST_WORD[F.state] ?? F.state}</span></div>
      {F.engine?.why && <div className="smap-card-why" style={{ color: ENG_COL[F.engine.state] }}>{F.engine.text}</div>}
      <div className="smap-card-g">{F.greeks}</div>
      <div className="smap-card-l">{F.legs}</div>
      <div className="smap-card-s">Hub rules</div>
      {(F.rules ?? []).map((r: J, k: number) => (
        <div key={k} className="smap-card-r"><b style={{ color: r.warn ? "var(--amber)" : tone(r.ok) }}>{r.warn ? "!" : mark(r.ok)}</b><span><b>{r.name}</b> <span className="dim">{r.rule}</span>{r.flips && <span style={{ color: "var(--amber)" }}> · clears at {r.flips}</span>}</span></div>
      ))}
      {F.verdict && <div className="smap-card-r"><b style={{ color: F.verdict.decision === "yes" ? "var(--green)" : F.verdict.decision === "marginal" ? "var(--amber)" : F.verdict.decision === "no" ? "var(--red-text)" : "var(--dim)" }}>●</b><span><b>Rule card:</b> {F.verdict.label}</span></div>}
      {(F.heuristics ?? []).length > 0 && <>
        <div className="smap-card-s">Leg-based (heuristic)</div>
        {F.heuristics.map((h: J, k: number) => <div key={k} className="smap-card-r"><b style={{ color: h.ok === false ? "var(--amber)" : tone(h.ok) }}>{h.ok === false ? "!" : mark(h.ok)}</b><span><b>{h.name}</b> <span className="dim">{h.rule}</span></span></div>)}
        <div className="smap-card-why">{F.reasoning}</div>
      </>}
      {(F.smsf_note || F.locked) && <div className="smap-card-why" style={{ color: "var(--amber)" }}>{F.locked ? F.why : F.smsf_note}</div>}
    </div>
  );
}

function IndexMap() {
  const { account } = useHub();
  const acct = account && account !== "All" ? `?account=${encodeURIComponent(account)}` : "";
  const r = useGet(`/api/index/strategy-map${acct}`);
  const d: J | null = r.data;
  const [box, { w: W, h: H }] = useSize<HTMLDivElement>();
  const [hov, setHov] = useState<string | null>(null);
  const L = 58, R = W - 14, T = 10, B = H - 46;
  const sx = (v: number) => L + ((Math.min(X1, Math.max(X0, v)) - X0) / (X1 - X0)) * (R - L);
  const sy = (v: number) => B - ((Math.min(Y1, Math.max(Y0, v)) - Y0) / (Y1 - Y0)) * (B - T);
  const lim = d?.limits ?? { term: 0.9, front: 0.96, front_heur: 1.0 };
  const gx = sx(lim.term), hx = Math.min(R, sx(lim.term_hard ?? 1.0)), gy = sy(lim.front), hy = sy(lim.front_heur ?? 1.0);
  const fams: J[] = ORDER.map((f) => (d?.families ?? []).find((x: J) => x.family === f)).filter(Boolean);
  // one column inside the go zone: the five FLY/F49 structures between the heuristic line and the bottom, A14 last (both gates)
  const top = hy + 26, bot = B - 26, step = fams.length > 1 ? (bot - top) / (fams.length - 1) : 0;
  const cx = L + 26;
  const pos = (i: number) => ({ x: cx, y: top + i * step });
  const tr = (d?.trail ?? []).filter((p: J) => p.term != null && p.front != null);
  const now = d?.now?.term != null && d?.now?.front != null ? d.now : null;
  const line = [...tr, ...(now ? [now] : [])].map((p: J) => `${sx(p.term)},${sy(p.front)}`).join(" ");
  const nowRight = now ? sx(now.term) > R - 150 : false;
  const H_F: J | undefined = fams.find((f) => f.family === hov);
  const nFit = fams.filter((f) => f.state === "fit").length, nWait = fams.filter((f) => f.state === "wait").length;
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
        <span className={`smap-score ${nFit ? "g" : nWait ? "a" : ""}`} title="Structures the hub's rules pass right now (fit) or would pass but the Rule card says wait">{nFit} fit · {nWait} wait · {fams.length - nFit - nWait} off</span>
        {d?.account && <span className="smap-acct">{d.account}</span>}
      </div>
      {d?.status === "missing" && <div className="note">{d.why}</div>}
      {r.err && !d && <div className="note">{r.err}</div>}
      <div className="smap-plot" ref={box}>
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`}>
          <defs>
            <linearGradient id="smapBoth" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="var(--green)" stopOpacity="0.34" /><stop offset="1" stopColor="var(--green)" stopOpacity="0.12" /></linearGradient>
            <linearGradient id="smapTerm" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="var(--green)" stopOpacity="0.16" /><stop offset="1" stopColor="var(--teal)" stopOpacity="0.05" /></linearGradient>
            <linearGradient id="smapNo" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="var(--red)" stopOpacity="0.05" /><stop offset="1" stopColor="var(--red)" stopOpacity="0.2" /></linearGradient>
            <pattern id="smapHatch" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="10" stroke="var(--red)" strokeOpacity="0.12" strokeWidth="3" /></pattern>
            <filter id="smapGlow" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="4" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
          </defs>
          <rect x={L} y={T} width={R - L} height={B - T} rx="8" fill="var(--bg)" stroke="var(--line)" />
          <rect x={gx} y={T} width={hx - gx} height={B - T} fill="var(--amber)" opacity="0.06"><title>{`VIX/VIX3M ${lim.term}-${lim.term_hard ?? 1}: A14 and calendars stop; F49, put BWB, fly one size down`}</title></rect>
          <rect x={hx} y={T} width={R - hx} height={B - T} fill="url(#smapNo)" />
          <rect x={hx} y={T} width={R - hx} height={B - T} fill="url(#smapHatch)" />
          <rect x={L} y={T} width={gx - L} height={hy - T} fill="var(--amber)" opacity="0.05" />
          <rect x={L} y={hy} width={gx - L} height={gy - hy} fill="url(#smapTerm)" />
          <rect x={L} y={gy} width={gx - L} height={B - gy} fill="url(#smapBoth)" stroke="var(--green)" strokeOpacity="0.55" strokeWidth="1.5" />
          {[0.8, 1.0].map((v) => <g key={v}><line x1={sx(v)} y1={T} x2={sx(v)} y2={B} stroke="var(--line2)" /><text x={sx(v)} y={B + 17} className="smap-tx" textAnchor="middle">{v.toFixed(2)}</text></g>)}
          {[0.85, 1.05].map((v) => <g key={v}><line x1={L} y1={sy(v)} x2={R} y2={sy(v)} stroke="var(--line2)" /><text x={L - 7} y={sy(v) + 4} className="smap-tx" textAnchor="end">{v.toFixed(2)}</text></g>)}
          <line x1={gx} y1={T} x2={gx} y2={B} stroke="var(--muted)" strokeWidth="1.5" strokeDasharray="6 5" />
          <line x1={L} y1={gy} x2={R} y2={gy} stroke="var(--muted)" strokeWidth="1.5" strokeDasharray="6 5" />
          <line x1={L} y1={hy} x2={gx} y2={hy} stroke="var(--amber)" strokeOpacity="0.7" strokeWidth="1.5" strokeDasharray="2 5"><title>VIX9D = VIX: above it FLY's banner calls the front end inverted (leg-based cap for everything but A14, heuristic)</title></line>
          <text x={gx} y={B + 17} className="smap-tx gate" textAnchor="middle">{lim.term}</text>
          <text x={L - 7} y={gy + 4} className="smap-tx gate" textAnchor="end">{lim.front}</text>
          <text x={L - 7} y={hy + 4} className="smap-tx" textAnchor="end" style={{ fill: "var(--amber)" }}>1.00</text>
          <text x={(L + R) / 2} y={B + 37} className="smap-tx" textAnchor="middle">VIX / VIX3M  →  backwardation</text>
          <text x={16} y={(T + B) / 2} className="smap-tx" textAnchor="middle" transform={`rotate(-90 16 ${(T + B) / 2})`}>VIX9D / VIX  →  front stress</text>
          <text x={gx - 10} y={B - 12} className="smap-zone g" textAnchor="end">BOTH GATES</text>
          <text x={gx - 10} y={hy + 20} className="smap-zone t" textAnchor="end">TERM GATE</text>
          <text x={gx - 10} y={T + 20} className="smap-zone a" textAnchor="end">FRONT INVERTED</text>
          {hx - gx > 70 && <text x={(gx + hx) / 2} y={B - 12} className="smap-zone a" textAnchor="middle">SIZE DOWN</text>}
          <text x={R - 12} y={T + 20} className="smap-zone r" textAnchor="end">NO NEW ENTRIES</text>
          {H_F && (() => {
            const zx = sx(H_F.zone.x_max), zy = sy(H_F.zone.y_max);
            return <rect x={L + 2} y={zy} width={zx - L - 4} height={B - zy - 2} rx="6" fill="var(--blue)" fillOpacity="0.07" stroke="var(--blue)" strokeWidth="2" strokeDasharray={H_F.zone.y_basis === "rule" ? undefined : "7 5"} pointerEvents="none" />;
          })()}
          {fams.map((F, i) => {
            const { x, y } = pos(i);
            const col = ST_COL[F.state] ?? "var(--dim)";
            const lit = F.state === "fit" || F.state === "wait";
            return (
              <g key={F.family} className={`smap-fam ${lit ? "lit" : ""} ${hov === F.family ? "hov" : ""}`} opacity={lit || hov === F.family ? 1 : 0.62}
                onMouseEnter={() => setHov(F.family)} onMouseLeave={() => setHov(null)} onClick={() => openRuleCard(F.family)} style={{ cursor: "pointer" }}>
                <rect x={x - 18} y={y - 18} width={Math.min(250, gx - x)} height="36" fill="transparent" />
                {F.state === "fit" && <circle cx={x} cy={y} r="19" fill="var(--green)" opacity="0.16" />}
                <circle cx={x} cy={y} r="13" fill="none" stroke={lit ? col : "var(--muted)"} strokeWidth="2" strokeDasharray={F.placement === "rule" ? undefined : "4 3"} />
                <circle cx={x} cy={y} r="7.5" fill={lit ? col : F.state === "missing" ? "var(--neutral)" : "none"} stroke={lit ? "none" : "var(--dim)"} strokeWidth="2" filter={F.state === "fit" ? "url(#smapGlow)" : undefined} />
                {F.locked && <text x={x} y={y + 5} textAnchor="middle" fontSize="12">🔒</text>}
                {F.caution && !F.locked && <g><circle cx={x + 11} cy={y - 11} r="7" fill="var(--amber)" /><text x={x + 11} y={y - 7} textAnchor="middle" className="smap-bang">!</text></g>}
                <text x={x + 24} y={y + 1} className={`smap-nm ${F.locked ? "locked" : ""}`}>{F.label}</text>
                <text x={x + 24} y={y + 18} className="smap-tg" style={{ fill: lit ? col : F.state === "skip" ? "var(--red-text)" : "var(--muted)", opacity: lit ? 1 : 0.9 }}>
                  {F.engine && <tspan style={{ fill: ENG_COL[F.engine.state] ?? "var(--dim)", fontWeight: 700 }}>{engineShort(F.engine)}{F.short && !/^(fits now|data missing)$/.test(F.short) && F.short !== F.engine.label ? " · " : ""}</tspan>}
                  {F.engine && (F.short === F.engine.label || /^(fits now|data missing)$/.test(F.short)) ? "" : F.short}
                  {F.engine && <title>{F.engine.text}</title>}</text>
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
        {H_F && <HoverCard F={H_F} x={pos(fams.indexOf(H_F)).x} y={pos(fams.indexOf(H_F)).y} W={W} H={H} />}
      </div>
      <div className="smap-leg">
        <span><i className="lg fit" />fits</span>
        <span><i className="lg wait" />Rule card: wait</span>
        <span><i className="lg off" />skip</span>
        <span title="Ring: solid = placed by the hub's rules on both axes; dashed = rule on VIX/VIX3M, leg-based heuristic on VIX9D/VIX"><i className="lg ring" />rule <i className="lg ring dash" style={{ marginLeft: 6 }} />+ heuristic</span>
        <span title="Leg-based caution (heuristic): it never overrides a rule"><i className="lg bang">!</i>caution</span>
        <span style={{ marginLeft: "auto" }}><i className="lg now" />now + {tr.length}d</span>
      </div>
    </section>
  );
}

export function StrategyMapView() {
  return (
    <div className="smap-wrap fit">
      <StocksMap />
      <IndexMap />
    </div>
  );
}
