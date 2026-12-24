// Opening the change he planned with an alert: it goes into the Modeler beside whatever he has there, priced again from now.
import type { OwnAlert } from "../../ui/ownalerts";
import { goWith } from "../../ui/route";
import { read, slotKey, write } from "../model/bits";
import { withPick } from "../model/findlogic";
import { restore } from "../model/logic";

export function openPlan(a: Pick<OwnAlert, "symbol" | "trade" | "plan">) {
  if (!a.plan) return;
  const key = slotKey(a.symbol, a.trade), got = withPick(restore(read(key)), { key: null, name: a.plan.name, lots: a.plan.lots, legs: a.plan.legs });
  write(key, got.sc);
  goWith("model", "trade", { t: a.symbol, base: a.trade, pick: got.id });
}
