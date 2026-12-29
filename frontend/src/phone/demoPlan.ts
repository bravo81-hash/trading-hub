// Made-up plans, stories, repair ideas, stress test and limits for the demo book (demo.ts). Not anyone's real book.
import { outcomesDemo } from "./demoOutcomes.ts";
import type { J } from "./data";

const iso = (n: number) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
const wave = (i: number, n: number, end: number) => Math.round((end * i) / Math.max(1, n - 1) + Math.sin(i / 2.3) * Math.abs(end) * 0.35 * (1 - i / Math.max(1, n - 1)));

function plan(t: J): J {
  const m: number = t.margin, p: number = t.pnl_now, dit: number = t.dit_now, tp = 0.07 * m, stop = -0.15 * m, decide = -0.06 * m, over = iso(54 - dit), out = iso(47 - dit);
  const usd = (v: number) => `${v < 0 ? "−" : "+"}$${Math.abs(Math.round(v)).toLocaleString("en-US")}`, line = (v: number) => `${usd(p)} now, ${usd(v)} is the line`;
  const st = (hit: boolean, near: number) => (hit ? "fired" : near > 0.8 ? "soon" : "ok"), near = (v: number) => Math.max(0, Math.min(1, p / v));
  const rule = (id: string, title: string, does: string, x: J): J => ({ id, kind: id, title, do: does, hard: false, usd: null, price: null, date: null, start: null, state: "ok", now: "", near: null, event: null, ...x });
  return {
    basis: "card", name: t.strategy, entered: iso(-dit), first: over, last: over, max_loss: Math.round(-0.98 * m), next: { date: out, days: 47 - dit, label: "Out by", kind: "time" },
    marks: [{ date: iso(-dit), kind: "enter", label: "Entered", hard: false }, { date: out, kind: "time", label: "Out by", hard: true }, { date: over, kind: "expiry", label: "Expires", hard: false }],
    rules: [
      rule("target", "Take profit at +7% of margin", "Close the whole trade.", { usd: Math.round(tp), state: st(p >= tp, near(tp)), now: line(tp), near: near(tp) }),
      rule("stop", "Hard stop at −15% of margin", "Close the whole trade today. No adjustment.", { hard: true, usd: Math.round(stop), state: st(p <= stop, near(stop)), now: line(stop), near: near(stop) }),
      rule("time", "Time is up at 7 days to expiry", "Close it, win or lose.", { hard: true, date: out, now: `in ${47 - dit} days`, near: dit / 47 }),
      rule("decide", "Decide at −6% of margin", "Hold to the stop, or roll the whole trade out in time with the same lots.", { usd: Math.round(decide), state: st(p <= decide, near(decide)), now: line(decide), near: near(decide) }),
    ],
  };
}

function story(t: J): J {
  const n = Math.max(3, Math.round(t.dit_now * 5 / 7)), p: number = t.pnl_now, legs = t.legs.map(({ qty, strike, right, expiry }: J) => ({ qty, strike, right, expiry }));
  const time = Math.round(Math.abs(p) * 0.9 + 60), vol = Math.round(-p * 0.2 - 25), costs = -12;
  return {
    why_none: null, partial: false, pnl: p, off: null, from: iso(-t.dit_now),
    split: { ok: true, why: null, pnl: p, time, vol, costs, other: 0, price: p - time - vol - costs, legs: legs.map((l: J, i: number) => ({ ...l, on: true, pnl: Math.round((p - costs) * (legs.length > 1 ? [0.7, 0.6, -0.3][i] : 1)) })) },
    today: { ok: true, why: null, pnl: Math.round(p * 0.12), time: 18, vol: -4, costs: 0, other: 0, price: Math.round(p * 0.12) - 14 },
    range: { best: { usd: Math.max(p, 0) + 140, date: iso(-Math.round(t.dit_now / 3)), at: null, src: "close" }, worst: { usd: Math.min(p, 0) - 90, date: iso(-Math.round(t.dit_now * 0.7)), at: null, src: "model" }, up: Math.round(n * 0.6), days: n },
    steps: [{ kind: "open", title: "Opened", date: iso(-t.dit_now), cash: 480, on: legs, off: [], after: legs }],
    days: Array.from({ length: n }, (_, i) => [iso(Math.round(-t.dit_now + (i * t.dit_now) / (n - 1))), Math.round(100 * t.spot * (0.985 + 0.015 * (i / (n - 1)) + 0.006 * Math.sin(i / 1.7))) / 100, i ? wave(i, n, p) : 0, "model"]),
  };
}

