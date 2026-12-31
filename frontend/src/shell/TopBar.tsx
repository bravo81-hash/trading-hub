// The top bar: the four areas, what waits for him, the account, and the only clock in the hub.
import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Badge } from "../ui/components";
import { num, pct } from "../ui/fmt";
import { AREAS, type AreaId } from "./nav";
import { useLine } from "./useLine";
import type { Shell } from "./types";

type Unconfirmed = NonNullable<Shell["unconfirmed_closes"]>[number];
const UNCONFIRMED_NOTE = "A move this big is either a bad print or a real crash; until the next close confirms it, this day is left out of charts, realised vol and backtests. Check it in TWS.";

/** One line per index, with 2-dp levels and 1-dp percents, then the shared explanation. */
function unconfirmedTitle(rows: Unconfirmed[]): string {
  return [...rows.map((u) => `${u.symbol} closed ${num(u.close, 2)} on ${u.date}, ${pct(u.change_pct, true)} from ${num(u.prev, 2)}.`), "", UNCONFIRMED_NOTE].join("\n");
}
const unconfirmedLabel = (rows: Unconfirmed[]) => (rows.length === 1 ? `⚠ ${rows[0].symbol} ${pct(rows[0].change_pct, true)} unconfirmed`
  : rows.length <= 3 ? `⚠ ${rows.map((u) => u.symbol).join(", ")} unconfirmed` : `⚠ ${rows.length} unconfirmed`);

/** Fixed tooltip, so the bar does not clip it and the type can be 14px (a native title is too small). */
function TipChip({ className, label, tip }: { className: string; label: string; tip: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  function open() {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    const maxW = Math.min(520, window.innerWidth - 16);
    setPos({ top: r.bottom + 8, left: Math.max(8, Math.min(r.left, window.innerWidth - maxW - 8)) });
  }
  return (
    <>
      <span ref={ref} className={className} tabIndex={0} onMouseEnter={open} onMouseLeave={() => setPos(null)} onFocus={open} onBlur={() => setPos(null)} aria-describedby={pos ? "unconfirmed-tip" : undefined}>{label}</span>
      {pos && createPortal(<div id="unconfirmed-tip" role="tooltip" className="statusbar-tip" style={{ top: pos.top, left: pos.left }}>{tip}</div>, document.body)}
    </>
  );
}

const hm = (m: number) => (m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : `${m} min`);

/** The one clock: what matters next (the close, the last hour) with its countdown, then both times. */
function Clock({ shell }: { shell: Shell | null }) {
  if (!shell) return <span className="hub-clock dn">Hub not reachable</span>;
  const w = shell.clock, left = w?.minutes_left ?? null, to = w?.minutes_to_start ?? null;
  const last = shell.session === "last_hour";
  const head = left != null && last ? <><b className="num">{hm(left)}</b> to the close</> : to != null && shell.session === "open" ? <>last hour in <b className="num">{hm(to)}</b></>
    : shell.session === "pre" ? "before the open" : shell.session === "post" ? "after the close" : shell.session === "open" && left != null ? <><b className="num">{hm(left)}</b> to the close</> : "market closed";
  return (
    <span className={`hub-clock ${last ? "last" : ""}`} title={w?.close ? `The close is ${w.close} ET, ${w.close_mel} in Melbourne. The last hour starts at ${w.start} ET.` : "No session today"}>
      <span className="hc-h">{head}</span><span className="hc-t num">{shell.et} ET · {shell.melbourne} Melb</span>
      {w?.elapsed != null && <i style={{ width: `${100 * w.elapsed}%` }} />}
    </span>
  );
}

/** What is wrong with the hub itself, on the bar of both layouts. */
export function Warnings({ shell, onGo }: { shell: Shell | null; onGo: (at: string) => void }) {
  const unconfirmed = shell?.unconfirmed_closes ?? [], prep = useLine().line?.prep;
  return (
    <>
      {unconfirmed.length > 0 && <TipChip className="chip unconfirmed" label={unconfirmedLabel(unconfirmed)} tip={unconfirmedTitle(unconfirmed)} />}
      {prep?.phase === "part" && <button className="chip warn" onClick={() => onGo("today/data")} title={prep.text}>⚠ Not all ready</button>}
      {(shell?.twin?.warn || (shell?.twin?.left && !shell.twin.left.seen)) && <button className="chip warn" onClick={() => onGo("system/computers")} title={shell.twin.warn ?? "The other computer went off before it had sent everything"}>⚠ {shell.twin.warn ? "Copy not sent" : "Check what stayed behind"}</button>}
      {shell && !shell.configured && <span className="chip warn" title="Copy settings.example.yaml to settings.local.yaml and fill in account IDs">Not configured</span>}
    </>
  );
}

export function TopBar({ area, shell, account, setAccount, badges, onGo, onSearch, onTheme, onNew }: { area: AreaId | null; shell: Shell | null; account: string; setAccount: (a: string) => void;
  badges: Record<string, number>; onGo: (at: string) => void; onSearch: () => void; onTheme: () => void; onNew: () => void }) {
  const tickets = badges.stage ?? 0;
  const count: Partial<Record<AreaId, number>> = { today: badges.session, book: badges.alerts, ideas: badges.market, review: badges.review };
  const tip: Partial<Record<AreaId, string>> = { today: "open trades need a decision today, over all accounts", book: "of your own alerts came true", ideas: "market alerts", review: "closed trades waiting for their review" };
  return (
    <header className="top">
      <span className="brand">◆ Trading Hub</span>
      {AREAS.filter((a) => a.id !== "system").map((a) => (
        <button key={a.id} className={area === a.id ? "tab on" : "tab"} onClick={() => onGo(a.id)} title={`${a.say}${count[a.id] ? `\n${count[a.id]} ${tip[a.id]}` : ""}\ng then ${a.key}`}>
          {a.label}<Badge n={count[a.id]} hot={a.id === "today"} />
        </button>
      ))}
      <span className="spacer" />
      {tickets > 0 && <button className="stage on" onClick={() => onGo("today/stage")} title="Tickets made with Send to Stage that wait for your confirm">▲ {tickets} on Stage</button>}
      <Warnings shell={shell} onGo={onGo} />
      <button className="search" onClick={onSearch} title="Find any screen by name or by what it is for">⌕ Find… <span className="kbd">Ctrl K</span></button>
      <select className="chip acct" value={account} onChange={(e) => setAccount(e.target.value)} title="Account (key a goes to the next one)" aria-label="account">
        {(shell?.accounts?.length ? ["All", ...shell.accounts] : [account]).map((a) => <option key={a} value={a}>{a === "All" ? "All accounts" : a}</option>)}
      </select>
      <Clock shell={shell} />
      <button className={area === "system" ? "gear on" : "gear"} onClick={() => onGo("system")} title="System: settings, data sources, phone, guide" aria-label="System">⚙</button>
      <button className="chip" style={{ marginLeft: 10 }} onClick={onNew} title="The same hub in its new layout: Desk, Book, Find, Market and Log. You stay on this page and can switch back at any moment.">New look</button>
      <button className="gear" onClick={onTheme} title="Dark / light" aria-label="Dark or light">◐</button>
    </header>
  );
}
