import { asOf } from "./asof";
import { day, money, pct, pnl, signClass } from "../ui/fmt";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { ago, arr, isNum, obj, sum, when } from "./h";
import { Card, Chip, Dot, Limit, MISSING, Stat } from "./ui";

type P = { d: J; wide: boolean; go: (s: string, sub?: string) => void; pending: number };

export function dailyTotals(d: J): { d: string; v: number | null }[] {
  const names: string[] = arr(d.pnl?.names);
  return arr(d.pnl?.days).map((r) => ({ d: r.d, v: sum(names.map((n) => r[n])) }));
}

export function Today({ d, wide, go, pending }: P) {
  const accts = arr(d.pnl?.accounts);
  const nav = sum(accts.map((a) => a.nav)), chg = sum(accts.map((a) => a.nav_change));
  const prior = sum(accts.map((a) => a.prior_nav));
  const cur = [...new Set(accts.map((a) => a.currency).filter(Boolean))];
  const days = dailyTotals(d).slice(-30);
  const weeks = arr(d.pnl?.weeks).map((w) => ({ k: w.key, v: sum(Object.values(obj(w.acct)).map((a: J) => a.end_nav)) }));
  const v = obj(d.decision?.verdict), vol = obj(d.decision?.vol), lim = obj(d.decision?.gates?.limits);
  const trades = arr(d.trades);
  const planCounts: Record<string, { n: number; act: string }> = {};
  // the hub's Session > Manage rule: a plan with priority 1-2 acts today; the rest are holds
  trades.forEach((t) => { const p = t.plan; if (p?.label && (p.pri ?? (p.act === "hold" ? 9 : 2)) <= 2) { planCounts[p.label] = { n: (planCounts[p.label]?.n ?? 0) + 1, act: p.act }; } });
  const held = obj(d.stocks?.held_counts);
  const events = [
    ...arr(d.heads?.macro).map((m) => ({ at: m.date, what: m.title, imp: m.importance, kind: "macro" })),
    ...arr(d.heads?.earnings).map((e) => ({ at: e.when, what: `${e.sym} earnings (${e.session ?? ""})`, imp: e.top ? 2 : 1, kind: "earn" })),
  ].filter((e) => e.at && new Date(e.at).getTime() > Date.now() - 3600e3).sort((a, b) => String(a.at).localeCompare(String(b.at)));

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

  const verdict = (
    <Card title="Next session" right={<span className="dim">{v.size ?? ""}</span>} className={`verdict t-${v.tone ?? "n"}`} onClick={() => go("plan", "verdict")}>
      <div className="vlabel"><Dot t={v.tone} /> {v.label ?? "No verdict from the PC"}</div>
      <p className="vwhy">{v.why ?? ""}</p>
      <div className="limits">
        <Limit label="VIX / VIX3M" value={vol.term} limit={lim.term ?? 0.9} hard={lim.term_hard ?? 1} />
        <Limit label="VIX9D / VIX" value={vol.front} limit={lim.front ?? 0.96} />
      </div>
      <div className="vix-row num">VIX {vol.vix ?? MISSING} · VIX3M {vol.vix3m ?? MISSING} · VIX9D {vol.vix9d ?? MISSING} <span className="dim">({vol.src ?? "?"})</span></div>
    </Card>
  );

  const needs = (
    <Card title="Needs you" right={<button className="plink" onClick={() => go("book", "trades")}>Trades ›</button>}>
      <div className="needs">
        {Object.entries(planCounts).sort((a, b) => b[1].n - a[1].n).slice(0, 4).map(([k, x]) => (
          <Chip key={k} t={x.act === "marks" ? "warn" : "act"} onClick={() => go("book", "trades")}>{k} ×{x.n}</Chip>
        ))}
        {(held.act ?? 0) > 0 && <Chip t="act" onClick={() => go("book", "stocks")}>Stock exits ×{held.act}</Chip>}
        {(held.review ?? 0) > 0 && <Chip t="review" onClick={() => go("book", "stocks")}>Stock reviews ×{held.review}</Chip>}
        {(held.rules ?? 0) > 0 && <Chip t="act" onClick={() => go("book", "stocks")}>Stock trade rules ×{held.rules}</Chip>}
        {arr(d.risk?.expiring).length > 0 && <Chip t="warn" onClick={() => go("book", "greeks")}>Expiring ≤7d ×{arr(d.risk?.expiring).length}</Chip>}
        {arr(d.unpriced).length > 0 && <Chip t="warn">Unpriced trades ×{arr(d.unpriced).length}</Chip>}
        {pending > 0 && <Chip t="n">Notes waiting to send ×{pending}</Chip>}
        {Object.keys(planCounts).length + (held.act ?? 0) + (held.review ?? 0) + (held.rules ?? 0) + arr(d.risk?.expiring).length + arr(d.unpriced).length + pending === 0 && <span className="dim">Nothing due: every plan says hold.</span>}
      </div>
    </Card>
  );

  const ev = (
    <Card title="Coming up" right={<button className="plink" onClick={() => go("market", "calendar")}>Calendar ›</button>} grow={wide}>
      <ul className="events">
        {events.slice(0, wide ? 6 : 3).map((e, i) => (
          <li key={i}><Dot t={e.imp >= 2 ? "act" : e.imp >= 1 ? "warn" : "n"} /><div><b>{e.what}</b><span className="dim">{when(e.at)}</span></div></li>
        ))}
        {events.length === 0 && <li className="dim">No events in the PC's feed.</li>}
      </ul>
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

  return wide ? (
    <div className="grid2">
      <div className="col">{hero}{curve}</div>
      <div className="col">{verdict}{tiles}{needs}{ev}</div>
    </div>
  ) : (
    <div className="col">{hero}{verdict}{needs}{ev}{curve}</div>
  );
}

/** Under the top bar whenever this screen shows positions, P&L or Greeks that weren't read with the copy. */
export function AsOfStrip({ d, screen }: { d: J; screen: string }) {
  const a = asOf(d, screen);
  if (!a) return null;
  return (
    <div className="psync asof warn" title={a.why ?? undefined}>
      <Dot t="warn" />
      <span>{a.at ? <><b>Positions and Greeks as of {when(a.at).split(" · ").slice(0, 2).join(", ")}</b> ({ago(a.at)})</> : <b>Some figures are missing</b>}</span>
      {!a.at && a.why && <span className="err">· {a.why}</span>}
    </div>
  );
}

export function SyncBar({ d, from, err, onRefresh, busy }: { d: J; from: string; err?: string; onRefresh: () => void; busy: boolean }) {
  const stale = d?.built ? (Date.now() - new Date(d.built).getTime()) / 3600e3 : 99;
  const t = from === "demo" ? "n" : err || stale > 26 ? "warn" : "ok";
  return (
    <div className={`psync ${t}`} onClick={onRefresh}>
      <Dot t={t} />
      <span>{from === "demo" ? "Demo data · not paired" : <>PC copy {ago(d?.built)}{d?.hub?.tws ? ` · TWS was ${d.hub.tws}` : ""}</>}</span>
      {err && <span className="err">· {err}</span>}
      <span className="spacer" />
      <span className={busy ? "spin" : ""}>↻</span>
    </div>
  );
}
