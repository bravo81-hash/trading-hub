import { useMemo, useState } from "react";
import { day, greek, money, num, pct, pnl, signClass } from "../ui/fmt";
import { emptyText, firedNow, rulesNow } from "./asof";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { ago, arr, isNum, lots, obj, short, tradeTitle } from "./h";
import { Bullet, Card, Chip, Dot, MISSING, Paged, Pills, Sheet, Stat, useSub } from "./ui";

type P = { d: J; wide: boolean; flagged: Set<string>; onNote: (ref: string, kind?: "note" | "flag") => void };
const STEP_COLORS = ["--blue", "--teal", "--violet", "--amber", "--red"];

export function RiskGraph({ t }: { t: J }) {
  const steps = arr(t.steps);
  const [on, setOn] = useState<Set<string>>(() => new Set(steps.map((s) => s.label)));
  const xs: number[] = arr(t.levels).length ? t.levels : arr(t.xs).map((x: number) => (t.spot ?? 1) * (1 + x));
  const option = useMemo(() => ({
    grid: { left: 48, right: 18, top: 10, bottom: 24 },
    tooltip: { trigger: "axis", valueFormatter: (x: number) => pnl(x) ?? "" },
    xAxis: { type: "value", min: Math.min(...xs), max: Math.max(...xs), axisLabel: { formatter: (x: number) => num(x) } },
    yAxis: { type: "value", axisLabel: { formatter: (x: number) => (Math.abs(x) >= 1000 ? `${(x / 1000).toFixed(1)}k` : String(x)) } },
    series: steps.filter((s) => on.has(s.label)).map((s) => {
      const i = steps.indexOf(s);
      return {
        name: s.label, type: "line", data: xs.map((x, j) => [x, arr(s.ys)[j]]), lineStyle: { width: i === 0 ? 2.4 : 1.6, color: css(STEP_COLORS[i % 5]) },
        itemStyle: { color: css(STEP_COLORS[i % 5]) },
        markLine: i === 0 ? { symbol: "none", silent: true, label: { show: false }, data: [{ yAxis: 0, lineStyle: { color: css("--dim"), type: "solid" } },
          ...(isNum(t.spot) ? [{ xAxis: t.spot, lineStyle: { color: css("--amber"), type: "dashed" } }] : [])] } : undefined,
      };
    }),
  }), [t, on, xs, steps]);
  if (!steps.length) return <div className="pempty">No risk graph from the PC for this trade.</div>;
  const all = steps.map((s) => s.label);
  return (
    <div className="rg">
      <div className="rg-tog">
        {steps.map((s, i) => (
          <button key={s.label} className={on.has(s.label) ? "on" : ""} style={{ borderColor: css(STEP_COLORS[i % 5]) }}
            onClick={() => { const n = new Set(on); if (n.has(s.label)) n.delete(s.label); else n.add(s.label); setOn(n); }}>{s.label}</button>
        ))}
        <button onClick={() => setOn(new Set(all))}>All</button><button onClick={() => setOn(new Set())}>None</button>
      </div>
      <div className="rg-chart"><Chart option={option} /></div>
      <div className="dim tiny">{t.model ? "Model-priced curves (IB marks today)" : "Live marks"} · spot {num(t.spot, 1) ?? MISSING} (amber line)</div>
    </div>
  );
}

function TradeRow({ t, sel, flag, onClick }: { t: J; sel: boolean; flag: boolean; onClick: () => void }) {
  const p = obj(t.plan);
  return (
    <div className={`trow${sel ? " sel" : ""}`} onClick={onClick}>
      <div className="tr-top">
        <b>{flag && <span className="flagged">⚑</span>}{tradeTitle(t)}</b>
        <span className={`num ${signClass(t.pnl_now)}`}>{pnl(t.pnl_now) ?? MISSING}</span>
      </div>
      <Bullet value={t.total_pct} stop={p.stop} decide={p.decide} tp={p.tp} />
      <div className="tr-bot">
        <span className="dim">{short(t.name, 34)}</span>
        {p.label ? <Chip t={p.act === "marks" ? "warn" : (p.pri ?? 9) > 2 ? "ok" : "act"}>{p.label}</Chip> : <span className="dim">no plan</span>}
        <span className={`num ${signClass(t.total_pct)}`}>{pct(t.total_pct, true) ?? MISSING}</span>
      </div>
    </div>
  );
}

