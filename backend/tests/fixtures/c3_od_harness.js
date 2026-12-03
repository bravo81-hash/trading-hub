// Runs the pure parts of OD web/risk.js on the synthetic book (stdin JSON) and prints goldens.
// Used only by gen_c3_goldens.py. Line ranges refer to OD web/risk.js as copied on 3 Dec 2026.
"use strict";
const fs = require("fs"), vm = require("vm");
const src = fs.readFileSync(process.argv[2], "utf8").split("\n");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const NOW_MS = Date.parse(input.now);
const take = (a, b) => src.slice(a - 1, b).join("\n");
const code = [take(7, 7), take(11, 59), take(96, 103), take(108, 109), take(141, 157), take(202, 213), take(215, 331)].join("\n");
class FakeDate extends Date { constructor(...a) { if (a.length) super(...a); else super(NOW_MS); } static now() { return NOW_MS; } }
const ctx = {
  Date: FakeDate, Math, Intl, JSON, Number, Set, Array, Object, String, isFinite, console,
  window: {}, esc: (s) => String(s), money: (v) => String(v), fmt: (v, d) => (v == null ? "–" : Number(v).toFixed(d || 0)),
  pctS: (v) => (v == null ? "–" : (v > 0 ? "+" : "") + Number(v).toFixed(1) + "%"), mktOpen: () => true,
  dexp: (ms) => new FakeDate(ms).toISOString().slice(5, 10), asOf: (s) => s,
  ok: (v) => typeof v === "number" && isFinite(v),
  STATS: input.stats, R: {a14rule: {target: 7, stop: 20, time_dte: 7, cap: 4, worst_nav: 7.5, delta_band: 3, delta_from: "2026-11-12"}},
};
vm.createContext(ctx);
const DAYS7 = 7, DV = 0.02, RANGE = 0.1, BETA = 1.2;
const harness = `
const out = {trades: {}, book: {}, what_if: {}, capital: null};
const T = INPUT.trades;
T.forEach((t) => { prep(t); t.beta = t.underlying === "RUT" ? ${BETA} : 1; paceOf(t); planOf(t); });
const N = 81, xsPct = Array.from({length: N}, (_, i) => -${RANGE} + 2 * ${RANGE} * i / (N - 1));
const c = {days: ${DAYS7}, dv: ${DV}};
T.forEach((t) => {
  const cv = curves(t, c, xsPct), g = greeks(t), p = t.plan;
  out.trades[t.id] = {model0: t.model0, pnlNow: t.pnlNow, basis: t.basis, marked: t.marked, totalPct: t.totalPct, ditNow: t.ditNow,
    perDay: t.perDay, entryDte: t.entryDte, greeks: g, curves: cv, paceNow: t.paceNow, speed: t.speed, gapDay: t.gapDay,
    slowHere: t.slowHere, slowSoFar: t.slowSoFar, overstay: t.overstay, usualHold: t.usualHold,
    plan: p && {act: p.act, label: p.label, pri: p.pri, adj: p.adj.ok, tp: p.tp, decide: p.decide ?? null, stop: p.stop ?? null, dte: p.dte,
      delta: p.delta ?? null, partial: !!p.partial, order: p.order, stopPx: p.stopPx, at: p.at, how: p.how}};
});
const label = (t) => t.group;
const accts = [...new Set(T.map(label))].sort();
accts.forEach((a) => { const cs = T.filter((t) => label(t) === a).map((t) => curves(t, c, xsPct));
  out.book[a] = {today: xsPct.map((_, i) => cs.reduce((s, cc) => s + cc.today[i], 0)), dated: xsPct.map((_, i) => cs.reduce((s, cc) => s + cc.dated[i], 0))}; });
// whatIf (web/risk.js:390-403), horizon h days
const WI_IV = [[-3], [0], [5], [10]], WI_SD = [-2, -1, 0, 1, 2];
[1, 5].forEach((h) => {
  const sd = INPUT.vix / 100 * Math.sqrt(h / 365), at = now() + h * DAY;
  const chg = (tt, x, dv) => tt.reduce((s, t) => s + value(t, t.spot * (1 + x * t.beta), Math.min(at, t.firstExp), dv) - t.model0, 0);
  const grid = (tt) => WI_IV.map(([pts]) => WI_SD.map((k) => chg(tt, k * sd, pts / 100)));
  const G = T.map((t) => greeks(t));
  out.what_if[h] = {sd, grid: grid(T), accounts: accts.map((a) => { const tt = T.filter((t) => label(t) === a);
    return {a, worst: Math.min(...grid(tt).flat()), d: tt.reduce((s, t) => s + G[T.indexOf(t)].dollarDelta1pct * t.beta, 0) / (0.01 * INPUT.spx)}; })};
});
// capitalView (web/risk.js:159-176) numbers
const mgAll = T.reduce((a, t) => a + (t.margin || 0), 0) || 1;
const thetaAll = T.reduce((a, t) => a + (ok(t.paceNow) ? t.paceNow * (t.margin || 0) / 100 : 0), 0);
const slowT = T.filter((t) => t.speed === "slow");
out.capital = {bookPace: 100 * thetaAll / mgAll, thetaAll, slowMg: slowT.reduce((a, t) => a + (t.margin || 0), 0), slowN: slowT.length,
  gap: T.reduce((a, t) => a + Math.max(t.gapDay || 0, 0), 0),
  buckets: BUCKETS.map(([lo, hi, lab]) => { const tt = T.filter((t) => ok(t.entryDte) && t.entryDte >= lo && t.entryDte <= hi); if (!tt.length) return null;
    const mg = tt.reduce((a, t) => a + (t.margin || 0), 0), pnl = tt.reduce((a, t) => a + (t.pnlNow || 0), 0);
    const dd = tt.reduce((a, t) => a + (t.dollarDay || 0), 0), days = tt.reduce((a, t) => a + Math.max(t.ditNow || 0, 1), 0) / tt.length;
    const th = tt.reduce((a, t) => a + (ok(t.paceNow) ? t.paceNow * (t.margin || 0) / 100 : 0), 0);
    return {lab, n: tt.length, mg, pnl, days, pd: mg ? 100 * dd / mg : null, pn: mg ? 100 * th / mg : null}; }).filter(Boolean)};
out.xs = xsPct;
OUT = out;`;
ctx.INPUT = input;
vm.runInContext(code + "\n" + harness, ctx);
process.stdout.write(JSON.stringify(ctx.OUT));
