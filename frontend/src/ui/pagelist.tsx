// A list of buttons that pages instead of scrolling: as many rows as its box has room for.
import { useEffect, useRef, useState } from "react";

/** `rowH`: one row's height with its gap. `at`: the row to keep in view when the page first opens. */
export function useRows(total: number, rowH: number, at = -1) {
  const ref = useRef<HTMLDivElement>(null);
  const [n, setN] = useState(10);
  const [page, setPage] = useState(0);
  const placed = useRef(false);
  useEffect(() => {
    if (!ref.current) return;
    const ob = new ResizeObserver(([e]) => setN(Math.max(3, Math.floor(e.contentRect.height / rowH))));
    ob.observe(ref.current);
    return () => ob.disconnect();
  }, [rowH]);
  const pages = Math.max(1, Math.ceil(total / n));
  useEffect(() => { if (page > pages - 1) setPage(pages - 1); }, [page, pages]);
  useEffect(() => { if (at >= 0 && total && !placed.current) { placed.current = true; setPage(Math.floor(at / n)); } }, [at, total, n]);
  return { ref, n, page: Math.min(page, pages - 1), setPage };
}

export function Pager({ total, n, page, setPage }: { total: number; n: number; page: number; setPage: (p: number) => void }) {
  if (total <= n) return null;
  return (
    <div className="muted num" style={{ display: "flex", gap: 6, alignItems: "center", justifyContent: "flex-end", fontSize: 11.5, paddingTop: 4 }}>
      <button className="btn" style={{ padding: "1px 8px" }} disabled={page === 0} onClick={() => setPage(page - 1)} aria-label="Previous trades">‹</button>
      {page * n + 1}–{Math.min(total, page * n + n)} of {total}
      <button className="btn" style={{ padding: "1px 8px" }} disabled={(page + 1) * n >= total} onClick={() => setPage(page + 1)} aria-label="More trades">›</button>
    </div>
  );
}