export function TradeDetail({ t, onNote, flagged }: { t: J; onNote: P["onNote"]; flagged: Set<string> }) {
  const p = obj(t.plan), g = obj(t.greeks);
  const [tab, setTab] = useState<"graph" | "plan" | "legs">("graph");
  return (
    <div className="tdetail">
      <div className="stats4">
        <Stat k="P&L" v={pnl(t.pnl_now)} cls={signClass(t.pnl_now)} sub={pct(t.total_pct, true)} />
        <Stat k="Margin" v={money(t.margin)} sub={lots(t.name)} />
        <Stat k="Days in" v={num(t.dit_now)} sub={t.entered ? `since ${day(t.entered)}` : undefined} />
        <Stat k="Δ / Θ" v={<>{greek(g.delta)} / {greek(g.theta)}</>} sub={`$Δ 1% ${pnl(g.dollar_delta_1pct) ?? MISSING}`} />
      </div>
      <Pills value={tab} on={setTab} options={[{ id: "graph", label: "Risk graph" }, { id: "plan", label: "Plan" }, { id: "legs", label: `Legs ${arr(t.legs).length}` }]} />
      <div className="tdetail-body">
        {tab === "graph" && <RiskGraph t={t} />}
        {tab === "plan" && (
          <div className="plan">
            {p.label ? <div className="vlabel"><Dot t={p.act === "hold" ? "ok" : "act"} /> {p.label}</div> : <div className="dim">The PC has no plan for this trade.</div>}
            {p.why && <p>{p.why}</p>}
            {p.how && <p className="dim">{p.how}</p>}
            <div className="stats4">
              <Stat k="Target" v={pct(p.tp, true)} cls="up" /><Stat k="Decide" v={pct(p.decide, true)} cls="am" />
              <Stat k="Stop" v={pct(p.stop, true)} cls="dn" /><Stat k="DTE" v={num(p.dte)} sub={p.time_dte ? `exit by ${p.time_dte} DTE` : undefined} />
            </div>
            <ul className="exits">{arr(p.exits).map((e, i) => <li key={i}>{e}</li>)}</ul>
            {p.unverified && <p className="am">P&L not verified: {t.unquoted} leg(s) on IB model prices.</p>}
          </div>
        )}
        {tab === "legs" && (
          <table className="legs num">
            <thead><tr><th>Qty</th><th>Strike</th><th>Expiry</th><th>Open</th><th>Mark</th></tr></thead>
            <tbody>{arr(t.legs).map((l, i) => (
              <tr key={i}><td className={signClass(l.qty)}>{num(l.qty, 0, true)}</td><td>{num(l.strike)}{l.right}</td><td>{day(l.expiry)}</td>
                <td>{num(l.open_price, 2)}</td><td title={l.price_src}>{num(l.mid, 2)}{l.price_src?.includes("model") ? "ᵐ" : ""}</td></tr>))}
            </tbody>
          </table>
        )}
      </div>
      <div className="tactions">
        {flagged.has(t.id) ? <span className="pbtn on">⚑ Flagged</span>
          : <button className="pbtn primary" onClick={() => onNote(t.id, "flag")}>⚑ Flag for last hour</button>}
        <button className="pbtn" onClick={() => onNote(t.id, "note")}>✎ Note</button>
      </div>
    </div>
  );
}

