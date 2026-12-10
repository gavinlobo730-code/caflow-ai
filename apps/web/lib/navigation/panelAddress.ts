/**
 * A panel a list row opens, as an address a new tab can open (POST-A-588).
 *
 * A list row that opens a panel inside its page (a task's detail, a stock item's ledger) had no address of its own, so a
 * middle-click, a Ctrl or Cmd-click or "Open link in new tab" had nothing to open. Each such list keeps the open row in its
 * address as `?<name>=<id>`: the list reads it once, after its rows have been read, and opens that row's panel; after that the
 * open row is mirrored into the address (and taken out of it when the panel closes), leaving every other parameter as it was.
 * An address naming a row the list does not hold opens nothing and says so in the list's own words, never silently.
 */
import { useEffect, useRef, useState } from "react";

/** One task opened in the Tasks list's detail panel. */
export function taskHref(taskId: string): string {
  return `/tasks?task=${encodeURIComponent(taskId)}`;
}

/** One stock item's ledger opened from a client's stock register. */
export function stockItemHref(clientId: string, itemId: string): string {
  return `/clients/${clientId}/inventory?item=${encodeURIComponent(itemId)}`;
}

/** One credit or debit note opened from its list on a client's Sales or Purchases page (the note's drawer). */
export function noteHref(clientId: string, side: "sales" | "purchases", tab: "credit-notes" | "debit-notes", noteId: string): string {
  return `/clients/${clientId}/${side}?tab=${tab}&note=${encodeURIComponent(noteId)}`;
}

/** One bank entry opened from a client's bank entries (the entry's detail). */
export function bankEntryHref(clientId: string, entryId: string): string {
  return `/clients/${clientId}/bank?tab=entries&entry=${encodeURIComponent(entryId)}`;
}

/** The id an address names for a panel, or null. */
export function panelParam(search: string, name: string): string | null {
  const v = new URLSearchParams(search).get(name);
  return v && v.trim() ? v.trim() : null;
}

/** The same address with the panel's id put in (or taken out, for null), every other parameter as it was. */
export function withPanelParam(pathname: string, search: string, name: string, id: string | null): string {
  const p = new URLSearchParams(search);
  if (id) p.set(name, id); else p.delete(name);
  const qs = p.toString();
  return qs ? `${pathname}?${qs}` : pathname;
}

/**
 * Opens the row the address names once the list is `ready` (read, and read without a failure), and keeps the open row in the
 * address after. Returns the sentence to show when the address named a row the list does not hold, else null.
 */
export function usePanelAddress<T extends { id: string }>(name: string, {
  ready, rows, openId, open, missing,
}: {
  ready: boolean;
  rows: T[];
  openId: string | null;
  open: (row: T) => void;
  missing: (id: string) => string;
}): string | null {
  const asked = useRef(false);
  const [miss, setMiss] = useState<string | null>(null);
  useEffect(() => {
    if (asked.current || !ready) return;
    asked.current = true;
    const id = panelParam(window.location.search, name);
    if (!id) return;
    const row = rows.find((r) => r.id === id);
    if (row) open(row); else setMiss(missing(id));
  }, [name, ready, rows, open, missing]);
  useEffect(() => {
    if (!asked.current) return;
    const next = withPanelParam(window.location.pathname, window.location.search, name, openId);
    if (next !== `${window.location.pathname}${window.location.search}`) window.history.replaceState(null, "", next);
    if (openId) setMiss(null);
  }, [name, openId]);
  return miss;
}

/**
 * The same for a panel that reads its own record by id (a bank entry's detail, which fetches the entry and says so in its own
 * words when it cannot): the id the address names is opened once the list has first been read, whether or not the page of the
 * list on screen holds that row, because a list read a page at a time may hold it on another page. The open row is kept in the
 * address after, as above.
 */
export function usePanelAddressById(name: string, { ready, openId, open }: {
  ready: boolean;
  openId: string | null;
  open: (id: string) => void;
}): void {
  const asked = useRef(false);
  useEffect(() => {
    if (asked.current || !ready) return;
    asked.current = true;
    const id = panelParam(window.location.search, name);
    if (id) open(id);
  }, [name, ready, open]);
  useEffect(() => {
    if (!asked.current) return;
    const next = withPanelParam(window.location.pathname, window.location.search, name, openId);
    if (next !== `${window.location.pathname}${window.location.search}`) window.history.replaceState(null, "", next);
  }, [name, openId]);
}
