// The new layout's Book (C32 step 2): Now, What if, Limits and Hedge, and the row of tabs above them that also leads to every page they are made of.
import { lazy } from "react";
import { useBackTo } from "../shell/backTo";
import { SLOT, useCounts } from "../shell/navSlot";
import { Badge } from "../ui/components";
import { BOOK, bookAt, type BookId } from "./bookLogic";
import BookNow from "./BookNow";

const PAGE: Partial<Record<BookId, React.ComponentType>> = { now: BookNow, if: lazy(() => import("./WhatIf")), limits: lazy(() => import("./LimitRoom")), hedge: lazy(() => import("./HedgePick")) };

export default function Book() {
  const View = PAGE[bookAt(window.location.hash.replace(/^#/, "").split("?")[0])?.page.id ?? "now"] ?? BookNow;
  return <View />;
}

export function BookTabs({ at, v, onGo }: { at: string; v?: string; onGo: (at: string) => void }) {
  const cur = bookAt(at, v), back = useBackTo(), counts = useCounts();
  if (!cur) return null;
  return (
    <nav className="bk-nav" aria-label="Book">
      <div className="dk-tabs" role="tablist">{BOOK.map((p) => <button key={p.id} role="tab" aria-selected={p === cur.page} className={p === cur.page ? "on" : ""} title={p.say} onClick={() => onGo(p.at)}>{p.label}</button>)}</div>
      {back && <button className="nav-back" onClick={() => onGo(back.at)} title={`Back to what you were doing: ${back.label}`}>← Back to <b>{back.label}</b></button>}
      <span id={SLOT} className="nav-slot" />
      <div className="bk-more"><span>{cur.more ? "" : "Details:"}</span>{cur.more && cur.page.id !== "trades" && <button onClick={() => onGo(cur.page.at)}>← {cur.page.label}</button>}
        {cur.page.id === "trades" && <button className={cur.more ? "" : "on"} onClick={() => onGo(cur.page.at)}>Manage</button>}
        {cur.page.more.map((m) => <button key={m.at} className={m.at === cur.more ? "on" : ""} onClick={() => onGo(m.at)}>{m.label}<Badge n={counts[m.at]} /></button>)}</div>
    </nav>
  );
}
