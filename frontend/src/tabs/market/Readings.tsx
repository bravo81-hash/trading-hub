// The market in one row, on top of every Market page: today's verdict, regime, big-move signals, readiness, VIX/VIX3M,
// event risk and stress. It sat on every tab until 23 Dec 2026, when the data line took that place. Click a cell for its
// detail. Missing readings show as missing, never as calm.
import type { ReactNode } from "react";
import { Missing } from "../../ui/components";
import { day, num, pct } from "../../ui/fmt";
import { go } from "../../ui/route";
import { BigMoveDetail, ReadinessDetail, RegimeDetail } from "./Strip";
import { J, bandTone, sizeLabel, sizeTone, unknownSize, useGet } from "./data";
import { useHub } from "../../shell/context";

const CLS: Record<string, string> = { g: "up", r: "dn", a: "wa", n: "", b: "" };

/** 11 Dec 2026 (freshness audit): each reading says how old it is: "live" (green) or the date of its newest daily bar. */
/** 13 Dec (sync audit #4/#16): the visible stamp is always a date ("11 Dec") or "live"; a read time goes in the tooltip
 *  with its day ("read Fri 11 Dec 17:27 ET"). A bare 17:27 next to an 08:17 clock read like a future time. */
type AsOf = { live?: boolean; date?: string | null; time?: string | null; stamp?: string | null; behind?: number | null } | null;
/** VIX with the quotes: "live" only when TWS says so and the reading is fresh, else when it was read (BUG-170). */
const volAsof = (v: { said?: string | null }): AsOf => (!v.said || v.said === "live" ? { live: true } : { time: v.said });
const asofText = (a: AsOf) => (!a ? null : a.live ? "live" : a.date ? (day(a.date) ?? a.date).replace(/^\w{3}\s/, "") : a.time ? a.time : null);

function Cell({ label, tag, value, cls, sub, why, onClick, asof, wide }: { label: string; tag?: "heuristic" | "validated"; value: ReactNode; cls?: string; sub?: ReactNode; why: string; onClick?: () => void; asof?: AsOf; wide?: boolean }) {
  const at = asofText(asof ?? null);
  const late = !asof?.live && (asof?.behind ?? 0) > 0;   // 11 Dec: a reading one or more sessions behind the last finished session turns amber
  // 13 Dec (sync audit #4): one line of value + a date that is never clipped; the sub-text and the evidence tag live in the tooltip
  const tip = [typeof value === "string" ? `${label}: ${value}` : null, typeof sub === "string" ? sub : null,
    tag ? (tag === "validated" ? "Validated (backtest)" : "Heuristic") : null,
    at ? (asof?.live ? "Live reading" : asof?.stamp ? `Read ${asof.stamp}` : `As of ${asof?.date ?? asof?.time}`) : null,
    late ? `${asof?.behind} session${asof?.behind === 1 ? "" : "s"} behind the last finished session. Press Refresh to update it.` : null].filter(Boolean).join("\n");
  return (
    <button className={`cx${wide ? " wide" : ""}`} onClick={onClick} title={tip || undefined}>
      <span className="cx-l"><span className="cx-n">{label}{tag && <i className={`cx-tg ${tag}`} aria-label={tag} />}</span>{at && <span className={`cx-at ${asof?.live ? "live" : late ? "late" : ""}`}>{at}</span>}</span>
      <span className={`cx-v ${cls ?? ""}`}>{value ?? <Missing why={why} />}</span>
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

export function Readings() {
  const { openDrawer, account } = useHub();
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
  const etRead = (ts: unknown): AsOf => {   // heads-up stamps UTC; the date shows, "Fri 11 Dec 17:27 ET" is in the tooltip
    const t = ts ? new Date(String(ts)) : null;
    if (!t || isNaN(+t)) return null;
    const p = Object.fromEntries(new Intl.DateTimeFormat("en-AU", { timeZone: "America/New_York", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(t).map((x) => [x.type, x.value]));
    const ymd = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" })
      .formatToParts(t).map((x) => [x.type, x.value]));
    return { date: `${ymd.year}-${ymd.month}-${ymd.day}`, stamp: `${p.weekday} ${p.day} ${p.month} ${p.hour}:${p.minute} ET` };
  };
  return (
    <div className="ctx">
      <Cell wide label="Today" value={d?.verdict?.label} why={dc.err ?? "decision not built yet"} cls={d ? CLS[d.verdict?.tone ?? "n"] : undefined}
        sub={d ? todaySub(d) : undefined} onClick={() => go("today", "check")}
        asof={V ? (V.src === "live" ? volAsof(V) : { date: V.asof }) : null} />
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
        asof={V?.src ? (V.src === "live" ? volAsof(V) : { date: V.asof, behind: va?.behind?.vol }) : r ? (va?.vol_live ? { live: true } : { date: va?.vol ?? r.date, behind: va?.behind?.vol }) : null} />
      <Cell label="Event risk" why={hd.err ?? "heads-up not fetched yet"} value={ev ? ev.level.charAt(0).toUpperCase() + ev.level.slice(1) : null}
        cls={ev ? ({ red: "dn", amber: "wa", green: "up" } as Record<string, string>)[ev.level] : undefined}
        sub={[ev?.why?.[0], r?.events_feed?.note].filter(Boolean).join("\n") || undefined} onClick={() => go("today", "brief")} asof={h?.ts ? etRead(h.ts) : null} />
      <Cell label="Stress" why={hd.err ?? "no SPX history yet"} value={st?.n == null ? null : `${st.n} of ${st.of}`}
        cls={st ? ({ red: "dn", amber: "wa", calm: "up" } as Record<string, string>)[st.level] : undefined}
        sub={st?.n == null ? undefined : `above ${st.pct}% of the last year`} onClick={() => go("today", "brief")} />
    </div>
  );
}
