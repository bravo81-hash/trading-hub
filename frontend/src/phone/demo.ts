// Made-up data for trying the app before it is paired (and for screenshots). Not anyone's real book.
import { strategiesDemo } from "./demoStrategies.ts";
import type { Smile } from "../ui/smile.ts";
import type { J } from "./data";
import type { TurnData } from "../tabs/today/turned.ts";

let seed = 7;
const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
const iso = (d: Date) => d.toISOString().slice(0, 10), inDays = (n: number) => iso(new Date(Date.now() + n * 864e5));

function weekdays(n: number): string[] {
  const out: string[] = [];
  const d = new Date();
  while (out.length < n) { d.setUTCDate(d.getUTCDate() - 1); if (d.getUTCDay() % 6) out.unshift(iso(d)); }
  return out;
}

/** The "Market turned" list with two made-up closes and a hedge. */
function turnDemo(spx: number, day: string): TurnData {
  const row = (id: string, name: string, account: string, kind: string, pnl: number, label: string, why: string) => ({ id, key: id, name, account, underlying: "SPX", kind, pnl, dte: 30, label, why });
  return {
    switch: { step: "turned", label: "The market turned", do: "Close only what broke its own line, top to bottom. Then hedge half of what is still long. New trades: stay out, unless one below passes.", why: null, since: day, was: "caution", day, new: true, soon: null,
      signals: [{ id: "curve", name: "VIX / VIX3M", state: "r", value: 0.97, line: 0.95, calm: 0.9, text: "closed at 0.97. Out at 0.95, calm under 0.90", basis: "validated" }, { id: "fast", name: "S&P and its 50-day average", state: "a", value: spx, line: spx * 1.03, text: "2.9% under it", basis: "heuristic" }, { id: "trend", name: "200-day light", state: "r", value: spx, line: spx * 1.015, text: "on", basis: "validated" }] },
    choices: [{ id: "out", name: "Stay out", suggested: true, tone: "g", text: "Cash lost nothing in any of these falls. The default.", at: null }, { id: "f49", name: "F49 put fly", tone: "r", text: "VIX is close to its recent high", at: null }, { id: "bear_put", name: "Bear put spread", tone: "a", text: "Only on your own view, after a bounce. 1% of the account", at: null }],
    book: { status: "ok", as_of: new Date().toISOString(), groups: [{ id: "index", title: "Index tents", say: "They lose fastest, so they go first", rows: [row("Main:236", "SPX A14", "Main", "index", -610, "Exit: VIX line", "VIX/VIX3M closed at 0.97, over 0.95")] }, { id: "puts", title: "Short puts past their line", say: "Close, or roll out for a credit", rows: [] }, { id: "longs", title: "Calls and shares that broke their line", say: "Only these. The rest may recover", rows: [row("x1", "NVDA call spread", "Super", "call_spread", -240, "Exit: chart", "Closed under its 20-day low")] }],
      look: [], leave: [row("Main:221", "RUT F49", "Main", "index", 180, "Hold", "")], hedge: { status: "ok", rows: [{ account: "Main", smsf: false, tool: "MES", long: 210000, have: 0, want: 105000, n: 3, usd: 105000, need: 7500, excess: 60000, fits: 3, fits_usd: 105000, off: false, why: null }, { account: "Super", smsf: true, tool: "SH", long: 48000, have: 0, want: 24000, n: 24, usd: 24000, need: 24000, excess: 40000, fits: 24, fits_usd: 24000, off: false, why: null }] } } };
}

function trade(id: string, strat: string, und: string, acct: string, spot: number, pctNow: number, label: string, act: string, shape: "fly" | "cal" | "bwb"): J {
  const xs = Array.from({ length: 41 }, (_, i) => -0.1 + i * 0.005);
  const levels = xs.map((x) => Math.round(spot * (1 + x) * 10) / 10);
  const steps = [0, 7, 14, 21, 35].map((days, k) => ({
    label: k === 4 ? "Expiry" : `T+${days}`, days,
    ys: xs.map((x) => {
      const w = shape === "cal" ? 0.035 : 0.05, c = shape === "bwb" ? -0.01 : 0;
      const peak = (shape === "cal" ? 900 : 1400) * (0.35 + k * 0.18);
      const body = peak * Math.exp(-(((x - c) / (w * (1.3 - k * 0.1))) ** 2));
      const wing = shape === "bwb" && x < -0.06 ? (x + 0.06) * 60000 : 0;
      return Math.round(body - 300 - k * 40 + wing);
    }),
  }));
  const margin = 2500 + rnd() * 9000, cal = shape === "cal", theta = 5 + rnd() * 20, vega = cal ? 640 + rnd() * 500 : -60 - rnd() * 90, delta = (rnd() - 0.5) * 6;
  const by_expiry = cal ? [{ expiry: inDays(24), days: 24, weight: 1.077, vega: -0.9 * vega, wvega: -0.969 * vega }, { expiry: inDays(95), days: 95, weight: 0.562, vega: 1.9 * vega, wvega: 1.068 * vega }] : [{ expiry: inDays(54), days: 54, weight: 0.745, vega, wvega: 0.745 * vega }];
  const wvega = by_expiry.reduce((s, r) => s + r.wvega, 0), at = levels.filter((_, i) => i % 2 === 0), z = at.map((x) => (x / spot - 1) / 0.045), bell = (w: number) => z.map((v) => Math.exp(-((v / w) ** 2))), lean = z.map((v) => v * Math.exp(-(v ** 2) / 2));
  const greek_lines = { levels: at, delta: lean.map((v) => delta - 22 * v), gamma: bell(1.4).map((v) => 0.02 - 0.09 * v), theta: bell(1.6).map((v) => theta * (1.6 * v - 0.6)), vega: bell(2.6).map((v) => vega * v), wvega: z.map((v, i) => (cal ? wvega + 0.12 * vega * Math.min(v * v, 4) : 0.745 * vega * bell(2.6)[i])),
    vanna: lean.map((v) => 0.9 * v), wvanna: lean.map((v) => 0.7 * v), charm: lean.map((v) => -0.4 * v), vomma: z.map((v) => 6 * v * v - 9), wvomma: z.map((v) => 4 * v * v - 7) };
  return {
    id, status: "ok", model: true, name: `${strat}.${acct}.${und} - 2 LOTS`, account: acct, underlying: und, strategy: strat, spot,
    margin, pnl_now: Math.round((margin * pctNow) / 100), total_pct: pctNow, entered: weekdays(20)[Math.floor(rnd() * 15)],
    dit_now: Math.floor(5 + rnd() * 30), entry_dte: 50, unquoted: 0, xs, levels, steps,
    greeks: { delta, gamma: -0.07, theta, vega, dollar_delta_1pct: delta * spot * 0.01, wvega, vanna: 0.31, wvanna: 0.24, charm: -0.08, vomma: -9, wvomma: -7, by_expiry }, sd: spot * 0.045, greek_lines,
    legs: [{ qty: 2, strike: Math.round(spot * 0.97 / 5) * 5, right: "P", expiry: "2027-02-19", mid: 21.4, open_price: 24.1, price_src: "live" },
      { qty: -4, strike: Math.round(spot * 0.99 / 5) * 5, right: "P", expiry: "2027-02-19", mid: 30.2, open_price: 33.5, price_src: "live" },
      { qty: 2, strike: Math.round(spot * 1.01 / 5) * 5, right: "P", expiry: "2027-02-19", mid: 41.0, open_price: 44.9, price_src: "IB model" }],
    plan: { act, label, pri: act === "hold" ? 5 : act === "marks" ? 3 : 1, why: act === "hold" ? "Inside the plan: no rule fires." : `${label}: the rule fires at this level.`, tp: 7, decide: -6, stop: -15, dte: 54, time_dte: 7,
      exits: ["target +7% of margin", "decide −6%", "stop −15%", "time 7 DTE"] },
  };
}

