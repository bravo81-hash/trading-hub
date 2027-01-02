// Today on the phone, the same three questions as on the PC: what needs me, go or no-go, what is coming. The list is the PC's
// list for the last hour; a flag from here joins it there (todo.ts). Nothing on the phone trades.
import { useState } from "react";
import { day, money, pct, pnl, signClass } from "../ui/fmt";
import { emptyText } from "./asof";
import { HeldSheet } from "./Book";
import { DipDetail } from "./Dips";
import { TradeDetail } from "./Trade";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { arr, isNum, obj, sum, tradeTitle, when } from "./h";
import { cameTrue } from "./OwnAlerts";
import { GoNoGo } from "./Ideas";
import { Events } from "./Market";
import { todo, Todo } from "./todo";
import { TurnPage, turnOf } from "./Turn";
import { turnItem } from "../tabs/today/turned";
import { Card, Chip, Dot, Limit, MISSING, Paged, Pills, Sheet, Stat, useSub } from "./ui";

export type P = { d: J; wide: boolean; go: (s: string, sub?: string) => void; flagged: Set<string>; onNote: (ref: string, kind?: "note" | "flag") => void; onOwn: () => void };

export function dailyTotals(d: J): { d: string; v: number | null }[] {
  const names: string[] = arr(d.pnl?.names);
  return arr(d.pnl?.days).map((r) => ({ d: r.d, v: sum(names.map((n) => r[n])) }));
}

const titleOf = (x: Todo) => (x.kind === "trade" ? tradeTitle(x.ref) : x.kind === "dip" ? `${x.id} dip` : x.id);

/** What is coming, the next one first. */
export function nextEvents(d: J): { at: string; what: string; imp: number; kind: string }[] {
  return [
    ...arr(d.heads?.macro).map((m) => ({ at: m.date, what: m.title, imp: m.importance, kind: "macro" })),
    ...arr(d.heads?.earnings).map((e) => ({ at: e.when, what: `${e.sym} earnings (${e.session ?? ""})`, imp: e.top ? 2 : 1, kind: "earn" })),
  ].filter((e) => e.at && new Date(e.at).getTime() > Date.now() - 3600e3).sort((a, b) => String(a.at).localeCompare(String(b.at)));
}

