// One context strip under the status bar on every tab (Grok's 6 Dec audit, Bhavik chose the mock): regime, big-move
// signals, readiness, VIX/VIX3M, event risk and stress. It replaces the tile rows Market, Desk and Session repeated.
// Click a cell for its detail. Missing readings show as missing, never as calm.
import type { ReactNode } from "react";
import { Missing, Tag } from "../ui/components";
import { day, num, pct } from "../ui/fmt";
import { go, useRoute } from "../ui/route";
import { TabRefresh } from "./Refresh";
import { BigMoveDetail, ReadinessDetail, RegimeDetail } from "../tabs/market/Strip";
import { J, bandTone, sizeLabel, sizeTone, unknownSize, useGet } from "../tabs/market/data";
import { useHub } from "./context";

const CLS: Record<string, string> = { g: "up", r: "dn", a: "wa", n: "", b: "" };

/** 11 Dec 2026 (freshness audit): each reading says how old it is: "live" (green) or the date of its newest daily bar. */
type AsOf = { live?: boolean; date?: string | null; time?: string | null; behind?: number | null } | null;
const asofText = (a: AsOf) => (!a ? null : a.live ? "live" : a.time ? a.time : a.date ? (day(a.date) ?? a.date).replace(/^\w{3} /, "") : null);

function Cell({ label, tag, value, cls, sub, why, onClick, asof }: { label: string; tag?: "heuristic" | "validated"; value: ReactNode; cls?: string; sub?: ReactNode; why: string; onClick?: () => void; asof?: AsOf }) {
  const at = asofText(asof ?? null);
  const late = !asof?.live && (asof?.behind ?? 0) > 0;   // 11 Dec: a reading one or more sessions behind the last finished session turns amber
  const tip = [typeof sub === "string" ? sub : null, at ? (asof?.live ? "Live reading" : `As of ${asof?.date ?? asof?.time}`) : null,
    late ? `${asof?.behind} session${asof?.behind === 1 ? "" : "s"} behind the last finished session. Refresh the Market tab to update it.` : null].filter(Boolean).join("\n");
  return (
    <button className="cx" onClick={onClick} title={tip || undefined}>
      <span className="cx-l">{label}{tag && <> <Tag kind={tag} /></>}{at && <span className={`cx-at ${asof?.live ? "live" : late ? "late" : ""}`}>{at}</span>}</span>
      <span className={`cx-v ${cls ?? ""}`}>{value ?? <Missing why={why} />}</span>
      {sub != null && <span className="cx-s">{sub}</span>}
    </button>
  );
}

/** The family sizes under the day's verdict, e.g. "A14 stand aside · Fly quarter". One size per family, everywhere. */
function todaySub(d: J): string {
  const open: string[] = d.verdict?.open ?? [];
  const cards: J[] = d.cards ?? [];
  const shown = (open.length ? cards.filter((c) => open.includes(c.id)) : cards.filter((c) => c.state !== "none"))
    .slice(0, 3).map((c) => `${c.label}${c.size ? ` ${String(c.size).replace(/ size$/i, "").toLowerCase()}` : ""}`);
  return shown.join(" · ") || (d.verdict?.why ?? "");
}