function Trades({ d, wide, onNote, flagged }: P) {
  const ts = arr(d.trades);
  const [acct, setAcct] = useState("All");
  const [sel, setSel] = useState<string | null>(wide && ts[0] ? ts[0].id : null);
  const accts = ["All", ...new Set(ts.map((t) => t.account).filter(Boolean))];
  const shown = ts.filter((t) => acct === "All" || t.account === acct)
    .sort((a, b) => (a.plan?.pri ?? 9) - (b.plan?.pri ?? 9) || (a.total_pct ?? 0) - (b.total_pct ?? 0));
  const cur = ts.find((t) => t.id === sel);
  const list = (
    <div className="col fill">
      <div className="rowx"><Pills value={acct} on={setAcct} options={accts.map((a) => ({ id: a, label: a }))} />
        <span className="dim tiny">{ts.length > 0 && <>{shown.length} trades · {pnl(shown.reduce((s, t) => s + (t.pnl_now ?? 0), 0))}</>}</span></div>
      <Paged items={shown} rowH={74} render={(t) => <TradeRow key={t.id} t={t} sel={t.id === sel} flag={flagged.has(t.id)} onClick={() => setSel(t.id)} />} empty={emptyText(d, "risk/trades", "No open trades.")} />
    </div>
  );
  if (wide) return <div className="split">{list}<Card title={cur ? cur.name : "Pick a trade"} grow>{cur && <TradeDetail t={cur} onNote={onNote} flagged={flagged} />}</Card></div>;
  return <>{list}<Sheet open={!!cur} onClose={() => setSel(null)} title={cur ? tradeTitle(cur) : ""}>{cur && <TradeDetail t={cur} onNote={onNote} flagged={flagged} />}</Sheet></>;
}

function Greeks({ d, wide }: P) {
  const by = arr(d.risk?.by_ticker).filter((x) => x.t);
  const tot = obj(d.risk?.totals);
  const bar = (key: string, title: string) => (
    <Card title={title} grow>
      <Chart option={{
        grid: { left: 2, right: 8, top: 6, bottom: 2, containLabel: true }, tooltip: { trigger: "axis", valueFormatter: (x: number) => num(x, 1) ?? "" },
        xAxis: { type: "category", data: by.map((x) => x.t), axisLabel: { interval: 0, rotate: by.length > 8 ? 45 : 0, fontSize: 9 } },
        yAxis: { type: "value" },
        series: [{ type: "bar", data: by.map((x) => ({ value: x[key], itemStyle: { color: (x[key] ?? 0) >= 0 ? css("--green") : css("--red"), borderRadius: 2 } })) }],
      }} />
    </Card>
  );
  const exp = arr(d.risk?.expiring);
  return (
    <div className={wide ? "grid2" : "col fill"}>
      <div className="col fill">
        <Card><div className="stats4">
          <Stat k="Day P&L" v={pnl(tot.daily_pnl)} cls={signClass(tot.daily_pnl)} />
          <Stat k="Unrealised" v={pnl(tot.unrealized_pnl)} cls={signClass(tot.unrealized_pnl)} />
          <Stat k="Theta / day" v={pnl(tot.theta)} cls={signClass(tot.theta)} />
          <Stat k="Vega" v={pnl(tot.vega)} />
        </div>{arr(tot.missing_greeks).length > 0 && <div className="dim tiny">No Greeks from IBKR for {arr(tot.missing_greeks).join(", ")}</div>}</Card>
        {bar("daily_pnl", "Day P&L by ticker")}
        {bar("delta", "Delta by ticker")}
      </div>
      {wide ? <div className="col fill">{bar("theta", "Theta by ticker")}{bar("vega", "Vega by ticker")}
        <Card title={`Expiring within 7 days · ${exp.length}`}>{exp.map((e, i) => <div key={i} className="kv"><span>{e.account} {e.underlying} {num(e.strike)}{e.right} ×{num(e.qty)}</span><b>{e.dte}d · Δ {greek(e.delta)}</b></div>)}{!exp.length && <span className="dim">None</span>}</Card></div> : null}
    </div>
  );
}

