// "Today's plan", the page before his hour (C32): where the day is, how near each trade is to its target or stop, and what a move before the last
// hour would set off. Nothing here has to be done yet. Distances come from each trade's own plan, moves from the hub's model (heuristic).
import { useMemo } from "react";
import { useHub } from "../shell/context";
import { Missing, Tag } from "../ui/components";
import { useGet, type J } from "../tabs/market/data";
import { useToday } from "../tabs/today/ctx";
import { tradeAt } from "../tabs/today/list";
import { near, wouldHit } from "./logic";
import { Events, Room } from "./Ok";

const MOVES: [string, number][] = [["Down 5%", -0.05], ["Down 3%", -0.03], ["Up 2%", 0.02], ["Up 4%", 0.04]];
const mel = (hm: string | null | undefined, et: string, melb: string) => {      // New York clock to Melbourne, by the difference between the two clocks now
  if (!hm) return null;
  const m = (s: string) => { const x = s.match(/(\d+):(\d+)\s*(AM|PM)?/i); return x ? (+x[1] % (x[3] ? 12 : 24)) * 60 + +x[2] + (/pm/i.test(x[3] ?? "") ? 720 : 0) : 0; };
  const t = (m(hm) + m(melb) - m(et) + 2880) % 1440, h = Math.floor(t / 60);
  return `${h % 12 || 12}:${String(t % 60).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
};

export function Before({ man, fresh, passing, first }: { man: J | null; fresh: { ok: boolean; text: string }; passing: number | null; first: { label: string; go: () => void } | null }) {
  const { shell, account, refreshTick } = useHub(), { go } = useToday(), heads = useGet("/api/desk/heads"), c = shell?.clock;
  const rows = useMemo<J[]>(() => [...(man?.due ?? []), ...(man?.hold ?? [])].filter((r: J) => account === "All" || r.account === account), [man, account]), list = near(rows), due = ((man?.due ?? []) as J[]).filter((r) => (account === "All" || r.account === account) && (!r.log || r.log.status === "open")).length;
  const ids = rows.map((r) => r.id).filter(Boolean).join(","), g = useGet(ids ? `/api/risk/mixed?ids=${encodeURIComponent(ids)}&live=true` : null, refreshTick), parts: J[] | null = g.data?.status === "ok" ? g.data.parts : null;
  const past = list.filter((n) => n.room < 0).length, live = c?.elapsed != null, share = 100 * (c?.elapsed ?? 0), mins = (s: string) => +s.split(":")[0] * 60 + +s.split(":")[1], hour = c?.start && c.close ? (100 * (mins(c.start) - 570)) / (mins(c.close) - 570) : 85;
  const spot = (l: number, name: string, sub: string | null, cls: string) => <div className={cls} style={{ left: `${l}%` }}><i /><b>{name}</b><span>{sub}</span></div>;
  const at = (hm: string | null | undefined) => { const x = shell && mel(hm, shell.et, shell.melbourne); return x ?? ""; };
  return (
    <>
      <div className="dk-stack">
        <section className="panel dk-okp"><h2>{!man ? "Reading your trades…" : due ? `${due} trade${due > 1 ? "s" : ""} will probably need you` : "Nothing needs you so far"}</h2>
          <p className="muted">{past ? `${past} ${past > 1 ? "are" : "is"} past a target or a stop already. That waits for your hour.` : man ? "Nothing is past a target or a stop." : ""}</p>
          {c?.start && c.close ? <div className="dk-day"><div className="bar"><i style={{ left: `${hour}%`, right: 0 }} /></div>
            {spot(0, "Open", at("9:30"), "")}{live && share > 9 && share < hour - 9 && spot(share, "Now", shell ? mel(shell.et, shell.et, shell.melbourne) : "", "now")}{spot(hour, "Your hour", at(c.start), "yours")}{spot(100, "Close", at(c.close), "end")}<em>Melbourne time</em></div> : <p className="muted">No US session today.</p>}
        </section>
        <div className="dk-pair">
          <section className="panel dk-rows"><div className="ph"><h3>How close each trade is</h3><Tag kind="heuristic" /></div><div className="dk-list">{list.slice(0, 9).map((n) => <div key={n.key}><span><button className="plain clip1" onClick={() => go(tradeAt(n.key))}>{n.name}</button></span><b className={{ g: "up", r: "dn", a: "wa", b: "bl", n: "" }[n.tone]}>{n.text}</b></div>)}
            {!list.length && <p className="muted">{man ? "No trade with a target or stop has a price yet." : "Loading…"}</p>}{list.length > 9 && <p className="muted">And {list.length - 9} further away</p>}</div></section>
          <section className="panel dk-rows"><div className="ph"><h3>If the market moves first</h3><Tag kind="heuristic" /></div><div className="dk-list">{MOVES.map(([l, m]) => { const w = parts && wouldHit(rows, parts, g.data!.xs, m), s = w?.stops.length ?? 0, t = w?.targets.length ?? 0; return <div key={l} title={w ? [...w.stops.map((x) => `${x}: past its stop`), ...w.targets.map((x) => `${x}: past its target`)].join("\n") || "No trade passes its stop or target" : ""}><span>{l}</span><b className={!w ? "" : s ? "dn" : t ? "up" : "muted"}>{!w ? <Missing why={g.err ?? g.data?.why ?? "not worked out yet"} /> : [s ? `${s} stop${s > 1 ? "s" : ""} hit` : "", t ? `${t} target${t > 1 ? "s" : ""} hit` : ""].filter(Boolean).join(", ") || "nothing new"}</b></div>; })}</div>
            <h3>Next two days</h3><Events d={heads.data} err={heads.err} n={3} /></section>
        </div>
      </div>
      <section className="panel dk-act"><h3>Get ready now</h3><p className="muted dk-say">Do the thinking early. A trade you skip with a note stays skipped, and prices are read again in your hour.</p>
        <div className="dk-list"><div><span><b className={fresh.ok ? "up" : "wa"}>{fresh.ok ? "✓" : "!"}</b> <button className="plain" onClick={() => go("today/data")}>Readings</button></span><b className={fresh.ok ? "muted" : "wa"}>{fresh.text}</b></div>
          <div><span><b className={!man ? "muted" : due ? "wa" : "up"}>{!man ? "?" : due ? "!" : "✓"}</b> Trades to decide</span><b className={due ? "wa" : "muted"}>{man ? due || "none" : "…"}</b></div>
          <div><span><b className="bl">+</b> <button className="plain" onClick={() => go("today/new")}>New trades</button></span><b className={passing ? "bl" : "muted"}>{passing == null ? <Missing why="not scored yet" /> : passing ? `${passing} pass so far` : "none pass"}</b></div></div>
        <Room accts={account === "All" ? (shell?.accounts ?? []).filter((a) => a !== "All") : [account]} />
        <div className="dk-foot"><button className="go wide" disabled={!first} onClick={first?.go}>{first ? `Look at ${first.label}` : "Nothing to look at yet"}</button></div></section>
    </>
  );
}
