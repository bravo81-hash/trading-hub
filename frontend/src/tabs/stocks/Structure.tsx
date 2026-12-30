// G5-G9: structure cards for one chart: comparison table, payoff chart, risk tiles, notes in expanders.
import { ReactNode, useEffect, useMemo, useState } from "react";
import { Column, Info, ITabs, Pill, Table, Tag, Tile, V } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { PlaybookView, usePlaybooks } from "../strategy/Playbook";
import { ideaPrice } from "./built";
import { greek, money, num, pct, pnl } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { ivTone, liqTone, ok, smsfTone, stateTone } from "./data";
import { PayoffChart, grid } from "./parts";
import type { StructRow, Structure } from "./types";
import { LimitNote, StageCard } from "./StageCard";
import { FillLine } from "../../ui/fill";

const per = (x: number | null | undefined) => (ok(x) ? x * 100 : null);   // per-share prices -> $ per structure (x100)

const friction = (x: Structure) => pct(x.friction_pct_credit ?? x.friction_pct_width ?? x.friction_pct_debit);

/** Plain-English kind: debit or credit, from the net price. */
const netText = (s: Structure) => (ok(s.net_mid) ? `${s.net_mid >= 0 ? "debit" : "credit"} ${money(Math.abs(s.net_mid * 100))}` : null);

export function RowsTable({ rows, selected, onSelect, empty, compact }: { rows: StructRow[] | null; selected: string | null; onSelect: (r: StructRow) => void; empty?: string; compact?: boolean }) {
  const cols: Column<StructRow>[] = [
    { key: "t", label: "Ticker", render: (r) => <><b>{r.cs.ticker}</b>{r.held && <span className="tag" title="Already held (read-only positions)">held</span>}{r.manual && <span className="tag">manual</span>}</> },
    { key: "s", label: "Chart state", render: (r) => <Pill tone={stateTone(r.cs.state)}>{r.cs.state}</Pill> },
    { key: "iv", label: "IV vs HV", title: "ATM implied vol ÷ realised vol. Cheap < 0.95, rich > 1.3.", render: (r) => <><Pill tone={ivTone(r.iv.regime)}>{r.iv.regime}</Pill> <V v={ok(r.iv.ratio) ? r.iv.ratio.toFixed(2) : null} why="no implied vol" /></> },
    { key: "b", label: "Best structure", render: (r) => r.top[0] ? <span title={r.top[0].summary}>{r.top[0].name}</span> : <span className="muted" title={r.no_trade ?? "no structure passed the checks"}>{r.no_trade ? "No trade" : "none"}</span> },
    { key: "l", label: "Liquidity", render: (r) => r.top[0] ? <Pill tone={liqTone(r.top[0].liquidity)}>{r.top[0].liquidity}</Pill> : <V v={null} why="no structure built" /> },
    { key: "sm", label: "SMSF", render: (r) => r.top[0] ? <span title={r.top[0].smsf_note}><Pill tone={smsfTone(r.top[0].smsf)}>{r.top[0].smsf}</Pill></span> : <V v={null} why="no structure built" /> },
    { key: "ml", label: "Max loss", align: "r", render: (r) => <V v={money(per(r.top[0]?.max_loss))} why="no structure or no fixed maximum" /> },
    { key: "mp", label: "Max profit", align: "r", render: (r) => <V v={money(per(r.top[0]?.max_profit))} why="no structure, or the profit has no fixed cap" /> },
    { key: "rr", label: "R : R", align: "r", render: (r) => <V v={ok(r.top[0]?.rr) ? `${r.top[0].rr!.toFixed(1)} : 1` : null} why="reward-to-risk not defined" /> },
  ];
  if (compact) cols.splice(cols.findIndex((c) => c.key === "mp"), 1);
  return <div style={{ overflowX: "auto" }}><FitTable columns={cols} rows={rows} rowKey={(r) => r.cs.ticker} selected={selected} onRowClick={onSelect} empty={empty ?? "No names passed the screen."} missingWhy="structurer not run yet" /></div>;
}

function Expander({ title, children }: { title: ReactNode; children: ReactNode }) {
  return (
    <details style={{ background: "var(--panel2)", borderRadius: 8, padding: "5px 8px" }}>
      <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 12 }}>{title}</summary>
      <div className="muted" style={{ marginTop: 4, fontSize: 12, display: "grid", gap: 3 }}>{children}</div>
    </details>
  );
}

