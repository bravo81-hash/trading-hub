// System → Guide (M1): daily routine, glossary, and what to do when something looks wrong. From OD's Guide tab and
// TM /guide, rewritten for the hub's tabs.
import { useState } from "react";
import { ITabs, Panel, Table } from "../../ui/components";

const ROUTINE: [string, string][] = [
  ["Session", "Opens here. Step 0 Brief: do today, today's pick, events ahead, alerts and the heads-up (event risk, overnight futures, stress). Then 1 Check (go / no-go), 2 Manage, 3 Enter, 4 Stage & wrap. Keys 0-4 jump to a step; rules open from the Brief."],
  ["Positions", "Reconciliation should say every line matches for both accounts. If not, fix ONE (or use the import file) before trusting Risk."],
  ["Risk & P&L", "Check the book move, the gap view and your limits. Plans give each trade's exit lines; Session → Manage shows them as TWS order and alert text."],
  ["Market", "The size call and VIX conditions. Each study says whether it is validated or heuristic."],
  ["Index", "A14, F49, calendars and FLY candidates. Send a candidate to Stage to have it staged in TWS with transmit off."],
  ["Stocks", "The PV scan, structurer and IV sweep (look-only)."],
  ["Review", "Journal, evidence, scoreboard and backtests."],
  ["After the close", "The surface records at 15:40 ET; final NAV after 16:15 ET; the IBKR statement (Flex) the next morning."],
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
  ["\"TWS is not connected\"", "Start TWS and log in, wait 90 seconds, then System → Check now. System → Test TWS connection says what is wrong in plain words."],
  ["Client ID already in use", "Another app is using client 50. Close it, or change tws.read_client_id in settings.local.yaml."],
  ["Positions show differences", "Usually a fill not yet in ONE, or an expired or assigned leg. Use the ONE import file or fix the trade in ONE."],
  ["\"no ONE report\"", "Export a fresh ONE Summary/Detail report to Downloads or Documents, then Check now."],
  ["A week's P&L looks too big", "Check for a deposit: connect IBKR Flex (pnl.flex in settings.local.yaml) or add it under pnl.cash_flows."],
  ["A view says missing or stale", "Check now on System. Each source shows its age and last error under Data sources."],
  ["Anything else", "Run python -m trading_hub tws-test and look at the hub's console output."],
];

const rows = (x: [string, string][]) => x.map(([a, b]) => ({ a, b }));
const cols = (h1: string, h2: string) => [
  { key: "a", label: h1, render: (r: { a: string }) => <b>{r.a}</b> },
  { key: "b", label: h2, render: (r: { b: string }) => <span className="note">{r.b}</span> }];

const PARTS = [
  { id: "routine", label: "Daily routine", rows: ROUTINE, heads: ["Tab", "What to check"] },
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