/** The made-up trades on one ticker added up, as the PC does it with real ones. */
function together(ts: J[], who: string): J {
  const [a] = ts, add = (f: (t: J) => number) => ts.reduce((s, t) => s + f(t), 0), over = (f: (t: J) => number[]) => f(a).map((_, i) => add((t) => f(t)[i])), g = (k: string) => add((t) => t.greeks[k]);
  const days = new Map<string, J>();
  ts.flatMap((t) => t.greeks.by_expiry as J[]).forEach((r) => { const o = days.get(r.expiry); days.set(r.expiry, o ? { ...o, vega: o.vega + r.vega, wvega: o.wvega + r.wvega } : r); });
  const margin = add((t) => t.margin), pnl_now = add((t) => t.pnl_now), greeks: J = { by_expiry: [...days.values()].sort((x, y) => x.days - y.days) }, greek_lines: J = { levels: a.greek_lines.levels };
  Object.keys(a.greeks).filter((k) => k !== "by_expiry").forEach((k) => { greeks[k] = g(k); });
  Object.keys(a.greek_lines).filter((k) => k !== "levels").forEach((k) => { greek_lines[k] = over((t) => t.greek_lines[k]); });
  return { id: `together:${who}:${a.underlying}`, ticker: a.underlying, for: who, status: "ok", model: true, ids: ts.map((t) => t.id), name: `${ts.length} ${a.underlying} trades`, account: [...new Set(ts.map((t) => t.account))].join(" + "), underlying: a.underlying, spot: a.spot, margin, pnl_now, total_pct: (100 * pnl_now) / margin, first_exp: "2027-02-19",
    xs: a.xs, levels: a.levels, steps: a.steps.map((s: J, i: number) => ({ ...s, ys: over((t) => t.steps[i].ys) })), greeks, greek_lines, sd: a.sd, legs: ts.flatMap((t) => t.legs), left_out: [], parts: ts.map((t) => ({ id: t.id, name: t.name, account: t.account, pnl_now: t.pnl_now, first_exp: "2027-02-19", greeks: t.greeks })) };
}

export function demo(): J {
  const d = made(), ts: J[] = d.trades;
  return { ...d, together: ["SPX", "RUT"].flatMap((u) => ["ALL", "Main", "Super"].flatMap((who) => { const xs = ts.filter((t) => t.underlying === u && (who === "ALL" || t.account === who)); return xs.length > 1 ? [together(xs, who)] : []; })) };
}