/** One chart's full set: levels strip, structure table, payoff + risk tiles for the chosen card. `page`: on a page of its own,
 * which must fit the window: the figures go under the table and the chart gets the other column; a playbook gets the full width, and Stage the wide
 * column with the figures and the stock's tiles beside it. */
export function StructureDetail({ row, account, prefer, page }: { row: StructRow; account: string; prefer?: string; page?: boolean }) {
  // `prefer`: a structure key to open on (the strategy map's clicked cell), when this ticker has one built.
  const first = () => Math.max(0, prefer ? row.top.findIndex((x) => (x as Structure).key === prefer) : 0);
  const [i, setI] = useState(first);
  useEffect(() => setI(first()), [row.cs.ticker, prefer]);
  const s = row.top[Math.min(i, Math.max(0, row.top.length - 1))] as Structure | undefined;
  // 12 Dec 2026: the structure's outside playbook (reference text) as an in-panel tab beside the payoff
  const [pane, setPane] = useState<"payoff" | "playbook" | "stage">("payoff");
  const hasPb = usePlaybooks("stocks", s?.key).rows.length > 0;
  const wide = !!page && pane === "playbook" && hasPb, staging = !!page && pane === "stage";
  const { openDrawer } = useHub();
  const cs = row.cs;
  const cols: Column<Structure>[] = useMemo(() => [
    { key: "n", label: "Structure", render: (x) => <><b>{x.name}</b>{page && x.liquidity !== "PASS" && <span className="sd-liq" title={x.liquidity_note}> <Pill tone={liqTone(x.liquidity)}>{x.liquidity}</Pill></span>}{x.estimated && <span className="tag" title="Priced by a model for the later-dated legs, not quotes">model</span>}</> },
    { key: "e", label: "Expiry", render: (x) => <span className="num" style={{ whiteSpace: "nowrap" }}>{x.expiry} <span className="dim">{x.dte}d</span></span> },
    { key: "net", label: "Net", align: "r", render: (x) => <V v={netText(x)} why="no net price" /> },
    { key: "mp", label: "Max profit", align: "r", render: (x) => <V v={money(per(x.max_profit))} why="no fixed cap" /> },
    { key: "ml", label: "Max loss", align: "r", render: (x) => <V v={money(per(x.max_loss))} why="no fixed maximum" /> },
    { key: "rr", label: "R : R", align: "r", render: (x) => <V v={ok(x.rr) ? `${x.rr.toFixed(1)} : 1` : null} why="not defined" /> },
    { key: "f", label: "Friction", align: "r", title: "Round-trip bid-ask as % of the credit for the put spread and the cash-secured put, of the width for other spreads, of the debit when there is no width", render: (x) => <V v={friction(x)} why="no quotes to price friction" /> },
    { key: "l", label: "Liquidity", render: (x) => <span title={x.liquidity_note}><Pill tone={liqTone(x.liquidity)}>{x.liquidity}</Pill></span> },
    { key: "sm", label: account.toUpperCase() === "SMSF" ? "SMSF (this account)" : "SMSF", render: (x) => <span title={x.smsf_note}><Pill tone={smsfTone(x.smsf)}>{x.smsf}</Pill></span> },
  ], [account, page]);

  const openContext = () => openDrawer({
    title: <>{cs.ticker} <Pill tone={stateTone(cs.state)}>{cs.state}</Pill></>,
    sub: <>{row.chain.source} · fetched {row.chain.fetched ?? "—"}</>,
    body: (
      <>
        <Expander title="Why this chart state">{cs.reasons.map((r) => <div key={r}>{r}</div>)}{cs.also.map((r) => <div key={r}>Also: {r}</div>)}</Expander>
        <Expander title="Implied vs realised volatility"><div>{row.iv.basis}</div></Expander>
        <Expander title="Option chain notes">{row.chain.notes.map((n) => <div key={n}>{n}</div>)}</Expander>
        {row.skipped.length > 0 && <Expander title={`Structures skipped (${row.skipped.length})`}>{row.skipped.map(([n, why]) => <div key={n}><b>{n}</b>: {why}</div>)}</Expander>}
        {row.plan.length > 0 && <Expander title="Order of preference for this state">{row.plan.map((n, k) => <div key={n}>{k + 1}. {n}</div>)}</Expander>}
      </>
    ),
  });

  const legs = s && (
    <>
      <table><thead><tr><th>Leg</th><th className="r">Bid</th><th className="r">Ask</th><th className="r">Δ</th><th className="r">IV</th></tr></thead>
        <tbody>{s.legs.map((l) => (
          <tr key={`${l.expiry}${l.strike}${l.right}`}><td>{l.qty > 0 ? "+" : "−"}{Math.abs(l.qty)} {l.expiry} {l.strike}{l.right}{l.stale && <span className="tag" title="One-sided or zero-bid quote">stale</span>}</td>
            <td className="r"><V v={num(l.bid, 2)} why="no bid" /></td><td className="r"><V v={num(l.ask, 2)} why="no ask" /></td>
            <td className="r"><V v={num(l.delta, 2)} why="no Greeks" /></td><td className="r"><V v={ok(l.iv) ? pct(l.iv * 100) : null} why="no implied vol" /></td></tr>
        ))}</tbody></table>
                  {s.tv && <a className="link" href={s.tv} target="_blank" rel="noreferrer">Open the chart in TradingView ↗</a>}
    </>
  );
  // On its own page nothing may scroll, so the long texts open in the drawer; inside the ticker's drawer they fold.
  const more: [string, ReactNode][] = s ? [
    ...(s.rules?.length > 0 ? [["Rules for this structure", s.rules.map((r) => <div key={r}>{r}</div>)] as [string, ReactNode]] : []),
    ...(s.notes?.length > 0 ? [[`Notes (${s.notes.length})`, s.notes.map((r) => <div key={r}>{r}</div>)] as [string, ReactNode]] : []),
    ["Legs and quotes", legs],
  ] : [];
  const facts = s && (
    <div>
      <div className="sd-cards" style={{ display: "grid", gap: 6, marginTop: 6 }}>
        <div className="card"><div className="note">Max loss</div><V v={pnl(ok(s.max_loss) ? -s.max_loss * 100 : null)} why="no fixed maximum" className="dn" /></div>
        <div className="card"><div className="note">Max profit</div><V v={pnl(per(s.max_profit))} why="no fixed cap" className="up" /></div>
        <div className="card"><div className="note">Breakeven</div><V v={s.breakevens?.length ? s.breakevens.map((b) => b.toFixed(2)).join(" / ") : null} why="no breakeven in range" /></div>
        <div className="card"><div className="note">Net Δ · Θ · ν</div>
          <span style={{ display: "inline-flex", gap: 6 }}>
            <V v={greek(s.greeks?.delta ?? null) ?? null} why={s.greeks_note || "no delta in the quotes"} />·
            <V v={num(s.greeks?.theta ?? null, 1) ?? null} why={s.greeks_note || "no theta in the quotes"} />·
            <V v={num(s.greeks?.vega ?? null, 1) ?? null} why={s.greeks_note || "no vega in the quotes"} />
          </span></div>
      </div>
      <div style={{ display: "grid", gap: 4, marginTop: 8 }}>
        <FillLine f={s.nat} midMaxLoss={per(s.max_loss)} />
        {page && <div className="note sd-more">Out of the table while it is narrow: R : R {ok(s.rr) ? `${s.rr.toFixed(1)} : 1` : "not defined"} · friction {friction(s) ?? "unknown"} · liquidity {s.liquidity}</div>}
        <div className="note">{s.summary} · crossing to the natural price costs {pct(s.entry_cost_pct) ?? "—"} of the width <Info text="Legs, quotes and what to check in TWS. Nothing is placed from here: the Stage tab above only makes a Stage ticket." /></div>
        {page ? <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>{more.map(([t, body]) => <button key={t} className="chip" onClick={() => openDrawer({ title: <>{cs.ticker} · {s.name}</>, sub: t, body: <div style={{ display: "grid", gap: 6, lineHeight: 1.5 }}>{body}</div> })}>{t}</button>)}</div>
          : more.map(([t, body]) => <Expander key={t} title={t}>{body}</Expander>)}
      </div>
    </div>
  );

  const one = ideaPrice({ ...row, close: cs.close, date: cs.date }, Date.now());
  const tiles = (
    <div className={page ? "tiles compact" : "tiles"}>
      <Tile label="Price" value={one.px} why="no price" sub={<><span className={one.wa ? "wa" : undefined}>{one.when}</span>{one.chart && <span className="wa">, {one.chart}</span>} · {cs.tier}</>} onClick={openContext} info="Click for the chart-state reasons, IV basis and chain notes." />
      <Tile label="Support" info="The level the 'wrong if' rule uses." value={money(cs.support)} why="no support level" sub={<>50d {money(cs.ma50) ?? "—"} · 200d {money(cs.ma200) ?? "—"}</>} />
      <Tile label="ATR(20)" info="Average true range: a typical daily move, the simple average of the last 20 days' true range (the ATR the exit rules in EXITS.md and the PV Screener use)." value={money(cs.atr)} why="no ATR" sub={<>{ok(cs.ext_atr) ? `${cs.ext_atr.toFixed(1)} ATR above the 20d` : "—"}</>} />
      <Tile label="ATM implied vol" value={pct(row.iv.iv)} why="no two-sided quotes for the at-the-money strike" sub={<>HV20 {pct(row.iv.hv20) ?? "—"} · {row.iv.regime}</>} />
      <Tile label="Earnings" value={row.chain.earnings ?? "none seen"} why="" sub={row.chain.earnings ? "check before holding through" : "none in the chain window"} />
      <Tile label="Positions" value={row.held || "not held"} why="" sub={row.held_detail.length ? row.held_detail.join(" · ") : "read-only positions"} />
    </div>
  );

  return (
    <div className="sdetail" style={{ display: "grid", gap: 10 }}>
      {!staging && tiles}
      {row.no_trade && <div className="note">No trade: {row.no_trade}</div>}
      {row.top.length > 0 && (
        <div className={`sd-grid${page ? " sd-page" : ""}${staging ? " sd-staging" : ""}`} style={grid(wide ? "minmax(0, 1fr)" : staging ? "minmax(0, 1fr) minmax(0, 1.6fr)" : "minmax(0, 1.25fr) minmax(0, 1fr)")}>
          {staging && s && <div className="panel"><div className="ph"><h3>{cs.ticker} · {s.name}</h3></div>{facts}{tiles}<LimitNote /></div>}
          {!wide && !staging && <div className="panel">
            <div className="ph"><h3>Structures<Info text="Ranked cards for this chart state and IV regime. Prices are mid quotes per 1 structure (100 shares). Click one for its payoff." /></h3></div>
            <Table columns={cols} rows={row.top} rowKey={(x) => x.key + x.expiry} selected={s ? s.key + s.expiry : null} onRowClick={(x) => setI(row.top.indexOf(x))} />
            {page && s && <div style={{ borderTop: "1px solid var(--line)", marginTop: 10, paddingTop: 4 }}>{facts}</div>}
          </div>}
          {s && (
            <div className="panel">
              <div className="ph"><h3>{s.name} {pane === "playbook" && hasPb ? "playbook" : pane === "stage" ? "to Stage" : "payoff"}<Info text="Payoff: profit or loss at the first expiry across prices. Later-dated legs use Black-Scholes, so diagonals are a model, not a quote. Playbook: the hub's rule next to an outside teacher's (reference text)." /></h3>
                <span style={{ display: "flex", gap: 6, alignItems: "center" }}><ITabs<"payoff" | "playbook" | "stage"> items={[{ id: "payoff", label: "Payoff" }, ...(hasPb ? [{ id: "playbook" as const, label: "Playbook" }] : []), { id: "stage", label: "Stage" }]} value={pane} onChange={setPane} />{s.estimated && <Tag kind="model" />}</span></div>
              {pane === "stage" ? <StageCard ticker={row.cs.ticker} card={s} account={account} page={page} /> : pane === "playbook" && hasPb ? <PlaybookView where="stocks" scope={s.key} /> : <div className="sd-pay">
              {s.payoff ? <PayoffChart x={s.payoff.x} y={s.payoff.y} spot={s.spot} breakevens={s.breakevens ?? []} height={page ? 340 : 190} fit={page} /> : <div className="muted">Payoff not available for this card.</div>}
              {!page && facts}
              </div>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