function odds(p: number, m: number): J {
  if (p >= 0.07 * m || p <= -0.15 * m) return { odds: null, why: "A line is already reached, so act on it", target: { usd: Math.round(0.07 * m) }, stop: { usd: Math.round(-0.15 * m) } };
  const target = 0.45 + (p / m) * 3, stop = 0.18 - (p / m) * 1.5, rest = 1 - target - stop;
  return { odds: { target, stop, time_win: rest * 0.7, time_loss: rest * 0.3, win: target + rest * 0.7, days: 16, avg: 90, end: iso(30), avg_win: 0.06 * m, avg_loss: -0.12 * m, paths: 2000 }, why: null, target: { usd: Math.round(0.07 * m), at: {} }, stop: { usd: Math.round(-0.15 * m), at: {} } };
}

/** One held stock trade, so the repair ideas have something to show: the index trades never get any. */
function stock(like: J): J {
  const spot = 142, expiry = iso(18), later = iso(46), xs = Array.from({ length: 41 }, (_, i) => -0.15 + i * 0.0075), levels = xs.map((x) => Math.round(spot * (1 + x) * 100) / 100);
  const put = (k: number, credit: number) => levels.map((s) => Math.round(100 * (credit - Math.max(0, k - s))));
  const leg = { qty: -1, strike: 145, right: "P", expiry }, now = put(145, 3.1), after = levels.map((s) => Math.round(100 * (4.4 - 9 / (1 + Math.exp((s - 134) / 4)))));
  const t: J = { ...like, id: "Main:260", name: "NVDA short put", account: "Main", underlying: "NVDA", strategy: null, plan: null, spot, margin: 2900, pnl_now: -240, total_pct: -8.3, dit_now: 24, xs, levels, steps: [0, 6, 12, 18].map((days, k) => ({ label: k === 3 ? "Expiry" : `T+${days}`, days, ys: levels.map((s, i) => Math.round(now[i] * (0.55 + 0.15 * k) - (1 - k / 3) * 120 * Math.exp(-(((s - 145) / 9) ** 2)))) })),
    legs: [{ ...leg, mid: 5.5, open_price: 3.1, price_src: "live" }], greeks: { delta: 57, gamma: -1.8, theta: 9.4, vega: -12, dollar_delta_1pct: 81 }, do: { tone: "a", label: "Roll", why: "The stock is under your strike: roll it out for a credit, or close it.", rank: 1 } };
  const of = (ys: number[], x: J) => ({ max_gain: 310, max_loss: -14190, breakevens: [141.9], end: expiry, pop: 0.5, estimated: false, ys, ...x });
  t.whole = { ...plan(t), name: "short put" };
  t.story = story(t);
  t.odds = odds(t.pnl_now, t.margin);
  t.ideas = { at: new Date(Date.now() - 6e5).toISOString(), why: null, spot, source: "demo", levels, now: of(now, {}), ideas: [
    { key: "down", name: "Down and out", say: "A later put at the lowest strike that still pays you", when: "The stock is near or under your strike and you would still own it lower", net: 35, why: null, legs: [{ qty: 1, strike: 145, right: "P", expiry }, { qty: -1, strike: 137, right: "P", expiry: later }], after: of(after, { max_gain: 435, max_loss: -13350, breakevens: [134.2], pop: 0.71, estimated: true }) },
    { key: "cap", name: "Buy a lower put", say: "Turns it into a spread, so the most it can lose is fixed", when: "The size of a crash worries you", net: -120, why: null, legs: [{ qty: 1, strike: 135, right: "P", expiry }], after: of(levels.map((s, i) => now[i] - 120 + Math.round(100 * Math.max(0, 135 - s))), { max_gain: 190, max_loss: -810, breakevens: [143.1], pop: 0.46 }) },
  ] };
  return t;
}