function made(): J {
  const days = weekdays(126);
  const names = ["Main", "Super", "Kids"];
  const navs = [220000, 160000, 30000];
  const dayRows = days.map((d) => ({ d, Main: Math.round((rnd() - 0.45) * 2400), Super: Math.round((rnd() - 0.45) * 1600), Kids: Math.round((rnd() - 0.47) * 300) }));
  const weeks: J[] = [];
  const acc = navs.map((n) => n * 0.92);
  for (let w = 0; w < 52; w++) {
    const k = new Date(Date.now() - (51 - w) * 7 * 864e5);
    k.setUTCDate(k.getUTCDate() - ((k.getUTCDay() + 6) % 7));
    const a: J = {};
    names.forEach((n, i) => { const p = (rnd() - 0.42) * navs[i] * 0.012; acc[i] += p; a[n] = { pnl: p, pct: (p / acc[i]) * 100, end_nav: acc[i] }; });
    weeks.push({ key: iso(k), acct: a });
  }
  const months = Array.from({ length: 12 }, (_, i) => {
    const d = new Date(); d.setUTCMonth(d.getUTCMonth() - 11 + i);
    const a: J = {}; names.forEach((n, j) => { a[n] = { pnl: (rnd() - 0.4) * navs[j] * 0.03 }; });
    return { key: iso(d).slice(0, 7), acct: a };
  });
  // the P&L calendar, on the same made-up days: what moved each of the last 60 is kept, as on the PC
  const run = navs.map((n, j) => n - dayRows.reduce((s, r) => s + r[names[j] as "Main"], 0));
  const closed = ["2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15"];
  const calendar = { today: iso(new Date()), currency: Object.fromEntries(names.map((n) => [n, "AUD"])), closed, days: dayRows.filter((r) => !closed.includes(r.d)).map((r, i) => {
    const a: J = {}, t: J = {};
    names.forEach((n, j) => { const p = r[n as "Main"]; a[n] = { p, b: run[j], n: (run[j] += p) }; if (i >= dayRows.length - 60) t[n] = [["SPX", Math.round(p * 0.9)], ["RUT", Math.round(p * -0.4)], ["NVDA", Math.round(p * 0.35)]]; });
    return { d: r.d, spx: (r.Main / navs[0]) * 60, a, t: Object.keys(t).length ? t : undefined };
  }) };
  const spx = 7300, now = new Date();
  const soon = (h: number) => new Date(now.getTime() + h * 3600e3).toISOString();
  const ratio = Array.from({ length: 125 }, (_, i) => [iso(new Date(now.getTime() - (125 - i) * 2 * 864e5)), 0.82 + 0.12 * Math.sin(i / 9) + rnd() * 0.04]);
  return {
    schema: 1, built: new Date(now.getTime() - 3 * 3600e3).toISOString(), missing: {},
    hub: { session: "closed", tws: "live", accounts: names, computer: { name: "Mac", other: "PC", other_on: true, behind: false, warn: null } },
    pnl: {
      session: days[days.length - 1], names, days: dayRows, weeks, months, calendar,
      accounts: names.map((n, i) => ({ alias: n, currency: "AUD", nav: acc[i], prior_nav: acc[i] - dayRows[dayRows.length - 1][n as "Main"], nav_change: dayRows[dayRows.length - 1][n as "Main"],
        by_ticker: [[["SPX", 0.7], ["RUT", 0.45], ["GLD", -0.15]], [["PANW", 0.8], ["NVDA", 0.3], ["NFLX", -0.1]], [["INTC", 1]]][i].map(([t, k]) => ({ t, pnl: Math.round((dayRows[dayRows.length - 1][n as "Main"] as number) * (k as number)) })) })),
    },
    decision: {
      verdict: { state: "closed", tone: "a", label: "Market closed · plan only", why: "On the last session's readings: A14 put BWB at quarter size; put BWB passes its gate; RUT stands aside.", size: "Quarter size" },
      vol: { vix: 17.2, vix3m: 20.2, vix9d: 14.2, term: 0.85, front: 0.82, src: "close" },
      gates: { limits: { term: 0.9, term_hard: 1.0, front: 0.96 } },
      readiness: { size: "Quarter size", why: "SPX below its 200-day average: a 5% drop follows more often.", risk: 32, base: 17 },
      families: [
        { family: "a14", label: "A14 put BWB", size: "Quarter size", state: "warn", by_sym: { SPX: { size: "Quarter size", state: "warn" }, RUT: { size: "Stand aside", state: "fail" } } },
        { family: "put_bwb", label: "Put BWB", size: "Full size", state: "ok" },
        { family: "f49", label: "F49 put fly", size: "Watch only", state: "watch", watch: true, why: "On watch only since 28 Dec: no edge in the tests since 2018 once volatility is corrected, and the same bet as A14" },
        { family: "fly", label: "Fly + call diagonal", size: "Half size", state: "warn", by_sym: { SPX: { size: "Half size", state: "warn" } } },
      ],
      cards: [
        { id: "a14-SPX", label: "A14 put BWB · SPX", state: "wait", why: "Market closed · plan only", size: "Quarter size", what: "SPX 7125 / 7000 / 6800 · 29 Jan 27", score: 42 },
        { id: "put_bwb", label: "Put BWB · SPX", state: "pass", why: "Every rule passes", size: "Full size", what: "SPX 7150 / 7050 / 6850 · 26 Feb 27", score: 61 },
        { id: "fly-RUT", label: "Fly + call diagonal · RUT", state: "fail", why: "RUT trend down", size: "Stand aside", what: "—", score: 18 },
      ],
    },
    session: {
      checks: [["Connection & data", "ok", "TWS live · data fresh"], ["IBKR ↔ ONE", "ok", "Matched"], ["Positions", "ok", "28 trades"], ["Risk marks", "warn", "3 legs on model"], ["Events", "ok", "No top-tier release"], ["Vol gates", "ok", "0.85 / 0.82"]]
        .map(([label, state, value], i) => ({ id: String(i), label, state, value, asof: "3 h ago" })),
      charts: { spx: days.slice(-60).map((d, i) => [d, spx - 300 + i * 4 + Math.sin(i / 4) * 60]), band: { spot: spx, sd_week: 210, vix: 17.2 } },
    },
    trades: [
      trade("Main:221", "F49", "RUT", "Main", 2690, 7.2, "Take profit", "tp", "fly"),
      trade("Main:236", "A14", "SPX", "Main", spx, -6.4, "Decide", "decide", "bwb"),
      trade("Main:240", "TimeEdge", "SPX", "Main", spx, 2.1, "Hold", "hold", "cal"),
      trade("Super:251", "Allantis", "SPX", "Super", spx, -1.5, "Check P&L", "marks", "fly"),
      trade("Main:244", "Allantis", "SPX", "Main", spx, 4.8, "Hold", "hold", "fly"),
      trade("Super:249", "Put BWB", "RUT", "Super", 2690, -11.2, "Stop", "stop", "bwb"),
      trade("Main:252", "HV7", "SPX", "Main", spx, 1.2, "Hold", "hold", "bwb"),
    ],
    unpriced: [],
    greeks: { views: [{ id: "All", now: { delta: 412, theta: 279, vega: -147 }, names: [["RUT", 268], ["SPX", -190], ["NVDA", 176], ["GOOGL", 121], ["PANW", 74], ["GLD", -46], ["INTC", 9]].map(([name, delta]) => ({ name, delta })), left: [] }] },
    risk: {
      worst_headroom_pct: 54, nav: 410000, totals: { daily_pnl: 663, unrealized_pnl: 1134, theta: 279, vega: 475, move_up_1pct: -150, move_down_1pct: 90, missing_greeks: [] },
      by_ticker: ["SPX", "RUT", "NVDA", "GLD", "PANW", "NFLX", "INTC", "GOOGL"].map((t) => ({ t, delta: (rnd() - 0.5) * 60, theta: rnd() * 90, vega: (rnd() - 0.5) * 120, daily_pnl: (rnd() - 0.5) * 2400, delta_dollars: (rnd() - 0.5) * 90000 })),
      expiring: [{ account: "Super", underlying: "PANW", strike: 487.5, right: "C", qty: -1, dte: 5, delta: 0.51 }],
    },
    capital: { theta_day: 279, margin: 268900 },
    book: {
      xs: Array.from({ length: 41 }, (_, i) => -0.1 + i * 0.005), n_trades: 25, delta_1pct: 1040, theta: 279, vega: 475, wvega: -147, vega_by_expiry: [[12, 1.357, -210], [26, 1.049, -590], [54, 0.745, 340], [89, 0.581, 705], [180, 0.408, 230]].map(([days, weight, vega]) => ({ expiry: inDays(days), days, weight, vega, wvega: vega * weight })), worst: { pnl: -45200, move: -0.1 },
      total: { today: Array.from({ length: 41 }, (_, i) => Math.round(2500 * Math.exp(-(((i - 21) / 9) ** 2)) - (i < 10 ? (10 - i) ** 2 * 400 : 0) - 300)),
               dated: null },
      week: { days: 7, dated: Array.from({ length: 41 }, (_, i) => Math.round(4200 * Math.exp(-(((i - 21) / 7) ** 2)) - (i < 10 ? (10 - i) ** 2 * 450 : 0) - 600)) },
      what_if: { horizon_days: 1, spx, vix: 17.2, sds: [-2, -1, 0, 1, 2], spx_levels: [7150, 7225, 7300, 7375, 7450], ivs: [-3, 0, 3, 6].map((p) => ({ pts: p, label: `IV ${p > 0 ? "+" : p < 0 ? "−" : "±"}${Math.abs(p)} pts` })),
        grid: [-3, 0, 3, 6].map((p) => [-2, -1, 0, 1, 2].map((s) => Math.round(400 - s * s * 900 - p * 160 + s * 120))) },
    },
    heads: {
      score: { level: "green", why: ["No top-tier release or heavy earnings in the next 24 hours."] },
      macro: [["Initial Jobless Claims", 1, 20], ["GDP (QoQ) final", 2, 44], ["PCE Price Index", 2, 68], ["Consumer Confidence", 1, 92]].map(([title, importance, h]) => ({ date: soon(h as number), title, importance, zones: ["Thu 08:30 ET · Fri 00:30 Melbourne", "Fri 08:30 ET · Sat 00:30 Melbourne", "Mon 10:00 ET · Tue 02:00 Melbourne", "Tue 10:00 ET · Wed 02:00 Melbourne"][Math.round((h as number) / 24) - 1] })),
      earnings: [{ sym: "MU", name: "Micron", when: soon(30), session: "after close", weight: 0.2 }],
      futures: [["ES", "SPX", -0.03], ["NQ", "NDX", 0.12], ["RTY", "RUT", -0.21]].map(([sym, index, chg]) => ({ sym, index, chg, implied: 7290, spark: Array.from({ length: 12 }, () => (rnd() - 0.5) * 0.2), at: soon(-2) })),
      stress: { n: 2, of: 11, level: "calm", signals: ["VIX9D/VIX3M rising", "Credit spreads", "USD jump", "Breadth thrust down", "Leaders breaking", "VX curve flat"].map((name, i) => ({ id: String(i), name, on: i < 2 })), hist: Array.from({ length: 30 }, () => ({ n: Math.floor(rnd() * 4) })) },
    },
    market: {
      smile: { SPX: smile("SPX", spx, 16.4, days), RUT: smile("RUT", 2690, 21.2, days) },
      regime: { label: "Risk-off", tone: "red", lean: "Headwind for longs: be picky with fresh entries.", points: -6, validated: false,
        indexes: { SPY: { close: 727.4, chg_pct: 1.1, vs200: -1.2, vs50: -1.5 }, QQQ: { close: 676.7, chg_pct: 1.4, vs200: -1.5 }, IWM: { close: 268.1, chg_pct: 0.4, vs200: -3.1 } },
        sectors: { XLP: 14.8, XLU: 11.6, XLV: 6.2, XLY: -4.1, XLRE: 2.2, XLC: -1.5, XHB: -8.3, XLB: 0.4, XLF: 3.3, XLI: -2.2, XLE: 5.1, XLK: -6.6, SMH: -9.2 } },
      big_move: { n_on: 2, base_rate_pct: 5.2, banners: [{ level: "warn", text: "Elevated big-move conditions: 2 independent validated signals are on." }],
        signals: [["Move over 3% in 5 sessions and VIX > 20", true, 31], ["10-day realised vol > 25%", true, 24], ["SPX > 10% below its 200-day", false, 47], ["VIX/VIX3M above 1", false, 38]].map(([label, on, p], i) => ({ id: String(i), label, on, precision_pct: p, lift: (p as number) / 5, value: on ? "on" : "off", validated: true })) },
      term: { date: days[days.length - 1], curves: [["Today", [19.5, 20.4, 22.0, 23.3, 23.9]], ["1 week ago", [28.3, 26.2, 25.8, 25.8, 25.6]]].map(([label, v]) => ({ label, points: ["VIX9D", "VIX", "VIX3M", "VIX6M", "VIX1Y"].map((name, i) => ({ name, v: (v as number[])[i] })) })),
        hist: { VIX: days.slice(-120).map((d, i) => [d, i === 119 ? 17.2 : 18 + 3 * Math.sin(i / 14) + rnd() * 1.5]), VIX3M: days.slice(-120).map((d, i) => [d, i === 119 ? 20.2 : 20.4 + 2 * Math.sin(i / 14) + rnd()]) }, ratio: { now: 0.85, pct: 41, hist: ratio }, extra: { VVIX: { now: 93, pct: 39 }, SKEW: { now: 141, pct: 24 }, RVX: { now: 21.4, pct: 36 } } },
      expected: Object.fromEntries([["SPX", 7300, 234], ["RUT", 2690, 98], ["NVDA", 140, 9.1], ["GLD", 335, 8.4], ["PANW", 487, 26], ["GOOGL", 283, 9.6]].map(([s, spot, sd]) => [s, { spot, day_sd: (sd as number) / 4.5, expiries: [[2, 0.36], [9, 0.68], [20, 1], [48, 1.52]].map(([dte, k]) => ({ dte, sd: (sd as number) * k, iv: 0.14 + rnd() * 0.3 })) }])),
    },
    wall: {
      spy: days.slice(-65).map((d, i) => [d, i === 64 ? 727.4 : 752 - i * 0.42 + 9 * Math.sin(i / 6) + rnd() * 3, 751 - i * 0.2, 733 + i * 0.05]),
      sectors: { risk_on: false, beat: 6, live: 13, above50: 7, rut_sectors_rs: 1.1, date: days[days.length - 1], rows: [["XLP", "Staples", 4.8], ["XLU", "Utilities", 3.6], ["XLE", "Energy", 2.1], ["XLF", "Financials", 1.3], ["XLRE", "Real estate", 0.2], ["XLI", "Industrials", -1.2], ["XLK", "Technology", -2.6], ["SMH", "Semis", -4.2]].map(([sym, name, rs], i) => ({ sym, name, rs, rsRank: i + 1, rsThenRank: (i * 3) % 8 + 1 })) },
      watch: [["XLF", true, false], ["HD", false, true], ["NVDA", false, false], ["COST", false, false]].map(([sym, near, breaking]) => ({ sym: `AMEX:${sym}`, close: 100, rs: (rnd() - 0.4) * 6, stfs: { active: near || breaking, near, breaking, kind_label: "Long continuation" } })),
      macro: ["GLD", "DBMF"].map((ticker) => ({ ticker, status: "trend" })),
    },
    index: { model: true, cells: [] },
    stocks: {
      held_counts: { act: 2, review: 1, hold: 3, warn: 1, rules: 2 }, marks_at: now.toISOString(), held_basis: "A held long is judged on the 50-day trail (tested); other lines are judgement.",
      held: [["GLD", "act", "Exit: below 50 & 200", 334.9, 336.9, 355.7, 393.5], ["NVDA", "hold", "Hold: above the 50-day", 140, 136, 131, 120], ["NKE", "review", "Review: near the 20-day low", 32.3, 33.1, 34.8, 39.2], ["GOOGL", "hold", "Hold", 283, 276, 262, 230], ["SLV", "act", "Exit: lost the 50-day", 38.7, 39.5, 40.2, 35.1], ["JNJ", "hold", "Hold", 255, 250, 244, 236]]
        .map(([ticker, status, label, close, ma20, ma50, ma200]) => ({ ticker, status, label, close, ma20, ma50, ma200, line: ma50, structures: ["ZEBRA (Super)"], why: `${label}.`, ...standDemo(ticker as string, close as number) })),
      idea_counts: { Take: 1, Watch: 5, Skip: 2 },
      ideas: ["PEP", "MRK", "CAT", "AMD", "LLY", "XOM"].map((ticker, i) => ({ ticker, verdict: i === 0 ? "Take" : i < 4 ? "Watch" : "Skip", close: 128 + i * 3, spot: 128.4 + i * 3, spot_at: now.toISOString(), chart_to: i === 3 ? days[days.length - 6] : null, date: days[days.length - 1], ma20: 104 + i, ma50: 101, support: 99, verdict_why: i && i < 4 ? ["Earnings are 16 days away"] : [], skip_why: i > 3 ? "No structure passed: the bid and ask are too far apart" : null,
        reasons: ["Over a rising 50-day average", "Relative strength in the top fifth of the scan"],
        signal: { setup: i % 2 ? "Pullback to the 20-day" : "Heavy-volume reclaim of the 50-day", one_line: "1.8x volume, holding", spark: Array.from({ length: 30 }, (_, j) => 100 + j * 0.4 + (rnd() - 0.5) * 4) },
        best: i > 3 ? null : { name: i % 2 ? "Bull call spread" : "ZEBRA", summary: i % 2 ? "+1 130C / -1 145C" : "+2 120C / -1 130C", kind: "debit", expiry: iso(new Date(now.getTime() + 45 * 864e5)), dte: 45, net_mid: 5.2, max_loss: 5.2, max_profit: i % 2 ? 9.8 : null, rr: i % 2 ? 1.9 : null } })),
      ideas_run: { built_at: now.toISOString(), stale: false },
    },
    dips: dipsDemo(days), falling: fallingDemo(days), fund_trend: fundTrendDemo(),
    review: {
      overview: { n: 154, open: 28, win_rate: 0.72, pnl: 10619, curve: Array.from({ length: 120 }, (_, i) => ({ d: iso(new Date(now.getTime() - (120 - i) * 864e5)), v: Math.round(i * 88 + Math.sin(i / 7) * 1400) })) },
      edge: [["A14", 0.18, 79], ["F49", 0.42, 8], ["TimeEdge", -0.12, 20], ["Allantis", 0.05, 15], ["Flyagonal", 0.22, 12]].map(([strategy, expectancy_r, n]) => ({ strategy, expectancy_r, n, win_rate: 0.7, judge: "too few trades to prove" })),
      discipline: { rate: 0.73, mean_r_followed: 0.12, mean_r_broken: -0.71 },
      recent: Array.from({ length: 14 }, (_, i) => ({ strategy: ["A14", "F49", "TimeEdge"][i % 3], ticker: i % 2 ? "SPX" : "RUT", close: days[days.length - 1 - i * 3], pnl: (rnd() - 0.35) * 1500, dit: 10 + i, ret: (rnd() - 0.35) * 0.1 })),
      due: [{ strategy: "Allantis", ticker: "SPX", exit: days[days.length - 9], why: ["stop"] }],
      drawdown: { Main: -2.1, Super: -0.8, Kids: -1.3 },
    },
    breadth: {
      state: "mid-range",
      series: Object.fromEntries([["SPX.20", "S&P 500 above 20DMA", 42, 25], ["SPX.50", "S&P 500 above 50DMA", 43, 40], ["SPX.200", "S&P 500 above 200DMA", 50, 49],
        ["NDX.50", "Nasdaq 100 above 50DMA", 48, 33], ["SPX.AD", "S&P 500 net advancers", 68, -3], ["SPX.NL", "S&P 500 new 52-week lows", 1, 3.2]]
        .map(([k, label, now, then5]) => [k, { label, now, then5, date: days[days.length - 1],
          hist: days.slice(-60).map((dd, i) => [dd, Math.max(2, Math.min(98, (now as number) + 18 * Math.sin(i / 7 + (k as string).length) + (rnd() - 0.5) * 8))]) }])),
    },
    cross: {
      canary: { state: "50% risk on, 50% protection", sleeve: "IEF (momentum positive)", EEM: -0.86, AGG: 0.04 },
      pairs: [["HYG/TLT", "credit vs Treasuries", true], ["XLY/XLP", "discretionary vs staples", false], ["SPHB/SPLV", "high beta vs low vol", true], ["IWM/SPY", "small vs large", false], ["CPER/GLD", "copper vs gold", true]]
        .map(([pair, desc, above]) => ({ pair, desc, above, now: above ? 1.02 : 0.985, sma20: 1, d: [days[days.length - 1]], v: Array.from({ length: 45 }, (_, i) => 1 + (above ? 1 : -1) * i * 0.002 + (rnd() - 0.5) * 0.02) })),
    },
    turn: turnDemo(spx, days[days.length - 1]),
    ...strategiesDemo(),
    leaders: {
      pick_day: days[days.length - 12], next_pick: soon(400).slice(0, 10), bars_to: days[days.length - 1], due: false, note: null, got: 1185, asked: 1186, at: Date.now() / 1000 - 7200, came: ["NVDA"], left: ["PEP"], keep: 40,
      rows: ["NVDA", "LLY", "AVGO", "GE", "CAT", "MRK", "XOM", "ANET", "PANW", "KLAC", "AXP", "WMT", "COST", "TJX", "HWM", "ORLY", "TT", "PH", "MCK", "RCL"].map((t, i) => ({ t, name: `${t} (demo)`, sector: "Demo", rank: i + 1, rank_now: i * 3 + 1, gain: 1.4 - i * 0.05,
        since: days[days.length - 12], since_gain: (rnd() - 0.4) * 0.2, new: i === 0, price: 118, avg: 100, sk: { avg: true, rs: i % 5 ? true : null, cmo: 60 - i * 4 }, traits: { operating: 0.18 - i * 0.02, assets_up: 0.05 + i * 0.02, shares_up: 0.01, burning: i === 15 },
        spark: Array.from({ length: 40 }, (_, j) => 60 + j * 1.5 + (rnd() - 0.5) * 12) })),
      test: { t: 0.75, live_note: "Not proven better than the fund. Tested on 4,166 stocks that still trade today, so the failures are missing. The live list is today's big names: the same test on only those shows 19.8% a year, because they are the winners we know now.", stays: { n: 905, win: 51, months: 4.4 }, fund: { t: "SPMO", since: "Nov 2015", year: 16.6, fall: -22, spy_year: 13.9, spy_fall: -24 },
        compare: [["leaders", "Leaders, 20 stocks", 15.5, -34], ["spy", "S&P 500 fund (SPY)", 14, -24], ["sk", "SK template alone", 12.8, -28]].map(([key, label, year, fall]) => ({ key, label, "2010-now": { year, fall } })),
        growth: { m: Array.from({ length: 32 }, (_, i) => `${1995 + i}-02`), leaders: Array.from({ length: 32 }, (_, i) => 1.16 ** i), spy: Array.from({ length: 32 }, (_, i) => 1.11 ** i), sk: Array.from({ length: 32 }, (_, i) => 1.108 ** i) } },
    },
    evidence: {
      n: 21,
      features: [["vix_vix3m", "VIX / VIX3M", 0.858, 0.811, "below", 0.818], ["vix9d_vix", "VIX9D / VIX", 0.84, 0.9, "above", 0.88], ["vix", "VIX", 15.9, 17.2, "above", 16.8], ["vvix", "VVIX", 90, 97, "above", 95]]
        .map(([key, label, win_median, loss_median, side, threshold]) => ({ key, label, win_median, loss_median, rule: { side, threshold, skipped: 6, skipped_losers: 4, skipped_winners: 2, pnl_kept: 3361, pnl_skipped: -12143 } })),
      by_strategy: [{ strategy: "TimeEdge", n: 18, wins: 13, pnl: -6589 }, { strategy: "Flyagonal", n: 3, wins: 2, pnl: 820 }],
      trades: Array.from({ length: 21 }, (_, i) => { const w = rnd() > 0.3; return { date: days[i * 5], strategy: "TimeEdge", win: w, ret_pct: w ? 3 + rnd() * 8 : -6 - rnd() * 10, vix_vix3m: w ? 0.83 + rnd() * 0.06 : 0.78 + rnd() * 0.06, vix9d_vix: 0.8 + rnd() * 0.15, vix: 14 + rnd() * 5, vvix: 85 + rnd() * 15 }; }),
    },
    inbox: [],
    push: { cfg: { on: true, from: "06:00", to: "22:00", target: true, stop: true, date: true, changed: null }, known: [], recent: [
      { trade: "Main:221", grp: "stop", title: "Demo fly: stop reached", text: "−$640 now, −$600 is the line", at: new Date(Date.now() - 5 * 3600e3).toISOString(), sent: new Date(Date.now() - 5 * 3600e3).toISOString(), cleared: null },
      { trade: "Main:240", grp: "target", title: "Demo calendar: take profit", text: "+$310 now, +$300 is the line", at: new Date(Date.now() - 30 * 3600e3).toISOString(), sent: new Date(Date.now() - 27 * 3600e3).toISOString(), cleared: null }] },
  };
}

