// Paging for tables that would otherwise make a screen scroll.
import { ReactNode, useEffect, useState } from "react";

/** Show `n` rows at a time so a table never makes the screen scroll; the pager says how many rows there are in all. */
export function usePaged<R>(rows: R[] | null | undefined, n: number): [R[] | null | undefined, ReactNode] {
  const [p, setP] = useState(0);
  const total = rows?.length ?? 0;
  const pages = Math.max(1, Math.ceil(total / n));
  useEffect(() => { if (p > pages - 1) setP(pages - 1); }, [p, pages]);
  const cur = Math.min(p, pages - 1);
  const slice = rows ? rows.slice(cur * n, cur * n + n) : rows;
  const pager = pages > 1 ? (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center", fontSize: 11.5 }} className="muted num">
      <button className="btn" style={{ padding: "1px 8px" }} disabled={cur === 0} onClick={() => setP(cur - 1)} aria-label="Previous page">‹</button>
      {cur * n + 1}–{Math.min(total, cur * n + n)} of {total}
      <button className="btn" style={{ padding: "1px 8px" }} disabled={cur >= pages - 1} onClick={() => setP(cur + 1)} aria-label="Next page">›</button>
    </span>
  ) : null;
  return [slice, pager];
}
