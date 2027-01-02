// Three strategies with their trade plans for the demo copy (Strategies.tsx, Plans.tsx). The real ones come from the hub's strategies/plans.yaml.
import type { J } from "./data";

const LIST: J[] = [
  { id: "s0", group: "index", name: "A14 put BWB", say: "Two puts sold below the price, one bought above them and one further below.", status_label: "Keep trading it", tone: "g", ys: [-24, -24, 65, 0, 0, 0], legs: [[1, 90, "P"], [-2, 95, "P"], [1, 99, "P"]],
    when: ["Demo: a calm market"], avoid: ["Demo: a fall that is speeding up"], entry: ["Demo: last hour", "Demo: limit at the mid"], setup: ["Buy 1 put near the price", "Sell 2 puts lower", "Buy 1 put further down"], manage: ["Demo: review at −6%"], exit: [["target", "+7% of margin"], ["stop", "−20% of margin"], ["time", "7 days before expiry"]], gauge: { target: 7, stop: -20, decide: -6, of: "margin" } },
  { id: "s1", group: "options", name: "ZEBRA", say: "Two deep calls bought, one at-the-money call sold.", status_label: "Only on tight quotes", tone: "a", ys: [-13, -13, -13, 0, 10, 20], legs: [[2, 90, "C"], [-1, 100, "C"]],
    when: ["Demo: a steady uptrend"], avoid: ["Demo: wide quotes"], entry: ["Demo: after a small pullback"], setup: ["Buy 2 deep calls", "Sell 1 call at the price"], manage: ["Demo: leave it alone"], exit: [["target", "+50% of the cost"], ["stop", "−30% of the cost"]], gauge: { target: 50, stop: -30, decide: null, of: "the cost" } },
  { id: "s2", group: "options", name: "Bull put spread", say: "A put sold below the price and one bought further down.", status_label: "Keep it small", tone: "g", ys: [-6, -6, 1, 1, 1, 1], legs: [[1, 90, "P"], [-1, 95, "P"]],
    when: ["Demo: sideways or slowly up"], avoid: ["Demo: earnings ahead"], entry: ["Demo: 24 to 45 days out"], setup: ["Sell 1 put below the price", "Buy 1 put lower"], manage: ["Demo: roll only for a credit"], exit: [["target", "50% of the credit"], ["time", "7 days before expiry"]], gauge: null },
];

export function strategiesDemo(): J {
  return {
    strategies: LIST.map((s) => ({ id: s.id, name: s.name, group: s.group === "index" ? "index" : "stocks", say: s.say, status_label: s.status_label, tone: s.tone, wants: ["up", "flat"], xs: [80, 90, 95, 100, 110, 120], ys: s.ys.map((y: number) => y * 100), spot: 100, on: "a $100 stock", legs: s.legs.map(([qty, strike, right]: [number, number, string]) => ({ qty, strike, right, dte: 45 })),
      edge: { value: 0.9, label: "+0.9% a trade", how: "Demo text." }, good: [{ text: "Demo: when it fits", video: false }], bad: [{ text: "Demo: when it doesn't", video: true }], wrong: "Demo: how it loses.", fix: "Demo: what to do.", dte: 45, max_loss: -600, max_gain: 100, exits: ["Take profit at 50%", "Time is up at 7 days to expiry"] })),
    trade_plans: {
      groups: [{ id: "index", label: "Index", say: "SPX and RUT options" }, { id: "options", label: "Options", say: "Options on stocks and ETFs" }],
      rows: LIST.map(({ ys: _ys, legs: _legs, exit, ...s }) => ({ ...s, wants: ["up", "flat"], exit: exit.map(([kind, text]: [string, string]) => ({ kind, text })), turn: ["Demo: what to do with it when the market turns"], test: "Demo text", proof: ["Tested", "Judgement"], note: null, open: null, sketch: null, shape: null })),
    },
  };
}
