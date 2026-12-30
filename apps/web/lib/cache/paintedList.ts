/**
 * A list screen's door to stale-while-revalidate (POST-A-124): the last answer is drawn at once, the real read ALWAYS follows, and the latest question wins.
 *
 * `read` draws through `show` once with the last answer (if there is one) and once with the real one. It says how the real read ended, so the screen decides
 * what to say: a read that failed under a painted list leaves the list up and says it may not be current; one that failed with nothing painted is an error as
 * it was before. A read overtaken by a later one (another client, another period, a Refresh) draws nothing.
 *
 * A SCREEN THAT ASKS AGAIN ASKS THE SERVER AGAIN (POST-A-974). One request serves two callers who ask together; it does not serve the same screen's second
 * question while its first is still out, which is what Retry and Refresh are: they waited on the very request that was stuck.
 *
 * `paintedFrom` is when the list on screen was read while it is the last answer, and null once it is the current one: `<PaintedListNote>` says it.
 */
import { useCallback, useRef, useState } from "react";
import { askAgain, readKey, readStale } from "./readCache.ts";

export type PaintedOutcome = { latest: boolean; painted: boolean; error: unknown };

/** The rule with no React in it, so that it is tested as plain code. */
export class PaintedReader {
  private question = 0;
  /** This screen's own reads still out, by key. */
  private readonly out = new Map<string, number>();

  async read<T>(parts: string[], fetcher: () => Promise<T>, show: (data: T, readAt: number | null) => void): Promise<PaintedOutcome> {
    const mine = ++this.question;
    const key = readKey(parts);
    let painted = false;
    if (this.out.get(key)) askAgain(key);
    this.out.set(key, (this.out.get(key) ?? 0) + 1);
    try {
      const data = await readStale(key, fetcher, (last, readAt) => { painted = true; show(last, readAt); });
      if (mine !== this.question) return { latest: false, painted, error: null };
      show(data, null);
      return { latest: true, painted, error: null };
    } catch (error) {
      return { latest: mine === this.question, painted, error: error ?? new Error("The read failed.") };
    } finally {
      this.out.set(key, (this.out.get(key) ?? 1) - 1);
    }
  }
}

export function usePaintedList() {
  const [paintedFrom, setPaintedFrom] = useState<number | null>(null);
  const reader = useRef(new PaintedReader());
  const read = useCallback(<T,>(parts: string[], fetcher: () => Promise<T>, show: (data: T) => void): Promise<PaintedOutcome> =>
    reader.current.read(parts, fetcher, (data, readAt) => { setPaintedFrom(readAt); show(data); }), []);
  return { paintedFrom, read };
}
