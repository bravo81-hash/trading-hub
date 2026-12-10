// Ticker detail pieces shared by the scanner drawer and the Ticker sub-tab.
import { Banner, Info, Meter, Pill, Tag, Tile, V } from "../../ui/components";
import { money, num, pct, signClass } from "../../ui/fmt";
import { ok, rangePos, signal, useGet } from "./data";
import { Err, PriceChart, Row } from "./parts";
import type { LatestBar, Pick, Replay } from "./types";

export const TV_URL = (p: Pick) => `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(p.tv_symbol || p.ticker)}`;

/** The call in one dense strip of tiles: signal, grade, levels, volume, range position, edge. */
export function PickTiles({ p, compact = false }: { p: Pick; compact?: boolean }) {
  const s = signal(p);
  const pos = rangePos(p);
  const edge = ok(p.oos_edge) ? p.oos_edge : p.edge20;
  const cols = compact ? "repeat(2, 1fr)" : "repeat(auto-fit, minmax(150px, 1fr))";
  return (
    <div style={{ display: "grid", gridTemplateColumns: cols, gap: 8 }}>
      <Tile label="Signal" value={s.label} valueClass="" info={p.one_line || undefined}
        sub={<><Pill tone={s.tone}>{p.side === "SKIP" ? "none" : p.side.toLowerCase()}</Pill>{p.tf === "W" && <Tag kind="heuristic" />} {p.when && <span className="muted">{p.when}</span>}</>} />
      <Tile label="Close" value={money(p.close)} why="no close in the scan" sub={<>{p.date?.slice(0, 10)} · <span className="muted">{p.bars_ago ? `${p.bars_ago} bars ago` : "scan's last candle"}</span></>} />
      <Tile label="Invalidation" info="The price that proves this call wrong. Close beyond it and the idea is over." value={money(p.invalidation_level)}
        why="this setup has no price level" sub={p.invalidation || undefined} />
      <Tile label="Volume vs average" info="Today's volume ÷ the 50-day average. Heavy is 1.5× or more." value={ok(p.vol_ratio) ? `${p.vol_ratio.toFixed(1)}×` : null} why="no volume ratio"
        sub={<>week {ok(p.wk_vol_ratio) ? `${p.wk_vol_ratio.toFixed(1)}×` : "—"} · {pct(p.wk_ret, true) ?? "—"} wk</>} />
      <Tile label="26-week range" info="Where the close sits between the 26-week low and high." value={pos === null ? null : `${Math.round(pos * 100)}%`} why="needs the 26-week high and low"
        sub={<>{pct(p.pct_from_hi, true) ?? "—"} from high</>} meter={pos === null ? undefined : { fill: pos, tone: pos > 0.8 ? "g" : pos < 0.2 ? "r" : "b" }} />
      <Tile label="Edge, 20 days" info="Average 20-day return after past calls like this (out-of-sample if available, else the in-sample bucket). Close-to-close, before costs, survivors only."
        value={pct(edge, true)} why="not enough finished history for this setup and size" valueClass={signClass(edge)}
        sub={<>{ok(p.oos_edge) ? `OOS n=${p.oos_n}` : `bucket n=${p.edge_n}`} <Tag kind={ok(p.oos_edge) ? "validated" : "heuristic"} /></>} />
    </div>
  );
}

/** Reasons, rules and watch notes, kept in expanders so the screen stays visual. */
export function Why({ p }: { p: Pick }) {
  const notes: [string, string][] = [...p.reasons];
  if (p.dont_chase) notes.push(["Don't chase", p.dont_chase]);
  if (p.washout_watch) notes.push(["Washout watch", p.washout_watch]);
  if (p.weekly_watch) notes.push(["Weekly watch", p.weekly_watch]);
  return (
    <div style={{ display: "grid", gap: 4 }}>
      {notes.map(([h, t]) => (
        <details key={h + t} style={{ background: "var(--panel2)", borderRadius: 8, padding: "5px 8px" }}>
          <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 12 }}>{h}</summary>
          <div className="muted" style={{ marginTop: 4, fontSize: 12 }}>{t}</div>
        </details>
      ))}
      {p.option_theme && <div className="note"><Info text="A theme to take to the Options structurer, not a trade." /> Options theme: {p.option_theme}</div>}
    </div>
  );
}