/** Demo trades for the held rows: one ZEBRA with a fired time rule, one ticker with two trades and a past roll, one with no quotes. */
function standDemo(ticker: string, close: number) {
  const z = { shape: "ZEBRA", account: "Super", dte: 59, long_dte: null, pnl: 240, pnl_pct: 6, realised: -4, breakeven: [close * 0.98], breakeven_open: [close * 0.98], why: null, state: "ok",
    checks: [{ id: "time", state: "ok", text: "59 days left; the time exit is at about 21" }, { id: "strike", state: "ok", text: "Price is above the long strike" }] };
  if (ticker === "NKE") return { trades: [{ ...z, dte: 20, pnl: -210, pnl_pct: -26, state: "fired", checks: [{ id: "time", state: "fired", text: "20 days left: exit or roll out" }, z.checks[1]] }] };
  if (ticker === "JNJ") return { trades: [{ ...z, pnl: null, pnl_pct: null, breakeven: null, why: "a leg has no two-sided market quote", state: "ok" }] };
  if (ticker === "NVDA") return { flags: [{ text: "Short 150 put is 10.00 in the money, 177 days left: close or roll out for a credit." }],
    warnings: [{ level: "warn", text: "Earnings fall before the short put expires: close or roll it before the report, or hold it knowingly." }],
    trades: [{ ...z, shape: "short put", dte: 177, pnl: -900, pnl_pct: -6, realised: -1200, breakeven: [146], breakeven_open: [134], state: "fired",
      checks: [{ id: "strike", state: "fired", text: "Closed through the 150 strike: close, or roll out for a credit (never down for a debit)" }, { id: "profit", state: "ok", text: "19% of the credit made; take it at 50%" }, { id: "time", state: "ok", text: "177 days left; close it by 7" }] }, z] };
  return { trades: [z] };
}

