// Book, Now (C32 step 2): the accounts, which names carry the risk, what today made and lost, what ends when and the closest limits, on one page.
// It took the place of Whole book, By ticker, Expiries, Margin and P&L today; each is still a click away with everything on it. Read-only.
import { useMemo } from "react";
import { useHub } from "../shell/context";
import { useNavCounts } from "../shell/navSlot";
import { Banner, FreshChip, Missing, Tag, V } from "../ui/components";
import { day, money, pct, pnl0, signClass } from "../ui/fmt";
import { useRows } from "../ui/pagelist";
import { useGet, type J } from "../tabs/market/data";
import { useRisk } from "../tabs/risk/trades/data";
import type { RiskResponse } from "../tabs/risk/types";
import { Bars, go, inCcy, openTrade } from "./bookBits";
import { endings, madeToday, names, type View } from "./bookLogic";
import { Room } from "./Ok";
import { short } from "./bits";

export default function BookNow() {
  const { account, refreshTick, shell } = useHub();
  const risk = useRisk<RiskResponse>("/api/risk", {}, refreshTick), pl = useRisk<J>("/api/pnl", {}, refreshTick), after = useRisk<J>("/api/stage/after", {}, refreshTick), plans = useGet("/api/manage", refreshTick);
  const r = risk.data?.result ?? null, today = pl.data?.today ?? null, all = (shell?.accounts ?? r?.accounts ?? []).filter((a) => a !== "All"), accts = account === "All" ? all : [account];
  const v = r ? (account === "All" ? r.book : r.per_account[account] ?? null) : null, why = risk.err ?? (!risk.data ? "Reading…" : !r ? "IBKR's figures haven't been read yet: open TWS and press Refresh" : "IBKR sent nothing for this account");
  const views: View[] = after.data?.views ?? [], view = (a: string) => views.find((y) => y.id === a), mine = view(account), blind = after.err ?? after.data?.why ?? (after.data ? "no open trade in this account" : "Reading…"), who = mine ? names(mine) : null, made = useMemo(() => madeToday(today?.accounts, accts), [today, accts.join()]);   // eslint-disable-line react-hooks/exhaustive-deps
  const ends = useMemo(() => (plans.data?.status === "ok" ? endings((plans.data.trades as J[]).filter((t) => account === "All" || t.account === account)) : null), [plans.data, account]);
  const risky = v?.radar.assignment_risk ?? [], tied = (a: string) => { const x = view(a) as J; return x?.tied != null && x.nav ? (100 * x.tied) / x.nav : null; };
  useNavCounts({ "risk/expiry": risky.length });
  const odd = [v?.radar.unknown.length ? `${v.radar.unknown.length} short leg${v.radar.unknown.length > 1 ? "s" : ""} can't be checked for early assignment.` : null, r?.missing_accounts.length ? `No balances from IBKR for ${r.missing_accounts.join(", ")}.` : null].filter(Boolean) as string[];
  const old = today?.old ? day(today.session) : null, chips = useRows(99, 28);
  return (
    <div className="bk bk-now fit">
      {risky.length > 0 && <Banner tone="r" title={`${risky.length} short option${risky.length > 1 ? "s" : ""} could be assigned early`}>{risky.slice(0, 4).map((x) => `${x.underlying} ${x.expiry_label} ${x.strike}${x.right} in ${x.account}`).join(" · ")}. Almost no time value is left in {risky.length > 1 ? "them" : "it"}. <button className="link" onClick={() => go("risk/expiry")}>See the figures</button> <Tag kind="heuristic" /></Banner>}
      <section className="panel bk-ac">
        <div className="ph"><h3>Accounts</h3><FreshChip f={risk.data?.freshness?.ibkr_risk} label="IBKR" /></div>
        <table className="num"><thead><tr><th /><th className="r">Net value</th><th className="r" title="Every contract held or traded, now against the last close, plus the cash of today's fills">{old ?? "Today"}</th><th className="r" title="US$ if the S&P 500 rises 1% and every name moves by its own beta. Shares count too. The hub's own model, the same figure as in the bottom strip. IBKR's Greeks are under By ticker">S&P up 1%</th><th className="r" title="US$ one day passing is worth, the hub's own model">Per day</th><th className="r" title="US$ if 30-day volatility rises one point. Far expiries count for less, because they move less">Vol +1</th></tr></thead>
          <tbody>{accts.map((a) => { const x = r?.per_account[a], p = today?.accounts?.[a], q = view(a)?.now; return (
            <tr key={a}><td><button className="plain" onClick={() => go("risk/margin")} title="Margin and cash"><b>{a}</b></button></td><td className="r"><V v={inCcy(money(x?.nav ?? p?.nav), x?.nav_currency ?? p?.currency)} why={why} /></td>
              <td className="r"><V v={inCcy(pnl0(p?.pnl_by_ticker_total), p?.currency)} why={pl.err ?? (today ? "a contract has no value now or at the last close" : "today's P&L hasn't been read yet")} className={signClass(p?.pnl_by_ticker_total)} /></td>
              <td className="r"><V v={pnl0(q?.delta)} why={blind} /></td><td className="r"><V v={pnl0(q?.theta)} why={blind} /></td><td className="r"><V v={pnl0(q?.vega)} why={blind} /></td></tr>); })}</tbody></table>
        <div className="bk-tied">{accts.map((a) => { const x = tied(a); return <button key={a} onClick={() => go("risk/capital")} title="Net value less what the account has spare: margin, and the cash behind puts you sold"><span className="muted">{a} money tied up</span><i><i style={{ width: `${Math.min(100, x ?? 0)}%`, background: x != null && x > 85 ? "var(--amber)" : undefined }} /></i><b className="num">{pct(x, false, 0) ?? <Missing why={after.err ?? "IBKR sent no spare money for this account"} />}</b></button>; })}</div>
        {odd.length > 0 && <p className="wa clip1 note" title={odd.join("\n")}>{odd[0]}{odd.length > 1 ? ` +${odd.length - 1} more` : ""}</p>}
      </section>
      <section className="panel bk-na"><div className="ph"><h3>Which names carry the risk</h3><span className="muted">if the S&P rises 1%</span></div>
        <Bars plain rows={who ?? []} pick={() => go("risk/greeks")} more={() => go("risk/greeks")} empty={who ? "Nothing open." : <><Missing why={blind} /> {blind}</>} />
        {!!mine?.left.length && <p className="wa note clip1" title={`No price, so not in these figures: ${mine.left.join(", ")}`}>Left out, no price: {mine.left.join(", ")}</p>}</section>
      <section className="panel bk-to"><div className="ph"><h3>Made and lost {old ? `on ${old}` : "today"}</h3><FreshChip f={pl.data?.freshness?.ibkr_pnl} label="P&L" /></div>
        <Bars both rows={made.bars} pick={() => go("risk/today")} more={() => go("risk/today")} empty={today ? "Nothing moved." : <><Missing why="not read yet" /> {pl.err ?? "Today's P&L hasn't been read yet."}</>} />
        {made.missing.length > 0 && <p className="wa note clip1" title={made.missing.join(", ")}>Not known: {made.missing.join(", ")}</p>}</section>
      <section className="panel bk-en"><div className="ph"><h3>What ends when</h3><span className="muted">coloured: it needs you</span></div>
        {!ends ? <p className="muted"><Missing why="not loaded" /> {plans.err ?? plans.data?.why ?? "Loading your trades…"}</p> : !ends.length ? <p className="muted">No open trade with an expiry.</p> :
          <div className="bk-cols" style={{ gridTemplateColumns: `repeat(${Math.max(5, ends.length)}, minmax(0, 1fr))` }} ref={chips.ref}>{ends.map((e) => { const n = Math.max(1, chips.n - 2), cut = e.trades.length > n ? n - 1 : n; return (
            <div key={e.date}><h4>{e.later ? "From " : ""}<b>{short(e.date)}</b> <span className="muted">{e.dte != null ? `${e.dte} d` : ""}</span></h4>
              {e.trades.slice(0, cut).map((x) => <button key={x.id} className={`t-${x.tone}`} title={x.tip} onClick={() => openTrade(x.id)}><b>{x.name}</b> {x.rest}</button>)}
              {e.trades.length > cut && <button className="link" onClick={() => go("risk/calendar")}>{e.trades.length - cut} more</button>}</div>); })}</div>}</section>
      <section className="panel bk-li"><Room accts={accts} /><button className="link" onClick={() => go("risk/limits")}>Change a limit</button></section>
    </div>
  );
}
