// Made-up likely results, hedges and closed trades for the demo book (demo.ts). Not anyone's real book.
import type { J } from "./data";

const iso = (n: number) => new Date(Date.now() + n * 86_400_000).toISOString().slice(0, 10);
const zero = (xs: number[]) => xs.reduce((a, b) => a + b, 0);

function view(trades: J[], k: number): J {
  const by: J = {}, m = zero(trades.map((t) => t.margin));
  trades.forEach((t, i) => { by[t.id] = [Math.round(-k * t.margin * [0.32, 0.18, 0.4, -0.06, 0.24][i % 5]), Math.round(0.01 * k * t.margin)]; });
  const bad = zero(Object.values(by).map((x) => (x as number[])[0])), edges = Array.from({ length: 45 }, (_, i) => Math.round(1.5 * bad + (i * (0.08 * m * k - 1.5 * bad)) / 44)), peak = 0.03 * m * k;
  return { in20: Math.round(0.66 * bad), low: Math.round(0.09 * bad), mid: Math.round(0.6 * peak), high: Math.round(1.3 * peak), top: Math.round(1.8 * peak), bad, full: Math.round(1.12 * bad), won: 0.66, by,
    hist: { edges, count: edges.slice(1).map((e) => Math.round(1500 * Math.exp(-(((e - 0.7 * peak) / (1.1 * peak)) ** 2)) + (e < 0 ? 190 * Math.exp(-2.6 * (e / bad)) : 0))) },
    parts: { price: 0.86 * bad, vol: 0.24 * bad, time: -0.1 * bad }, market: { move: -4.3 * Math.sqrt(k), vix: 24, down: 0.97 } };
}

function hedges(trades: J[], navs: J): J {
  const spx = 7300, e = iso(58), far = iso(150), moves = Array.from({ length: 22 }, (_, i) => Math.round((-9 + 0.75 * i) * 10) / 10), lots = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 20, 30], steps = Array.from({ length: 31 }, (_, i) => i - 20), days = [0, 30];
  const leg = (qty: number, strike: number, price: number, expiry = e) => ({ qty, strike, right: "P", expiry, iv: 0.2, price });
  const tools: J[] = [
    { id: "put", name: "Put 5% under", say: "Pays from a fall of 5% on. The dearest.", legs: [leg(1, 6950, 98)], price: 980, idle: 13.9, help: 1900 }, { id: "far", name: "Put 10% under", say: "Cheaper, but the first 10% of a fall is yours.", legs: [leg(1, 6550, 52)], price: 520, idle: 9.2, help: 1050 },
    { id: "spread", name: "Put spread 5% to 15%", say: "The sold put pays part of it. Its help ends 15% down.", legs: [leg(1, 6950, 98), leg(-1, 6200, 29)], price: 690, idle: 7.6, help: 1420 }, { id: "ratio", name: "Sell one, buy two", say: "Costs little or nothing, helps only in a big fall, and loses most in a slow one to its lower strike.", legs: [leg(-1, 7000, 111), leg(2, 6550, 52)], price: -70, idle: 4.8, help: 340 },
    { id: "crash", name: "Crash puts", say: "Far under the market and months out: small change until something breaks.", legs: [leg(1, 5100, 15, far)], price: 150, idle: 2.6, help: 230 }, { id: "mes", name: "Short MES futures", say: "No cost a day, but every gain of the market is lost on it.", price: 0, idle: 0, margin: 3407, help: 2100 },
    { id: "sh", name: "SH shares", say: "A fund that moves against the S&P. No cost a day, but it loses in every rise.", price: 1000, idle: 0, help: 62 }];
  const accounts: J = {};
  for (const a of ["All", ...Object.keys(navs)]) {
    const mine = trades.filter((t) => a === "All" || t.account === a), v = view(mine, 1.7), nav = a === "All" ? zero(Object.values(navs) as number[]) : navs[a], smsf = a === "Super";
    accounts[a] = { place: a === "All" ? "Main" : a, smsf, bad: v.bad, full: v.full, tight: [], mid: v.mid, theta: 0.0006 * nav, nav, excess: 0.4 * nav, budget: Math.min(0.00015 * nav, (0.05 * nav) / 365), down: 0.97, risk: days.map((d) => steps.map((m) => Math.round((m < 0 ? v.bad * 0.16 * (-m) ** 1.15 : v.bad * 0.03 * m) * (d ? 1.1 : 1) + (d ? 2.2 * v.mid * Math.exp(-((m / 5) ** 2)) : 0)))), curve: moves.map((m) => Math.round(m < -1 ? (v.bad * (-m - 1)) / 6 + v.mid : v.mid * (m < 5 ? 1.3 : 0.4))),
      sizes: Object.fromEntries(tools.filter((t) => (smsf ? ["put", "far", "crash", "sh"].includes(t.id) : t.id !== "sh")).map((t) => [t.id, lots.map((n) => [n, Math.round(v.bad + Math.min(0.8 * -v.bad, n * t.help * (1 - 0.006 * n))), Math.round(v.mid - n * t.idle * 24), Math.round(v.full + Math.min(0.8 * -v.full, n * t.help * (1 - 0.006 * n)))])])) };
  }
  return { status: "ok", span: "month", n: 9290, iv_day: iso(-1), spx, moves, risk_moves: steps, risk_days: days, skipped: [], accounts, tools: tools.map(({ help, ...t }) => ({ ...t, need: t.id === "ratio" ? 4430 : t.margin ?? t.price, risk: days.map((d) => steps.map((m) => Math.round(t.id === "mes" || t.id === "sh" ? -m * (t.id === "mes" ? 365 : 10) : help * 0.045 * Math.max(0, -m - (d ? 2 : 0)) ** 1.4 - Math.min(Math.abs(t.price), t.idle * d + 0.01 * help * Math.max(0, m))))), curve: moves.map((m) => Math.round(t.id === "mes" || t.id === "sh" ? -m * help * 0.17 : m < -4 ? (-m - 4) * help * 0.32 : -t.idle * 24)) })) };
}

