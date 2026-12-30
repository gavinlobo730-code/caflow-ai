/**
 * A list's search and order, kept while the tab is open (POST-A-153): a person who opened a row of a list and came back found the whole list again, in its first
 * order, and searched for the same word a second time. `DataTable` keeps its own (`useTablePreferences`).
 *
 * In memory and nowhere else, as the read cache is (`lib/cache/readCache.ts`), because what is typed there is often a client's or an employee's name: a reload
 * starts empty, and a sign-out or a different person signing in on this tab clears it.
 */
import type { SortState } from "./types";

export interface KeptList {
  query: string;
  sort: SortState | null;
}

const kept = new Map<string, KeptList>();

/** Where a list is, what it searches and whose it is name it, so one client's list never opens on another's search. The address alone does not say whose: a screen of the
 *  practice draws the list of whichever client is picked on it, and a card for each team. */
export const listKey = (path: string, searchLabel: string, of: string): string => `${path}|${searchLabel}|${of}`;
export const keptList = (key: string): KeptList | undefined => kept.get(key);
export const keepList = (key: string, now: KeptList): void => { kept.set(key, now); };
export const forgetKeptLists = (): void => { kept.clear(); };

let whose: string | null | undefined;
/** Called at every change of who is signed in on this tab. */
export function bindListsToUser(userId: string | null): void {
  if (whose !== undefined && whose !== userId) forgetKeptLists();
  whose = userId;
}