/** The cards about money: net value and its days, the book in four figures, and the year. */
export function moneyCards(d: J, wide: boolean, go: P["go"]) {
  const accts = arr(d.pnl?.accounts);
  const nav = sum(accts.map((a) => a.nav)), chg = sum(accts.map((a) => a.nav_change));
  const prior = sum(accts.map((a) => a.prior_nav));
  const cur = [...new Set(accts.map((a) => a.currency).filter(Boolean))];
  const days = dailyTotals(d).slice(-30);
  const weeks = arr(d.pnl?.weeks).map((w) => ({ k: w.key, v: sum(Object.values(obj(w.acct)).map((a: J) => a.end_nav)) }));

  const hero = (
    <Card className="hero" title={`Net liquidation${cur.length === 1 ? ` · ${cur[0]}` : ""}`} right={<span className="dim">session {day(d.pnl?.session) ?? MISSING}</span>}>
      <div className="hero-row">
        <div>
          <div className="big num">{money(nav) ?? MISSING}</div>
          <div className={`num ${signClass(chg)}`}>{pnl(chg) ?? MISSING} <span className="dim">{prior && chg != null ? pct((chg / prior) * 100, true, 2) : ""} on the day</span></div>
        </div>
        <div className="hero-spark">
          <Chart option={{
            grid: { left: 0, right: 0, top: 4, bottom: 0 }, xAxis: { type: "category", show: false, data: days.map((x) => x.d) },
            yAxis: { type: "value", show: false }, tooltip: { trigger: "axis", valueFormatter: (x: number) => pnl(x) ?? "" },
            series: [{ type: "bar", data: days.map((x) => ({ value: x.v, itemStyle: { color: (x.v ?? 0) >= 0 ? css("--green") : css("--red"), borderRadius: 2 } })) }],
          }} />
        </div>
      </div>
      <div className="acct-row">
        {accts.map((a) => (
          <div key={a.alias} className="acct">
            <span>{a.alias}</span><b className="num">{money(a.nav) ?? MISSING}</b>
            <em className={`num ${signClass(a.nav_change)}`}>{pnl(a.nav_change) ?? MISSING}</em>
          </div>
        ))}
      </div>
    </Card>
  );

  const curve = (
    <Card title={wide ? "Book NAV, 52 weeks" : "Book NAV, 52 wk"} grow right={<span className="dim">{weeks.length ? `${day(weeks[0].k)} → now` : ""}</span>}>
      <Chart option={{
        grid: { left: 46, right: 8, top: 8, bottom: 20 }, tooltip: { trigger: "axis", valueFormatter: (x: number) => money(x) ?? "" },
        xAxis: { type: "category", data: weeks.map((w) => w.k), axisLabel: { formatter: (s: string) => day(s)?.slice(4) ?? s } },
        yAxis: { type: "value", scale: true, axisLabel: { formatter: (x: number) => `${Math.round(x / 1000)}k` } },
        series: [{ type: "line", data: weeks.map((w) => w.v), smooth: true, areaStyle: { opacity: 0.12 }, lineStyle: { color: css("--blue") }, itemStyle: { color: css("--blue") } }],
      }} />
    </Card>
  );

  const risk = obj(d.risk), cap = obj(d.capital), tot = obj(risk.totals);  // Greeks from IBKR, as on the Greeks tab
  const tiles = (
    <Card title="Book" onClick={() => go("book", "greeks")}>
      <div className="stats4">
        <Stat k="Theta / day" v={pnl(tot.theta)} cls={signClass(tot.theta)} sub="IBKR" />
        <Stat k="Market +1%" v={pnl(tot.move_up_1pct)} cls={signClass(tot.move_up_1pct)} sub={isNum(tot.move_down_1pct) ? `−1%: ${pnl(tot.move_down_1pct)}` : undefined} />
        <Stat k="Margin used" v={money(cap.margin)} />
        <Stat k="Worst headroom" v={pct(risk.worst_headroom_pct)} cls={(risk.worst_headroom_pct ?? 100) < 25 ? "dn" : ""} />
      </div>
    </Card>
  );
  return { hero, tiles, curve };
}