/** Three made-up index dips: one to buy, one held, one switched off. */
function dipsDemo(days: string[]) {
  const t = days.slice(-40), open = new Date(Date.now() + 9 * 3600e3), due = { iso: open.toISOString(), et: "next US open", mel: open.toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Australia/Melbourne" }).replace(",", "").replace(",", "") + " MEL" };
  const row = (ticker: string, base: number, action: string, end: number, rsi: number, up: boolean, over: object) => {
    const c = t.map((_, i) => Math.round((base * (1 + 0.0012 * i) + Math.sin(i / 2) * base * 0.008 + (i > 36 ? (i - 36) * end : 0)) * 100) / 100), lim = base * (up ? 0.95 : 1.09);
    return { ticker, status: "ok", as_of: t[t.length - 1], action, price: c[c.length - 1], due, passed: false, strict: false, size_pct: 10, accounts: [], trade: null,
      tests: [{ key: "trend", label: "", value: c[c.length - 1], limit: lim, pass: up }, { key: "rising50", label: "", value: 1, limit: 1, pass: up }, { key: "rsi2", label: "", value: rsi, limit: 10, pass: rsi < 10 }],
      chart: { t, c, sma200: t.map((_, i) => lim + i * 0.05), rsi2: t.map((_, i) => (i === t.length - 1 ? rsi : 50 + 45 * Math.sin(i / 2))), buys: [], adds: [], sells: [] }, ...over };
  };
  const held = row("QQQ", 640, "hold", 1, 41, true, { strict: true });
  return { size: { size_pct: 20, strict_pct: 40, half: true }, orders_pct: 10, after_pct: 30, rows: [
    row("SPY", 700, "buy", -5, 6.2, true, { accounts: [{ name: "Main", n: 41, usd: 29400, why: null }, { name: "Super", n: 16, usd: 11500, why: "free cash of $12,000 is the limit" }] }),
    { ...held, trade: { signal: t[36], buy_day: t[37], buy: held.chart.c[37], day: 2, days_left: 8, move_pct: 0.4 }, chart: { ...held.chart, buys: [[t[37], held.chart.c[37]]] } },
    row("IWM", 260, "none", 0, 63, false, {})] };
}

/** A made-up falling market: the S&P under its average, half a slice held, one put spread to look at. */
function fallingDemo(days: string[]) {
  const t = days.slice(-60).filter((_, i) => i % 2 === 0), walk = (step: number, k: number) => t.map((_, i) => Math.round((100 + step * i + Math.sin(i / k) * 2) * 10) / 10), last = days[days.length - 1];
  const ahead = (n: number) => iso(new Date(Date.now() + n * 864e5)), xs = Array.from({ length: 41 }, (_, i) => 656 + i * 3), at = (x: number, w: number) => Math.round(910 * -1 + 3200 / (1 + Math.exp((x - 710) / w)));
  return { trend: { side: "below", since: t[5], as_of: last, price: 7287, average: 7322, flips_at: 7395, rsi2: 41 }, cfg: { fund_pct: 10, drift_pct: 25, put_risk_pct: 1 }, book: { as_of: new Date().toISOString(), old: null },
    slice: { funds: [], chart: { t, lines: [["DBMF", 0.25, 3], ["KMLM", 0.1, 4], ["CTA", 0.35, 5], ["S&P 500", -0.15, 2]].map(([name, a, b]) => ({ name, v: walk(a as number, b as number) })) },
      accounts: [{ name: "Main", held_usd: 5200, target_usd: 10000, act: "buy", orders: [{ ticker: "KMLM", n: 60, usd: 1500 }, { ticker: "CTA", n: 118, usd: 3300 }] }, { name: "Super", held_usd: 6100, target_usd: 6000, act: "hold", orders: [] }],
      test: { avg_year_pct: 1.5, worst_fall_pct: -24, years: [{ label: "2008", sp: -38, fund: 7 }, { label: "2018", sp: -6, fund: -7 }, { label: "2022", sp: -20, fund: 20 }] } },
    put: { state: "only_if_bearish", why: null, plan: { on: "XSP", spot: 728.7, expiry: ahead(44), dte: 44, buy: 727, sell: 695, debit: 9.1, max_loss: 910, cost: 17, priced: "close", priced_at: last, max_gain: 2290, breakeven: 717.9, exit_by: ahead(14), iv_pct: 18, xs,
      expiry_pnl: xs.map((x) => Math.round(100 * (Math.max(727 - x, 0) - Math.max(695 - x, 0)) - 910)), exit_pnl: xs.map((x) => at(x, 14)) },
      accounts: [{ name: "Main", n: 1, usd: 910, why: null }, { name: "Super", n: 0, usd: 0, why: "one spread is more than this size" }],
      test: { n: 246, from: 1991, avg_pct: 0.5, avg_double_cost_pct: -2.8, by: [{ key: "fall", label: "S&P fell over 3%", pct: 88 }, { key: "flat", label: "About flat", pct: 11 }, { key: "rise", label: "S&P rose over 2%", pct: -79 }] } } };
}

/** A made-up month of the six-fund trend. */
function fundTrendDemo() {
  const end = (back: number) => { const d = new Date(); return iso(new Date(Date.UTC(d.getFullYear(), d.getMonth() - back, 0))); }, months = Array.from({ length: 13 }, (_, i) => ({ decided: end(12 - i), weights: [20 + 4 * Math.sin(i), 18 + 3 * Math.cos(i), i > 8 ? 12 : 0, 0, i < 9 ? 14 : 0, i > 3 ? 16 : 0].map((x) => Math.round(10 * x) / 10) }));
  const w = months[12].weights, T = [["SPY", "US shares", 6.4], ["EFA", "Shares outside the US", 4.1], ["IEF", "7-10 year Treasuries", 3.6], ["TLT", "20-year Treasuries", -3.3], ["GLD", "Gold", -8.2], ["DBC", "Commodities", 16.1]] as const;
  return { status: "ok", why: null, decided: end(0), trade_on: iso(new Date(new Date().getFullYear(), new Date().getMonth(), 2)), next: end(-1), cfg: { fund_pct: 10 }, book: { as_of: new Date().toISOString(), old: null }, cash_pct: Math.round(10 * (100 - w.reduce((a, b) => a + b, 0))) / 10, months,
    rows: T.map(([ticker, say, ret], i) => ({ ticker, say, on: w[i] > 0, ret_pct: ret, hurdle_pct: 3, vol_pct: 17, weight_pct: w[i], as_of: end(0) })),
    accounts: [{ name: "Main", target_usd: 10000, need_usd: 1900, why: null, rows: [{ ticker: "SPY", want: 3, have: 3 }, { ticker: "EFA", want: 20, have: 20 }, { ticker: "IEF", want: 13, have: 0 }, { ticker: "DBC", want: 57, have: 40 }] }, { name: "Super", target_usd: 6000, need_usd: 0, why: "no share counts: the reading of your accounts is old", rows: [] }],
    test: { from: 2007, a_year: 6.4, spy_a_year: 10.6, worst_fall: -9.5, spy_worst_fall: -55, years: [[2008, 7.2, -36.8], [2013, 7.4, 32.3], [2018, -5.5, -4.6], [2020, 5.4, 18.3], [2022, -1.7, -18.2], [2024, 10.7, 24.9]] } };
}

/** Made-up volatility by strike, with the page's own shape (E7). */
function smile(symbol: string, spot: number, atm: number, days: string[]): Smile {
  const x = Array.from({ length: 21 }, (_, i) => i - 14), n = 40, last = days.slice(-n);
  const iv = (lift: number, steep = 1) => x.map((s) => Math.round(100 * (atm + lift - s * 0.62 * steep + Math.max(0, -s - 6) * 0.12 + Math.max(0, s - 2) * 0.35)) / 100);
  const hist = last.map((date, i) => { const w = Math.sin(i / 5); return { date, off: i === 12, old: i < 24, spot: spot * (0.96 + i / 1000), skew: 4.4 + w, tail: 5 + w * 0.7, call: 2.4 - w * 0.3, atm: atm + 2 * w }; });
  const read = (["skew", "tail", "call", "atm"] as const).map((k) => {
    const v = hist.slice(0, -1).filter((h) => !h.off).map((h) => h[k]).sort((a, b) => a - b), now = hist[n - 1][k];
    return [k, { now, usual: v[Math.floor(v.length / 2)], above: Math.round((100 * v.filter((y) => y < now).length) / v.length) }];
  });
  return {
    symbol, tenor: 45, x, days: n, usual_days: n - 2, imported: 24, taken: `${last[n - 1]}T15:41:00-05:00`, late: [], today: { date: last[n - 1], off: false, spot, iv: iv(0) },
    past: ([["Session before", 1, 0.4, 1], ["A week before", 5, 2.1, 1.05], ["A month before", 21, -0.8, 0.94]] as const).map(([label, back, lift, steep]) => ({ label, date: last[n - 1 - back], iv: iv(lift, steep), spot, off: false })),
    band: iv(0).map((v) => [v - 1.9, v + 0.3, v + 3.1]), read: Object.fromEntries(read), hist,
  };
}