function closing(trades: J[]): J {
  const kinds = [["A14", "SPX", 0.5, 11000], ["TimeEdge", "SPX", 0.75, 5600], ["CSP", "NVDA", 0.45, 420], ["ZEBRA", "MSFT", 0.3, 0]] as const, accts = [...new Set(trades.map((t) => t.account))];
  const rows = Array.from({ length: 46 }, (_, i) => {
    const [strategy, ticker, u, max] = kinds[i % 4], w = Math.sin(i * 12.9) * 0.5 + 0.5, used = Math.min(1, Math.max(0.05, u + 0.5 * (Math.sin(i * 7.7) * 0.5))), kept = max ? (w > 0.35 ? 0.05 + (strategy === "CSP" ? 0.8 : 0.3) * w : -0.9 * (0.4 - w) * 2) : null, pnl = Math.round(kept == null ? 900 * (w - 0.4) : kept * max);
    return { key: `demo#${i}`, name: `${ticker} ${strategy} ${i + 1}`, ticker, account: accts[i % accts.length], strategy, to: iso(-4 - 6 * i), pnl, max: max || null, approx: strategy === "TimeEdge", kept, days: Math.round(60 * used), used, stay: strategy === "TimeEdge" || i < 5 ? null : Math.round(pnl + (max || 900) * 0.35 * Math.sin(i * 3.3) - 0.05 * (max || 900)), stay_approx: false, expired: false };
  });
  return { status: "ok", n: rows.length, trades: rows };
}

export function outcomesDemo(trades: J[], navs: J): J {
  const accts = Object.keys(navs), of = (span: string, k: number) => ({ status: "ok", span, n: span === "week" ? 9307 : 9291, from: "1990-01-09", to: iso(-1), vix: 17.5, beta_guessed: [], views: Object.fromEntries(["All", ...accts].map((a) => [a, view(trades.filter((t) => a === "All" || t.account === a), k)])) });
  return { outcomes: { week: of("week", 1), month: of("month", 1.7), navs, items: trades.map((t) => ({ id: t.id, name: t.name, account: t.account, underlying: t.underlying, strategy: t.strategy ?? null, soft: null })), skipped: [] }, hedges: hedges(trades, navs), closing: closing(trades), log: logDemo(closing(trades), accts) };
}

/** What Log adds to the closed trades: their lessons, a rule broken, the tests that said no, and four differences with ONE. */
export function logDemo(closing: J, accts: string[]): J {
  const said: Record<number, string> = { 1: "Demo: held to the target, no fiddling", 3: "Demo: out the day it broke the lower strike", 6: "Demo: too big for a week with the Fed in it" }, ts = closing.trades as J[], bad = ts.findIndex((t) => t.pnl < 0);
  const f = (label: string, status: string, ibkr_qty: number, one_qty: number, ibkr_px: number | null, one_px: number | null) => ({ label, status, ibkr_qty, one_qty, ibkr_px, one_px, actionable: true });
  return {
    journal: { trades: ts.map((t) => ({ key: t.key, name: t.name, ticker: t.ticker, close: t.to, exit_us: t.to, dit: t.days, pnl: t.pnl })), book: ts.map((t, i) => ({ key: t.key, keys: [t.key], acct: t.account, decision: `d${i}`, followed: t.pnl >= 0 || i % 2 === 0 ? i !== bad : false })),
      manual: { journal_reviews: Object.entries(said).map(([i, lesson]) => ({ decision: `d${i}`, lesson })) } },
    due: { due: [{ decision: `d${bad}`, why: ["stop"] }] },
    not_used: [["Iron condor", "lost", "Tested, not worth it", "−2.1% a trade"], ["Jade lizard", "lost", "Tested, not worth it", "−3.8% a trade"], ["0DTE spreads", "none", "Not tested", ""]].map(([name, result, label, number]) => ({ name, result, label, number, say: "Demo: what the trade is.", why: "Demo: why it was left out." })),
    recon: { accounts: { [accts[0]]: [f("SPX 19Feb 6020P", "QTY_MISMATCH", -2, -1, 39.1, 39.1), f("HD 19Feb 355P", "PRICE_DRIFT", -1, -1, 4.35, 4.1)], [accts[1] ?? accts[0]]: [f("PG 29Jan 155P", "ONE_ONLY", 0, -1, null, 2.1)] }, unsettled_trades: [{ account: accts[0], ibkr_account: accts[0], trade_id: 1, trade_name: "IWM CSP 225", pnl_settled: 86 }], ghost_trades: [] },
    read: new Date(Date.now() - 12 * 6e4).toISOString(), one_at: new Date(Date.now() - 20 * 36e5).toISOString(), one_error: null,
  };
}