/** Made-up exposure: short options that grow longer as the market falls. */
function exposure(trades: J[], navs: J): J {
  const moves = Array.from({ length: 31 }, (_, i) => i - 20), spx = 7300, back = (n: number) => iso(-n), flat = (v: number) => moves.map(() => v);
  const grow = (a: number) => moves.map((m) => Math.round(a * (1 + Math.min(1.4, Math.max(-0.6, -m / 7))))), sum = (s: number[]) => moves.map((_, j) => { let x = 0; for (let k = Math.min(j, 20); k < Math.max(j, 20); k++) x += (s[k] + s[k + 1]) / 2; return Math.round(j < 20 ? -x : x); });
  const later = (p: number[], rent: number) => p.map((v, j) => Math.round(1.12 * v + 12 * rent * Math.exp(-(((moves[j] - 1) / 4) ** 2))));
  const items = trades.map((t, i) => { const slope = i % 4 === 3 ? flat(-120) : grow(260 + 90 * (i % 3)); return { id: t.id, name: t.name, account: t.account, underlying: t.underlying, beta: 1, corr: ["SPX", "RUT"].includes(t.underlying) ? 0.9 : 0.55, slope, pnl: sum(slope), later: later(sum(slope), 60 + 10 * (i % 3)) }; });
  const put = moves.map((m) => -Math.round(180 * Math.min(3.2, Math.max(0.1, 1 - m / 5))));
  return { status: "ok", moves, later_days: 30, spx, spy: null, items, accounts: Object.keys(navs).map((a) => ({ id: a, smsf: a === "Super", nav: navs[a], excess: 0.4 * navs[a] })), put: { strike: 694, expiry: iso(50), iv: 0.2, cost: 890, slope: put, pnl: sum(put).map((v) => Math.max(-890, v)), later: sum(put).map((v) => Math.max(-890, v - 420)) }, put_why: null,
    margin: { MES: 3407, asof: "Oct-Dec 2026" }, share_margin: 0.3, skipped: [], beta_guessed: [], level: { value: 1.5, own: false },
    triggers: { trend: { on: false, since: back(90), avg: 7050, line: 6980, back: 7120, px: spx, asof: back(1), hist: Array.from({ length: 60 }, (_, i) => [back(120 - 2 * i), Math.round(7000 + 5 * i + 90 * Math.sin(i / 5)), 6850 + 3.4 * i]) }, curve: { on: false, term: 0.88, asof: back(1), src: "close" } } };
}

