// The new layout's Log (C36): P&L, Lessons, Tests and the ONE check.
import { lazy } from "react";
import { PnlView } from "../tabs/risk/pnl";
import { useRoute } from "../ui/route";
import { logAt, type LogId } from "./logLogic";

const PAGE: Record<LogId, React.ComponentType> = { pnl: () => <PnlView sub="history" fresh />, lessons: lazy(() => import("./Lessons")), tests: lazy(() => import("./Tests")), one: lazy(() => import("./OneCheck")) };

export default function Log() {
  const r = useRoute(), View = PAGE[logAt(`${r.tab}/${r.sub}`)?.page.id ?? "pnl"];
  return <View />;
}