export function ContextStrip() {
  const { openDrawer, account } = useHub();
  const route = useRoute();
  const reg = useGet("/api/market/regime");
  const rd = useGet("/api/market/readiness");
  const hd = useGet("/api/desk/heads");
  const dc = useGet(`/api/decision?account=${encodeURIComponent(account)}`);   // 11 Dec: the one verdict every tab shows
  const d = dc.data, V = d?.vol;
  const b = reg.data?.banner, big = reg.data?.big_move, r = rd.data, h = hd.data;
  const unk = (big?.signals ?? []).filter((s: J) => s.on === null).length;
  const on = (big?.signals ?? []).filter((s: J) => s.on).map((s: J) => s.id);
  const band = r?.ivts_band;
  const ev = h?.score, st = h?.stress;
  const ra = reg.data?.asof, va = r?.asof;
  const etTime = (ts: unknown) => {   // heads-up stamps UTC; show ET
    const t = ts ? new Date(String(ts)) : null;
    return t && !isNaN(+t) ? `${t.toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hour12: false })} ET` : null;
  };
  return (
    <div className="ctx">
      <Cell label="Today" value={d?.verdict?.label} why={dc.err ?? "decision not built yet"} cls={d ? CLS[d.verdict?.tone ?? "n"] : undefined}
        sub={d ? todaySub(d) : undefined} onClick={() => go("session", "check")}
        asof={V ? (V.src === "live" ? { live: true } : { date: V.asof }) : null} />
      <Cell label="Regime" tag="heuristic" value={b?.label} why={reg.err ?? "no SPY/QQQ/IWM bars yet"}
        cls={b ? ({ green: "up", red: "dn", amber: "wa" } as Record<string, string>)[b.tone] : undefined}
        sub={b ? `${b.points >= 0 ? "+" : ""}${b.points} pts · ${b.lean.split(":")[0]}` : undefined} asof={b ? { date: ra?.banner, behind: ra?.behind?.banner } : null}
        onClick={b ? () => openDrawer({ title: "Regime banner", sub: "heuristic tally (PV)", body: <RegimeDetail b={b} /> }) : () => go("market", "spy")} />
      <Cell label="Big-move" tag="validated" why={reg.err ?? "no SPX/VIX history yet"}
        value={big ? `${big.n_on} of ${big.signals.length - unk} on` : null} cls={big?.strong_cluster ? "dn" : big?.cluster ? "wa" : undefined}
        asof={big ? { date: ra?.big_move ?? big.as_of, behind: ra?.behind?.big_move } : null}
        sub={big ? (on.length ? on.join(" · ") : `base rate ${pct(big.base_rate_pct)}`) + (unk ? ` · ${unk} can't check` : "") : undefined}
        onClick={big ? () => openDrawer({ title: "Big-move signals", sub: "validated · SPX >3% in 3 sessions", body: <BigMoveDetail b={big} /> }) : undefined} />
      <Cell label="Readiness" value={r ? sizeLabel(r.size) : null} why={rd.err ?? "no VIX conditions yet"} cls={r ? CLS[sizeTone(r.size)] : undefined}
        asof={r ? { date: va?.closes ?? r.date, behind: va?.behind?.closes } : null}
        sub={r ? (unknownSize(r.size) ? "can't check" : `5% drop odds ${pct(r.risk, false, 0)} (usual ${pct(r.base, false, 0)})`) : undefined}
        onClick={r ? () => openDrawer({ title: "Trade readiness", sub: `as of ${r.date}`, body: <ReadinessDetail r={r} /> }) : undefined} />
      <Cell label="VIX / VIX3M" value={num(V?.term ?? r?.ivts, 3)} why={dc.err ?? rd.err ?? "no VIX3M yet"}
        cls={band ? CLS[bandTone(band.band)] : undefined}
        sub={V?.vix != null ? `VIX ${num(V.vix, 2)} / ${num(V.vix3m, 2)}${band?.label ? ` · ${band.label}` : ""}` : band?.label}
        onClick={() => go("market", "vol")}
        asof={V?.src ? (V.src === "live" ? { live: true } : { date: V.asof, behind: va?.behind?.vol }) : r ? (va?.vol_live ? { live: true } : { date: va?.vol ?? r.date, behind: va?.behind?.vol }) : null} />
      <Cell label="Event risk" why={hd.err ?? "heads-up not fetched yet"} value={ev ? ev.level.charAt(0).toUpperCase() + ev.level.slice(1) : null}
        cls={ev ? ({ red: "dn", amber: "wa", green: "up" } as Record<string, string>)[ev.level] : undefined}
        sub={ev?.why?.[0]} onClick={() => go("session", "brief")} asof={h?.ts ? { time: etTime(h.ts) } : null} />
      <Cell label="Stress" why={hd.err ?? "no SPX history yet"} value={st?.n == null ? null : `${st.n} of ${st.of}`}
        cls={st ? ({ red: "dn", amber: "wa", calm: "up" } as Record<string, string>)[st.level] : undefined}
        sub={st?.n == null ? undefined : `above ${st.pct}% of the last year`} onClick={() => go("session", "brief")} />
      <a className="cx-more" onClick={() => go("market")}>Market →</a>
      <span className="cx-rf"><TabRefresh tab={route.tab} sub={route.sub} account={account} /></span>
    </div>
  );
}