/** Chart with the bar-replay slider (G4: 0-30 bars back, causal).
 *  11 Dec 2026 (ASO audit): "0" is the scan's newest candle, not "today". On open the drawer asks TWS for the latest
 *  daily bar: a scan that is behind gets an amber "N sessions behind", TWS's newer bar is drawn (dashed), and a latest
 *  close past the invalidation gets a red warning. */
export function ReplayChart({ ticker, back, onBack, height = 300 }: { ticker: string; back: number; onBack?: (n: number) => void; height?: number }) {
  const lbG = useGet<LatestBar>(onBack ? `/api/stocks/latest-bar/${encodeURIComponent(ticker)}` : null);
  const lb = lbG.data?.status === "ok" ? lbG.data : null;
  // re-read the replay only when TWS's bar is newer than the scan (the hub just kept it), so it is drawn; an up-to-date
  // scan keeps the first read (no second replay call on every drawer open)
  const { data, err, loading } = useGet<Replay>(`/api/stocks/replay/${encodeURIComponent(ticker)}?back=${back}`, lb?.newer ? (lb.bar?.date ?? 1) : 0);
  const inv = data?.pick?.invalidation_level ?? null;
  const lastDay = data?.scan_last_bar ?? lb?.scan_last_bar ?? null;
  const liveBar = data?.bars?.find((b) => b.live) ?? (lb?.newer ? lb.bar : null);
  const behind = lb?.sessions_behind ?? null;
  return (
    <div style={{ display: "grid", gap: 6 }}>
      {lb?.beyond && lb.bar && (
        <div title="The call is broken on the newest bar. Re-run Find ideas before acting on it.">
          <Banner tone="r" title={`Latest close ${lb.bar.close.toFixed(2)} (${lb.bar.date.slice(0, 10)}${lb.forming ? ", forming" : ""}) is past the ${lb.invalidation?.toFixed(2) ?? ""} invalidation`} />
        </div>
      )}
      {lb?.stale && behind != null && behind > 0 && (
        <div title={`${liveBar ? `TWS's ${liveBar.date.slice(0, 10)} bar is drawn dashed at the right. ` : ""}Last finished session: ${lb.last_session ?? "?"}. Refresh Find ideas for a rebuilt call.`}>
          <Banner tone="a" title={`Scan candles ${behind} session${behind === 1 ? "" : "s"} behind (last ${lastDay ?? "?"})`} />
        </div>
      )}
      {onBack && (
        <Row>
          <span className="muted" style={{ fontSize: 12 }}>Replay <Info text="See the call exactly as it stood N bars ago, using only the bars up to then. 0 = the scan's newest candle (its date is shown), not necessarily today. A dashed candle is TWS's newer bar, not in the scan yet." /></span>
          <input type="range" min={0} max={30} value={back} aria-label="bars back" onChange={(e) => onBack(+e.target.value)} style={{ width: 180 }} />
          <span className="num">{back === 0 ? (lastDay ? `last candle ${lastDay}` : "last candle") : `${back} bars back`}</span>
          {back === 0 && lb && !lb.stale && <Pill tone="g">up to date</Pill>}
          {back === 0 && liveBar && <Pill tone="b">{`TWS ${liveBar.date.slice(0, 10)}${lb?.forming ? " · forming" : ""}`}</Pill>}
          {back === 0 && lbG.data?.note && <Info text={lbG.data.note} />}
          {data?.pick && back > 0 && <Pill tone={signal(data.pick).tone}>{signal(data.pick).label}</Pill>}
        </Row>
      )}
      {data && data.bars?.length ? <PriceChart bars={data.bars} invalidation={inv} height={height} />
        : <div className="muted" style={{ height, display: "grid", placeItems: "center" }}>{loading ? "Loading bars…" : <Err e={err ?? data?.note ?? "No bars for this ticker in the last scan."} />}</div>}
    </div>
  );
}

export const volFmt = (x: number | null | undefined) => (ok(x) ? `${x.toFixed(1)}×` : null);
export const capFmt = (x: number | null | undefined) => (ok(x) ? `$${num(x / 1e9, 1)}B` : null);
export { V };
