// System → Guide (M1): daily routine, glossary, and what to do when something looks wrong. From OD's Guide tab and
// TM /guide, rewritten for the four areas (23 Dec 2026).
import { useState } from "react";
import { ITabs, Panel, Table } from "../../ui/components";

const ROUTINE: [string, string][] = [
  ["The line on top", "One line on every screen: is TWS live, and is what this screen uses from now? Amber names what is old. Refresh reads only that (key R)."],
  ["Today (T)", "The last hour as one list on the left; the task you pick opens in the middle and the list stays. Work down it: Ready? · Open trades · New trades · Stage and finish. J and K move, D marks a trade done, S skips it with a note."],
  ["Look up", "Market, events, limits, rules and a plan check open beside the task, so you never lose your place. Leave Today and a button brings you back to the same task."],
  ["Trade plans", "Book, Trades, Trade plans: every open trade on one calendar. Red means act today. Click one for its whole plan: each way out, how near it is, and your own target, stop and date."],
  ["Modeler", "Ideas, Modeler: type a ticker, compare up to four trades, read the plan, send one to Stage. On a trade you hold it shows existing, modeled and combined."],
  ["Limits", "Book, Limits: type a value and see at once what your open trades use of it. It stays a trial until you press Keep. A looser value starts at the next US session."],
  ["Sending an order", "The check list beside Send says what stands: price, verdict, limits, size. Old or model prices stop a new trade; anything else only warns. You press Transmit in TWS yourself."],
  ["Book (B)", "What you hold: a graph and an exit plan per trade, the whole book's risk, what-if moves, limits, P&L, stocks held, and ONE against IBKR."],
  ["Ideas (I)", "What you could trade: every index structure, stock ideas and the bounce, and the market behind them."],
  ["Review (V)", "Your closed trades, how the hub's calls did, the tests, and the patterns to learn."],
  ["Find anything (Ctrl K)", "Type a screen's name or what it is for: limits, gap, statement. The old names work too: Session, Readiness, Held & rolls."],
  ["After the close", "The hub records the option surface at 15:40 ET, the final NAV after 16:15 ET, and reads the IBKR statement (Flex) the next morning."],
];
const GLOSS: [string, string][] = [
  ["DTE / DIT", "days to expiry / days in trade"], ["σ (sigma)", "one standard deviation of the expected move: spot × IV × √(days/365)"],
  ["IV / RV", "implied volatility (priced by options) / realised volatility (what the index did, 20 days)"],
  ["VIX/VIX3M", "30-day vs 3-month vol. Below 1 contango (normal); 1 or more backwardation (stress)"],
  ["BWB", "broken-wing butterfly: lower wing wider than the upper. A14 is the put-BWB strategy on SPX/RUT"],
  ["Delta per 1%", "$ change for a 1% market move. Theta: $ per day of time decay. Vega: $ per vol point"],
  ["NAV", "net liquidation value of the account"], ["Frozen quotes", "closing prices TWS returns when the market is shut"],
  ["Missing", "data the hub could not get. Never shown as zero or as a pass"], ["Heuristic / validated", "a rule of thumb vs a result checked against history"],
];
const TROUBLE: [string, string][] = [
  ["The page didn't open when TWS started", "Open http://127.0.0.1:8800 yourself. If it doesn't load, run launcher\\install-launcher.ps1 again, or start it with python -m trading_hub serve in backend."],
  ["\"TWS is not connected\"", "Start TWS and log in, wait 90 seconds, then press Refresh. System (the gear) → Health → Run test says what is wrong in plain words."],
  ["Client ID already in use", "Another app is using client 50. Close it, or change tws.read_client_id in settings.local.yaml."],
  ["Positions show differences", "Usually a fill not yet in ONE, or an expired or assigned leg. Use the ONE import file or fix the trade in ONE."],
  ["\"no ONE report\"", "Export a fresh ONE Summary/Detail report to Downloads or Documents, then press Check now under Book → ONE check."],
  ["A week's P&L looks too big", "Check for a deposit: connect IBKR Flex (pnl.flex in settings.local.yaml) or add it under pnl.cash_flows."],
  ["A view says missing or stale", "Press Refresh. Today → Fresh data says what is old and why; System → Data sources lists every source with its last error."],
  ["Anything else", "Run python -m trading_hub tws-test and look at the hub's console output."],
];

const rows = (x: [string, string][]) => x.map(([a, b]) => ({ a, b }));
const cols = (h1: string, h2: string) => [
  { key: "a", label: h1, render: (r: { a: string }) => <b>{r.a}</b> },
  { key: "b", label: h2, render: (r: { b: string }) => <span className="note">{r.b}</span> }];

const PARTS = [
  { id: "routine", label: "Daily routine", rows: ROUTINE, heads: ["Where", "What it is for"] },
  { id: "trouble", label: "If something looks wrong", rows: TROUBLE, heads: ["What you see", "What to do"] },
  { id: "words", label: "Words used here", rows: GLOSS, heads: ["Term", "Meaning"] },
] as const;

export function Guide() {
  const [id, setId] = useState<(typeof PARTS)[number]["id"]>("routine");
  const p = PARTS.find((x) => x.id === id)!;
  return (
    <Panel title={p.label} right={<ITabs items={PARTS.map((x) => ({ id: x.id, label: x.label }))} value={id} onChange={setId} />}>
      <Table rows={rows(p.rows)} rowKey={(r) => r.a} columns={cols(p.heads[0], p.heads[1])} />
    </Panel>
  );
}
