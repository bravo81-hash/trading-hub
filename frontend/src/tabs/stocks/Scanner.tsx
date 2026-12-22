// G1 / G13 / G16: the scanner. Regime strip, run controls, list pills, dense table with sparklines, click for detail.
import { useMemo, useState } from "react";
import { Banner, Column, Info, Meter, Panel, Pill, SubTabs, Tag, Tile, V } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { money, num, pct, signClass } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { PickTiles, ReplayChart, TV_URL, Why } from "./Detail";
import { LISTS, ListId, Fresh, ok, rangePos, regimeTone, signal } from "./data";
import { Check, Err, Row, Seg, Spark, TextBox } from "./parts";
import type { Pick, Scan, Universes } from "./types";

export type ScanParams = { mode: string; lists: string[]; use_defaults: boolean; pasted: string; force: boolean; r2000: boolean; demo: boolean; extra_text: Record<string, string> };

type Sort = "signal" | "vol" | "wk" | "az";
const RANK: Record<string, number> = { long: 0, bear: 1, dc: 2, wash: 3, wk: 4, none: 5, index: 6 };

export function Scanner(p: {
  scan: Scan | null; err: string | null; universes: Universes | null; busy: boolean; msg: string | null; list: ListId; setList: (l: ListId) => void;
  onRun?: (q: ScanParams) => void; selected: string | null; onPick: (t: string) => void; onFull: (t: string) => void;
}) {
  const { scan } = p;
  const { openDrawer } = useHub();
  const [mode, setMode] = useState("auto");
  const [chosen, setChosen] = useState<Record<string, boolean> | null>(null);
  const [pasted, setPasted] = useState("");
  const [files, setFiles] = useState<Record<string, string>>({});   // G13: TradingView watchlist exports, name -> text
  const addFiles = async (fl: FileList | null) => {
    const add: Record<string, string> = {};
    for (const f of Array.from(fl ?? []).slice(0, 5)) if (f.size < 500_000) add[f.name.replace(/\.(txt|csv)$/i, "")] = await f.text();
    setFiles((x) => ({ ...x, ...add }));
  };
  const [force, setForce] = useState(false);
  const [r2000, setR2000] = useState(true);
  const [q, setQ] = useState("");
  const [size, setSize] = useState("all");
  const [hideHeld, setHideHeld] = useState(false);
  const [sort, setSort] = useState<Sort>("signal");

  const lists = p.universes ? Array.from(new Set([...p.universes.default_lists, ...Object.keys(p.universes.watchlists)])) : [];
  const on = (n: string) => (chosen ? !!chosen[n] : !!p.universes?.default_lists.includes(n));
  const run = (demo: boolean) => p.onRun?.({ mode, lists: [...lists.filter(on), ...Object.keys(files)], use_defaults: false, pasted, force, r2000, demo, extra_text: files });

  const picks = scan?.picks ?? [];
  const counts = useMemo(() => Object.fromEntries(LISTS.map((l) => [l.id, picks.filter(l.pick).length])) as Record<ListId, number>, [picks]);
  const sizes = useMemo(() => Array.from(new Set(picks.map((x) => x.size).filter(Boolean))).sort(), [picks]);
  const rows = useMemo(() => {
    const L = LISTS.find((l) => l.id === p.list) ?? LISTS[5];
    const t = q.trim().toUpperCase();
    const r = picks.filter((x) => L.pick(x) && (!t || x.ticker.includes(t)) && (size === "all" || x.size === size) && !(hideHeld && x.held));
    const key: Record<Sort, (a: Pick, b: Pick) => number> = {
      signal: (a, b) => RANK[signal(a).kind] - RANK[signal(b).kind] || b.score - a.score || (b.vol_ratio ?? 0) - (a.vol_ratio ?? 0),
      vol: (a, b) => (b.vol_ratio ?? 0) - (a.vol_ratio ?? 0),
      wk: (a, b) => (b.wk_ret ?? -1e9) - (a.wk_ret ?? -1e9),
      az: (a, b) => a.ticker.localeCompare(b.ticker),
    };
    return [...r].sort(key[sort]);
  }, [picks, p.list, q, size, hideHeld, sort]);

  const openPick = (x: Pick) => {
    p.onPick(x.ticker);
    const s = signal(x);
    openDrawer({
      title: <>{x.ticker} <Pill tone={s.tone}>{s.label}</Pill></>,
      sub: <>{x.size} · {x.lists || "scan list"} · <a className="link" href={TV_URL(x)} target="_blank" rel="noreferrer">TradingView ↗</a></>,
      body: (
        <>
          <ReplayChart ticker={x.ticker} back={0} height={230} />
          <PickTiles p={x} compact />
          <Why p={x} />
          <Row>
            <button className="btn" onClick={() => p.onFull(x.ticker)}>Full view + options →</button>
            {x.held ? <Pill tone="b">held · {x.held}</Pill> : x.held === null ? <span className="note">held status missing: positions not loaded</span> : null}
          </Row>
        </>
      ),
    });
  };

  const regime = scan?.regime;
  const cols: Column<Pick>[] = [
    { key: "t", label: "Ticker", render: (x) => <b>{x.ticker}</b> },
    { key: "sp", label: "60 days", render: (x) => <Spark vals={x.spark} />, title: "Last 60 daily closes" },
    { key: "sig", label: "Signal", render: (x) => { const s = signal(x); return <><Pill tone={s.tone}>{s.label}</Pill>{x.grade && x.grade !== "-" && <span className="tag">grade {x.grade}</span>}{x.tf === "W" && <span className="tag">weekly</span>}</>; } },
    { key: "why", label: "Why", render: (x) => <span title={x.one_line || x.skip_reason} style={{ display: "inline-block", maxWidth: 300, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", verticalAlign: "bottom", color: "var(--muted)" }}>{x.one_line || x.skip_reason || "—"}</span> },
    { key: "c", label: "Close", align: "r", render: (x) => <V v={money(x.close)} why="no close" /> },
    { key: "v", label: "Vol ×", align: "r", title: "Volume vs the 50-day average", render: (x) => <V v={ok(x.vol_ratio) ? `${x.vol_ratio.toFixed(1)}×` : null} why="no volume ratio" className={ok(x.vol_ratio) && x.vol_ratio >= 1.5 ? "up" : ""} /> },
    { key: "w", label: "Week", align: "r", render: (x) => <V v={pct(x.wk_ret, true)} why="no weekly return" className={signClass(x.wk_ret)} /> },
    { key: "r", label: "26w range", title: "Close between the 26-week low (left) and high (right)", render: (x) => { const r = rangePos(x); return r === null ? <V v={null} why="needs the 26-week high and low" /> : <span style={{ display: "inline-block", width: 70 }}><Meter fill={r} tone={r > 0.8 ? "g" : r < 0.2 ? "r" : "b"} /></span>; } },
    { key: "rs", label: "RS", align: "r", title: "Relative strength percentile vs SPY in this scan", render: (x) => <V v={num(x.rs_pct, 0)} why="no relative strength" /> },
    { key: "sz", label: "Size", render: (x) => <span className="muted">{x.size}</span> },
    { key: "e", label: "Edge 20d", align: "r", title: "Average 20-day return after past calls like this", render: (x) => { const e = ok(x.oos_edge) ? x.oos_edge : x.edge20; return <V v={pct(e, true)} why="not enough finished history" className={signClass(e)} />; } },
    { key: "h", label: "Held", render: (x) => (x.held === null ? <V v={null} why="positions not loaded: held badges are missing, not 'none held'" /> : x.held ? <span title={x.held}><Pill tone="b">held</Pill></span> : <span className="dim">·</span>) },
  ];

  const idx = regime?.indexes ?? {};
  return (
    <>
      <div className="tiles compact">
        <Tile label="Regime" info={(regime?.lean ? `${regime.lean} ` : "") + "Heuristic. Index trend, volatility and breadth in one read."} value={regime?.label ?? null} why="run a scan to read the regime"
          valueClass={regime ? { g: "up", r: "dn", a: "", b: "", n: "" }[regimeTone(regime.label)] : ""}
          sub={regime ? <>VIX {num(regime.vix?.level, 1) ?? "—"} · 1y rank {pct(regime.vix?.pct_rank_1y, false, 0) ?? "—"}</> : undefined} />
        {["SPY", "QQQ", "IWM"].map((s) => (
          <Tile key={s} label={`${s} today`} info={`Close vs the 50- and 200-day averages; then distribution days (heavy selling) in the last 25 sessions. Information only.`}
            value={idx[s] ? pct(idx[s].chg_pct, true) : null} why="index not in the scan" valueClass={signClass(idx[s]?.chg_pct)}
            sub={idx[s] ? <>50d {pct(idx[s].vs50, true, 0)} · 200d {pct(idx[s].vs200, true, 0)} · {idx[s].dist_days}d</> : undefined} />
        ))}
        {LISTS.slice(0, 4).map((l) => (
          <Tile key={l.id} label={l.label} info={l.info} value={scan ? String(counts[l.id]) : null} why="no scan yet" onClick={() => p.setList(l.id)}
            valueClass={l.id === "long" && counts.long ? "up" : ""} sub={p.list === l.id ? "showing" : "click to show"} />
        ))}
      </div>

      {scan?.sources_used?.includes("DEMO") && <Banner tone="a" title="Demo data">Synthetic bars for a tidy demonstration, not market data. Nothing here reflects a real price or a real signal.</Banner>}
      {scan?.notes?.filter((n) => !/PVS_DEMO/.test(n)).length ? <div className="note clip1" style={{ flexShrink: 0 }} title={scan.notes.filter((n) => !/PVS_DEMO/.test(n)).join("\n")}>Scan notes: {scan.notes.filter((n) => !/PVS_DEMO/.test(n)).join(" · ")}</div> : null}
      <Err e={p.err} title="Scan not loaded" />

      {p.onRun && <Panel title="Run a scan" info="Reads daily bars (TWS first, free sources as backup) and applies the price-volume rules. Look-only: it reads data and never places an order."
        right={<span style={{ display: "flex", gap: 6, alignItems: "center" }}><Fresh src="tws" label="TWS" /><Fresh src="stocks_bars" label="Bars" /></span>}>
        <Row gap={14}>
          <Seg items={[{ id: "auto", label: "Auto", title: "TWS if connected, else free sources" }, { id: "tws", label: "TWS only" }, { id: "free", label: "Free sources" }]} value={mode as "auto"} onChange={setMode} />
          <details>
            <summary className="muted" style={{ cursor: "pointer", fontSize: 12 }}>Lists ({lists.filter(on).length}/{lists.length || 0})</summary>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap", padding: "6px 0" }}>
              {lists.map((n) => <Check key={n} checked={on(n)} onChange={(v) => setChosen({ ...Object.fromEntries(lists.map((l) => [l, on(l)])), [n]: v })}>{n}{p.universes?.watchlists[n] ? <span className="dim"> {p.universes.watchlists[n]}</span> : null}</Check>)}
            </div>
          </details>
          <TextBox label="paste tickers" value={pasted} onChange={setPasted} placeholder="Paste tickers: NVDA AMD …" width={190} />
          <label className="btn" title="TradingView watchlist export (.txt or .csv); scanned as its own list">
            TradingView export…<input type="file" accept=".txt,.csv" multiple hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
          </label>
          {Object.keys(files).map((n) => <Pill key={n} tone="b">{n} <span role="button" title="Remove" style={{ cursor: "pointer" }}
            onClick={() => setFiles((x) => { const y = { ...x }; delete y[n]; return y; })}>×</span></Pill>)}
          <Check checked={r2000} onChange={setR2000} title="Add the liquid Russell 2000 slice (rebuilt from iShares)">Russell 2000 slice</Check>
          <Check checked={force} onChange={setForce} title="Ignore cached bars and download everything again">Re-download all</Check>
          <span className="spacer" />
          {scan && <span className="note">{scan.n_tickers} tickers · {scan.primary} · {scan.secs}s · {scan.at}</span>}
          <button className="btn" disabled={p.busy} onClick={() => run(false)}>{p.busy ? "Scanning…" : "Run scan"}</button>
          <button className="btn amb" disabled={p.busy} onClick={() => run(true)} title="Synthetic bars, no network, no TWS. For trying the screens.">Demo scan</button>
        </Row>
        {p.msg && <div className="note" style={{ marginTop: 6 }}>{p.msg}</div>}
      </Panel>}

      <Panel title="Ideas" info="The rules: a heavy-volume 26-week breakout or 50-day reclaim is a long; light-volume breakouts are 'don't chase'; heavy selling into lows is a washout watch, never a short."
        right={<Fresh src="stocks_bars" label="Bars" />}>
        <Row gap={14}>
          <SubTabs items={LISTS.map((l) => ({ id: l.id, label: l.label, badge: counts[l.id] }))} value={p.list} onChange={p.setList} />
          <span className="spacer" />
          <TextBox label="filter ticker" value={q} onChange={setQ} placeholder="Ticker…" width={90} />
          <Seg items={[{ id: "all", label: "Any size" }, ...sizes.map((s) => ({ id: s, label: s }))]} value={size} onChange={setSize} />
          <Check checked={hideHeld} onChange={setHideHeld}>Hide held</Check>
          <select className="chip" aria-label="sort" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>{([["signal", "Sort: signal"], ["vol", "Sort: volume ×"], ["wk", "Sort: week"], ["az", "Sort: A–Z"]] as [Sort, string][]).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        </Row>
        <div style={{ marginTop: 8, overflowX: "auto" }}>
          <FitTable key={`${p.list}/${sort}`} columns={cols} rows={scan ? rows : null} rowKey={(x) => x.ticker} selected={p.selected} onRowClick={openPick}
            empty={scan ? "Nothing in this list for the current filters." : "No scan yet. Run a scan or a demo scan above."} missingWhy="no scan run yet" />
        </div>
        {scan?.evidence?.label && <div className="note" style={{ marginTop: 6 }}><Tag kind="validated" /> Edge figures use walk-forward evidence from {scan.evidence.label}, generated {scan.evidence.generated}. Survivor-biased, close-to-close, before costs.</div>}
      </Panel>
    </>
  );
}