/** The demo copy with the parts the PC works out per trade and for the whole book. */
export function withPlans(d: J): J {
  const trades: J[] = d.trades.map((t: J) => ({ ...t, do: { tone: t.plan.pri > 2 ? "g" : "r", label: t.plan.label, why: t.plan.why, rank: t.plan.pri }, whole: plan(t), why_no_plan: null, waiting: { known: true, orders: [], target: { side: "Sell", px: 4.25, units: 1, usd: Math.round(0.07 * t.margin), why: t.pnl_now >= 0.07 * t.margin ? "it is at its target now: close it instead" : null } }, odds: odds(t.pnl_now, t.margin), story: story(t), ideas: null }));
  trades.splice(2, 0, stock(d.trades[0]));
  const moves = [-20, -15, -10, -7, -5, -3, 0, 3, 5, 10], ivs = [-5, 0, 5, 10, 20, 30];
  const measured = (m: number) => Math.round(-6.5 * m) / 10, crash = (m: number) => (m < 0 ? -1.5 * m : measured(m));
  const rows: J[] = [{ key: "usual", pts: moves.map(measured) }, { key: "crash", pts: moves.map(crash) }, ...ivs.map((iv) => ({ key: "iv", iv }))];
  const hit = (t: J, v: number, m: number) => Math.round(t.margin * (Math.max(-0.95, -((m / 11) ** 2) * (m < 0 ? 0.8 : 0.5) + 0.002 * m * Math.sign(t.greeks.delta)) + 0.004 * v * Math.sign(t.greeks.vega) * (m ? 1 : 0.5)));
  const by = (m: number, k: number) => trades.map((t) => ({ id: t.id, name: t.name, pnl: hit(t, ivs[k], m) })).sort((a, b) => a.pnl - b.pnl), sum = (xs: J[]) => xs.reduce((a, x) => a + x.pnl, 0);
  const day = (date: string, move: number, label: string | null, k: number): J => { const b = by(move, k); return { date, label, move, vix: [19, 19 + ivs[k]], pnl: sum(b), by: b.slice(0, 5) }; };
  const named = [day("2020-03-16", -12, "Covid", 5), day("2018-02-05", -4.1, "Volatility blows up", 4), day("2011-08-08", -6.7, "US loses its AAA", 4)], edges = Array.from({ length: 41 }, (_, i) => -16000 + i * 500);
  const navs: J = { Main: 220000, Super: 160000 };
  return {
    ...d, trades,
    stress: { moves, rows, measured_to: 4.5, navs, beta_guessed: [], skipped: [], trades: trades.map((t) => ({ id: t.id, name: t.name, account: t.account, underlying: t.underlying, cells: rows.map((r) => moves.map((m, j) => hit(t, r.pts ? r.pts[j] : r.iv, m))) })),
      past: { n: 4933, from: "2008-01-03", to: iso(-1), in20: -2100, in100: -6400, tail: -9200, crash: { in20: -2900, in100: -9100, tail: -13800, worst: -31000, worst_day: "2020-03-16" }, lost: 0.44, median: 60, nav: 380000, n_trades: trades.length, hist: { edges, count: edges.slice(1).map((e) => Math.round(900 * Math.exp(-(((e - 200) / 1500) ** 2)) + (e < 0 ? 14 * Math.exp(e / 5000) : 0))) },
        worst: [...named, day("2008-10-15", -9, null, 5), day("2020-06-11", -5.9, null, 4)].map((x) => ({ ...x, label: null })).sort((a, b) => a.pnl - b.pnl), named } },
    exposure: exposure(trades, navs),
    ...outcomesDemo(trades, navs), read_at: { ...((d as J).read_at ?? {}), "risk/hedges": new Date().toISOString(), "risk/exposure": new Date().toISOString() },
    limits: { values: { "trade": { "*": 3 }, "stress": { "*": 10 }, "crash": { "*": 20 }, "id:A14": null, "ids:A14": null, "bad:A14": 28, "cap:A14": null, "cap:F49": null, "cap:total": null, "budget": 25 }, move: 5, trial: null, pending: [],
      accounts: Object.keys(navs).map((label) => ({ label, checked: true, reason: null, left_out: null, nav_usd: navs[label], alerts: [] })),
      budget: [...trades.map((t) => ({ id: t.id, name: t.name, account: t.account, sleeve: "index", usd: Math.round(0.25 * t.margin), how: "25% of its margin" })), ...Object.keys(navs).map((a) => ({ id: `held:${a}`, name: "+20 SPY shares", account: a, sleeve: "dips", usd: 1400, how: "the index 10% down" }))],
      each: trades.map((t) => ({ id: t.id, name: t.name, account: t.account, underlying: t.underlying, strategy: t.strategy, margin: t.margin, bad: Math.round(0.25 * t.margin), bad_how: "25% of its margin", open_ended: false, worst: Math.round(0.95 * t.margin), moves: { day: [hit(t, 3, -5), hit(t, 0, 5)], crash: [hit(t, 4, -10), hit(t, 0, 10)] }, guessed: 0 })) },
  };
}
