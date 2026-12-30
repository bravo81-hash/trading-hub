// The new layout's Book (C32 step 2): Now, What if, Limits and Hedge.
import { lazy } from "react";
import { bookAt, type BookId } from "./bookLogic";
import BookNow from "./BookNow";

const PAGE: Partial<Record<BookId, React.ComponentType>> = { now: BookNow, if: lazy(() => import("./WhatIf")), limits: lazy(() => import("./LimitRoom")), hedge: lazy(() => import("./HedgePick")) };

export default function Book() {
  const View = PAGE[bookAt(window.location.hash.replace(/^#/, "").split("?")[0])?.page.id ?? "now"] ?? BookNow;
  return <View />;
}