function Do({ d, wide, go, flagged, onNote, onOwn }: P) {
  const v = obj(d.decision?.verdict), vol = obj(d.decision?.vol), lim = obj(d.decision?.gates?.limits);
  const list = todo(d, flagged);
  const [sel, setSel] = useState<Todo | null>(null);
  const [turn, setTurn] = useState(false), turned = turnItem(turnOf(d), "All", new Set());
  const events = nextEvents(d), { hero, tiles, curve } = moneyCards(d, wide, go);

  const verdict = (
    <Card title="Go / no-go" right={<button className="plink">Checks ›</button>} className={`verdict t-${v.tone ?? "n"}`} onClick={() => go("today", "check")}>
      <div className="vlabel"><Dot t={v.tone} /> {v.label ?? "No verdict from the PC"}{v.size && <span className="dim tiny">{v.size}</span>}</div>
      <p className={wide ? "vwhy" : "vwhy two"}>{v.why ?? ""}</p>
      {wide && <div className="limits">
        <Limit label="VIX / VIX3M" value={vol.term} limit={lim.term ?? 0.9} hard={lim.term_hard ?? 1} />
        <Limit label="VIX9D / VIX" value={vol.front} limit={lim.front ?? 0.96} />
      </div>}
    </Card>
  );

  const own = cameTrue(d), expiring = arr(d.risk?.expiring).length, unpriced = arr(d.unpriced).length;
  const needs = (
    <Card title={`Needs you${list.length ? ` · ${list.length}` : ""}`} right={<button className="plink" onClick={() => go("book", "trades")}>All trades ›</button>} grow>
      <Paged items={list} rowH={52} render={(x) => (
        <div key={`${x.kind}-${x.id}`} className="need" onClick={() => setSel(x)}>
          <div className="tr-top"><b>{titleOf(x)}</b><Chip t={x.tone}>{x.label}</Chip>
            {x.kind !== "dip" && <button className={x.flagged ? "flagb on" : "flagb"} aria-label={x.flagged ? "Flagged for the last hour" : "Flag for the last hour"} disabled={x.flagged} onClick={(e) => { e.stopPropagation(); onNote(x.id, "flag"); }}>⚑</button>}</div>
          <div className="tr-bot"><span className="dim">{x.why}</span>{x.kind === "trade" && <span className={`num ${signClass(x.pnl)}`}>{pnl(x.pnl) ?? MISSING}</span>}</div>
        </div>
      )} empty={emptyText(d, "risk/trades", emptyText(d, "risk/plans", "Nothing due: every plan says hold."))} />
      {(turned || own > 0 || expiring > 0 || unpriced > 0) && <div className="needs">
        {turned && <Chip t={turned.pill?.tone === "r" ? "act" : turned.pill?.tone === "a" ? "warn" : "n"} onClick={() => setTurn(true)}>{turned.label}: {turned.why}</Chip>}
        {own > 0 && <Chip t="act" onClick={onOwn}>🔔 {own} of your alerts came true</Chip>}
        {expiring > 0 && <Chip t="warn" onClick={() => go("book", "greeks")}>{expiring} expiring within 7 days</Chip>}
        {unpriced > 0 && <Chip t="warn">{unpriced} without a price</Chip>}
      </div>}
    </Card>
  );

  const ev = (
    <Card className="nextev" onClick={() => go("today", "events")}>
      {events[0] ? <><Dot t={events[0].imp >= 2 ? "act" : "warn"} /><b>{events[0].what}</b><span className="dim tiny">{when(events[0].at).split(" · ").slice(0, 2).join(" · ")}</span></> : <span className="dim">No events in the PC's feed.</span>}
      <span className="spacer" /><button className="plink">Events ›</button>
    </Card>
  );

  const turnSheet = <Sheet open={turn} onClose={() => setTurn(false)} title="Did the market turn?"><TurnPage d={d} wide={false} rows={6} onTrade={(r) => { const x = list.find((y) => y.id === (r.kind === "shares" ? r.underlying : String(r.id))); setTurn(false); if (x) setSel(x); else go("book", "trades"); }} /></Sheet>;
  const it = sel && list.find((x) => x.kind === sel.kind && x.id === sel.id);
  const sheet = (
    <Sheet open={!!it} onClose={() => setSel(null)} title={it ? titleOf(it) : ""}>
      {it?.kind === "trade" && <TradeDetail key={it.id} t={it.ref} d={d} onNote={onNote} flagged={flagged} />}
      {it?.kind === "dip" && <DipDetail r={it.ref} />}
      {it?.kind === "stock" && <HeldSheet r={it.ref} d={d} onNote={onNote} flagged={flagged} />}
    </Sheet>
  );

  return wide ? (
    <div className="grid2">
      <div className="col fill">{verdict}{needs}{ev}</div>
      <div className="col fill">{hero}{tiles}{curve}</div>
      {sheet}{turnSheet}
    </div>
  ) : (
    <div className="col fill">{verdict}{needs}{ev}{hero}{sheet}{turnSheet}</div>
  );
}

export const TODAY = ["do", "check", "events"] as const;

export function Today(p: P) {
  const [s, set] = useSub("today", TODAY);
  return (
    <div className="screen">
      <Pills value={s} on={set} options={[{ id: "do", label: "To do", n: todo(p.d, p.flagged).length }, { id: "check", label: "Go / no-go" }, { id: "events", label: "Events" }]} />
      {s === "do" && <Do {...p} />}
      {s === "check" && <GoNoGo d={p.d} wide={p.wide} />}
      {s === "events" && <Events d={p.d} wide={p.wide} />}
    </div>
  );
}
