// The flashcards' state, for the PC and the phone: which cards are left, which one is up, and what he knows. Kept in the browser he uses.
import { useEffect, useMemo, useState } from "react";
import { again, deck, knownOf, left, mixed, skip, type Card, type Known, type Mode, type TradePlan } from "./plans";

const read = (k: string): Known => { try { return knownOf(JSON.parse(localStorage.getItem(k) ?? "null")); } catch { return {}; } };
export function useDeck(rows: TradePlan[], mode: Mode, on: string, key: string) {
  const [known, setKnown] = useState<Known>(() => read(key)), [seed, setSeed] = useState(0), [flipped, setFlipped] = useState(false);
  const cards = useMemo(() => deck(rows, mode, on), [rows, mode, on]);
  const start = () => mixed(left(cards, known), seed).map((c) => c.id), [queue, setQueue] = useState<string[]>(start);
  useEffect(() => { setQueue(start()); setFlipped(false); }, [cards, seed]);   // eslint-disable-line react-hooks/exhaustive-deps
  const save = (k: Known) => { setKnown(k); try { localStorage.setItem(key, JSON.stringify(k)); } catch { /* private window */ } };
  const move = (q: string[]) => { setQueue(q); setFlipped(false); };
  const cur: Card | null = cards.find((c) => c.id === queue[0]) ?? null, done = cards.filter((c) => known[c.id]).length;
  return { cards, cur, done, known, flipped, mix: seed !== 0,
    flip: () => setFlipped((f) => !f), again: () => move(again(queue)), next: () => move(skip(queue, 1)), back: () => move(skip(queue, -1)),
    got: () => { if (cur) { save({ ...known, [cur.id]: true }); move(queue.slice(1)); } },
    shuffle: () => setSeed((s) => (s ? 0 : Date.now() % 1e9 || 1)),
    /** Forgets what he knows in this deck only. */
    restart: () => { const k = { ...known }; for (const c of cards) delete k[c.id]; save(k); move(mixed(cards, seed).map((c) => c.id)); } };
}