function WhatIf({ d, wide }: P) {
  const b = obj(d.book), w = obj(b.what_if);
  const xs = arr(b.xs);
  const ivs = arr(w.ivs), sds = arr(w.sds), grid = arr(w.grid);
  const cells: [number, number, number][] = [];
  grid.forEach((row: number[], i: number) => arr(row).forEach((v: number, j: number) => cells.push([j, i, v])));
  const vals = cells.map((c) => c[2]).filter(isNum);
  const m = Math.max(1, ...vals.map(Math.abs));
  /** The whole book's change from now at a move, on today's curve (nearest point). */
  const near = (x: number) => xs.reduce((b0: number, v: number, i: number) => (Math.abs(v - x) < Math.abs(xs[b0] - x) ? i : b0), 0);
  const at = (x: number) => { const a = arr(b.total?.today)[near(x)], z = arr(b.total?.today)[near(0)]; return xs.length && isNum(a) && isNum(z) ? a - z : null; };
  const wk = arr(b.week?.dated)[near(0)], td = arr(b.total?.today)[near(0)];
  const flat = isNum(wk) && isNum(td) ? wk - td : null;
  const curve = (
    <Card title="Whole book vs SPX move" right={<span className="dim">{b.n_trades ?? MISSING} trades · model</span>} grow>
      <Chart option={{
        grid: { left: 2, right: 8, top: 22, bottom: 2, containLabel: true }, tooltip: { trigger: "axis", valueFormatter: (x: number) => pnl(x) ?? "" },
        legend: { top: 0, right: 0, itemWidth: 14 },
        xAxis: { type: "category", data: xs.map((x: number) => `${(x * 100).toFixed(0)}%`), axisLabel: { interval: Math.ceil(xs.length / 6) } },
        yAxis: { type: "value", axisLabel: { formatter: (x: number) => `${Math.round(x / 1000)}k` } },
        series: [
          { name: "Today", type: "line", data: arr(b.total?.today), itemStyle: { color: css("--blue") }, lineStyle: { color: css("--blue") }, areaStyle: { opacity: 0.08 },
            markLine: { symbol: "none", silent: true, label: { show: false }, data: [{ yAxis: 0, lineStyle: { color: css("--dim"), type: "solid" } }] } },
          ...(arr(b.week?.dated).length ? [{ name: `In ${b.week.days} days`, type: "line", data: b.week.dated, itemStyle: { color: css("--violet") }, lineStyle: { color: css("--violet"), type: "dashed" } }] : []),
        ],
      }} />
    </Card>
  );
  const heat = (
    <Card title={`What-if: ${w.horizon_days ?? 1}-day SPX move × IV change`} right={<span className="dim">SPX {num(w.spx)} · VIX {num(w.vix, 1)}</span>} grow>
      {cells.length ? <Chart option={{
        grid: { left: 2, right: 6, top: 6, bottom: 2, containLabel: true },
        tooltip: { formatter: (p: J) => `${ivs[p.value[1]]?.label ?? ""}, ${sds[p.value[0]]} SD: ${pnl(p.value[2])}` },
        xAxis: { type: "category", data: sds.map((s: number, i: number) => `${s > 0 ? "+" : ""}${s} SD\n${num(arr(w.spx_levels)[i])}`), axisLabel: { fontSize: 9 } },
        yAxis: { type: "category", data: ivs.map((x: J) => x.label) },
        visualMap: { show: false, min: -m, max: m, inRange: { color: [css("--red"), css("--panel2"), css("--green")] } },
        series: [{ type: "heatmap", data: cells, label: { show: true, fontSize: 10, color: css("--text"), formatter: (p: J) => (Math.abs(p.value[2]) >= 1000 ? `${(p.value[2] / 1000).toFixed(1)}k` : Math.round(p.value[2])) } }],
      }} /> : <div className="pempty">{emptyText(d, "risk/book", "No what-if grid in the PC copy.")}</div>}
    </Card>
  );
  const tiles = (
    <Card><div className="stats4">
      <Stat k={`Worst in ±10%`} v={pnl(b.worst?.pnl)} cls="dn" sub={isNum(b.worst?.move) ? `at ${pct(b.worst.move * 100, true, 0)}` : undefined} />
      <Stat k="−5% move" v={pnl(at(-0.05))} cls={signClass(at(-0.05))} sub="today" />
      <Stat k="+5% move" v={pnl(at(0.05))} cls={signClass(at(0.05))} sub="today" />
      <Stat k="Flat 7 days" v={pnl(flat)} cls={signClass(flat)} sub="model" />
    </div></Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{tiles}{curve}</div><div className="col fill">{heat}</div></div> : <div className="col fill">{tiles}{curve}{heat}</div>;
}

function Ladder({ r }: { r: J }) {
  const pts = [["20d", r.ma20], ["50d", r.ma50], ["200d", r.ma200]].filter((p) => isNum(p[1])) as [string, number][];
  if (isNum(r.line) && !pts.some((p) => Math.abs(p[1] - r.line) / r.line < 0.005)) pts.push(["line", r.line]);
  const all = [...pts.map((p) => p[1]), r.close].filter(isNum);
  if (!all.length) return null;
  const lo = Math.min(...all), hi = Math.max(...all), span = hi - lo || 1;
  const x = (v: number) => `${4 + ((v - lo) / span) * 92}%`;
  return (
    <div className="ladder">
      {pts.map(([k, v], i) => {
        const clash = pts.slice(0, i).some((p) => Math.abs(p[1] - v) / span < 0.08);
        return <i key={k} className={k === "line" ? "line" : ""} style={{ left: x(v) }}>{!clash && <em>{k}</em>}</i>;
      })}
      {isNum(r.close) && <b style={{ left: x(r.close) }} />}
    </div>
  );
}

const CLOSE_WORD: Record<string, string> = { early: "before the close", undated: "time unknown", forming: "today, still open" };
const RULE_TONE: Record<string, string> = { fired: "act", soon: "warn", ok: "n", missing: "n" };
const prices = (xs: unknown) => (arr(xs).length ? arr(xs).map((x) => num(x as unknown as number, arr(xs).length > 1 ? 0 : 2)).join(" / ") : null);

/** One held trade: P&L and breakeven with past rolls in, then the hub's exit rules, fired ones first. */
function Stand({ t, d }: { t: J; d: J }) {
  const be = prices(t.breakeven), open = prices(t.breakeven_open), none = t.breakeven_none;
  const { checks, old } = rulesNow(t, d.stocks?.marks_at, d, Date.now());
  const model = t.breakeven_model ? (old ? "model, old volatility" : "model") : undefined;
  return (
    <div className="stand">
      <div className="tr-top"><b>{t.shape}</b><span className="dim tiny">{t.account} · {num(t.dte)} days left{isNum(t.long_dte) ? `, long leg ${num(t.long_dte)}` : ""}</span></div>
      {t.legs && <div className="dim tiny">{t.legs}</div>}
      <div className="stats3">
        <Stat k="Total P&L" v={pnl(t.pnl)} cls={signClass(t.pnl)} sub={old && isNum(t.pnl) ? "old prices" : isNum(t.pnl_pct) ? `${pct(t.pnl_pct, true, 0)} of margin` : undefined} />
        <Stat k="Already realised" v={pnl(t.realised)} cls={signClass(t.realised)} />
        <Stat k="Breakeven" v={none ? none.short : be} sub={none ? undefined : be && open && be !== open ? `${open} before rolls` : model} />
      </div>
      {none && <div className="dim tiny">{none.text}.</div>}
      {!none && !be && !t.why && <div className="dim tiny">No breakeven: the later leg has no TWS volatility.</div>}
      {t.why && <div className="am tiny">No P&L: {t.why}.</div>}
      {old && <div className="am tiny">Profit rules not checked: {old}.</div>}
      <ul className="rules">{checks.map((c) => <li key={c.id}><Dot t={RULE_TONE[c.state]} /><span>{c.text}</span></li>)}</ul>
    </div>
  );
}

export function HeldSheet({ r, d, onNote, flagged }: { r: J; d: J; onNote: P["onNote"]; flagged: Set<string> }) {
  const [k, setK] = useState(0);
  const ts = arr(r.trades), t = ts[Math.min(k, ts.length - 1)];
  const warns = [...arr(r.flags), ...arr(r.warnings)];
  const [tab, setTab] = useState<"stand" | "warn">("stand");
  return (
    <div className="col">
      <div className="rowx"><Chip t={r.status}>{r.label ?? r.status}</Chip><span className="dim tiny">{r.why}</span></div>
      {r.early && <div className="am tiny">{r.early}</div>}
      <Pills value={tab} on={setTab} options={[{ id: "stand", label: "Where it stands" }, { id: "warn", label: "Warnings", n: warns.length }]} />
      {tab === "stand" && <>
        {ts.length > 1 && <Pills value={String(ts.indexOf(t))} on={(v) => setK(Number(v))} options={ts.map((x, i) => ({ id: String(i), label: x.shape }))} />}
        {t ? <Stand t={t} d={d} /> : <div className="pempty">{d.stocks?.trades_why ?? "No open option trade on this ticker in the ONE report."}</div>}
        {t && <div className="dim tiny">The hub's own rules, judgement not backtested{d.stocks?.marks_at ? ` · prices ${ago(d.stocks.marks_at)}` : ""}{t.delayed ? ", not live" : ""}</div>}
      </>}
      {tab === "warn" && (warns.length ? <ul className="rules">{warns.map((w, i) => <li key={i}><Dot t={w.level === "missing" ? "n" : "act"} /><span>{w.text}</span></li>)}</ul>
        : <div className="pempty">No earnings, ex-dividend or in-the-money put warnings.</div>)}
      <span className="spacer" />
      <div className="tactions">{flagged.has(r.ticker) ? <span className="pbtn on">⚑ Flagged</span> : <button className="pbtn primary" onClick={() => onNote(r.ticker, "flag")}>⚑ Flag for last hour</button>}
        <button className="pbtn" onClick={() => onNote(r.ticker, "note")}>✎ Note</button></div>
    </div>
  );
}

function Stocks({ d, wide, onNote, flagged }: P) {
  const [sel, setSel] = useState<string | null>(null);
  const rows = arr(d.stocks?.held);
  const order: Record<string, number> = { act: 0, review: 1, hold: 2 };
  rows.sort((a, b) => (order[a.status] ?? 3) - (order[b.status] ?? 3));
  const cur = rows.find((r) => r.ticker === sel);
  const fired = (r: J) => arr(r.trades).filter((t) => firedNow(t, d.stocks?.marks_at, d, Date.now())).length;
  const warns = (r: J) => arr(r.flags).length + arr(r.warnings).filter((w) => w.level === "warn").length;
  const counts = Object.entries(obj(d.stocks?.held_counts)).filter(([k]) => k !== "warn" && k !== "rules");
  return (
    <div className="col fill">
      <div className="rowx">{counts.map(([k, v]) => <Chip key={k} t={k}>{k} {String(v)}</Chip>)}<span className="dim tiny">{d.stocks?.held_at ?? ""}</span></div>
      <Paged items={rows} rowH={wide ? 96 : 104} cols={wide ? 2 : 1} render={(r) => (
        <div key={r.ticker} className={`srow s-${r.status}`} role="button" onClick={() => setSel(r.ticker)}>
          <div className="tr-top"><b>{flagged.has(r.ticker) && <span className="flagged">⚑</span>}{r.ticker}</b><Chip t={r.status}>{r.label ?? r.status}</Chip><span className="num">{num(r.close, 2)}{CLOSE_WORD[r.close_kind] && <span className={`tiny ${r.close_kind === "forming" ? "dim" : "am"}`}> {CLOSE_WORD[r.close_kind]}</span>}</span></div>
          <Ladder r={r} />
          <div className="sfoot">
            {fired(r) > 0 && <Chip t="act">Rule fired</Chip>}
            {warns(r) > 0 && <Chip t="warn">⚠ {warns(r)}</Chip>}
            <span className={`dim tiny ${fired(r) || warns(r) ? "one" : "clamp2"}`}>{arr(r.structures).join(", ")} · {r.why}</span>
          </div>
        </div>
      )} empty={emptyText(d, "stocks/held-plans", "No held stock or ETF positions.")} />
      <div className="dim tiny">{d.stocks?.held_basis ?? ""}</div>
      <Sheet open={!!cur} onClose={() => setSel(null)} title={cur?.ticker ?? ""}>{cur && <HeldSheet key={cur.ticker} r={cur} d={d} onNote={onNote} flagged={flagged} />}</Sheet>
    </div>
  );
}

export const BOOK = ["trades", "greeks", "whatif", "stocks"] as const;

export function Book(p: P) {
  const [s, setSub] = useSub("book", BOOK);
  return (
    <div className="screen">
      <Pills value={s} on={setSub} options={[{ id: "trades", label: "Trades", n: arr(p.d.trades).length }, { id: "greeks", label: "Greeks" }, { id: "whatif", label: "What-if" }, { id: "stocks", label: "Stocks", n: obj(p.d.stocks?.held_counts).act }]} />
      {s === "trades" && <Trades {...p} />}
      {s === "greeks" && <Greeks {...p} />}
      {s === "whatif" && <WhatIf {...p} />}
      {s === "stocks" && <Stocks {...p} />}
    </div>
  );
}
