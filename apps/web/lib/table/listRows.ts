/**
 * Search and order for a table that draws its own rows (POST-A-157): the pure half of `useList`, unit-tested on its own.
 *
 * `DataTable` is still the way to draw a list of its own screen: it also has columns to choose, pages, a file and cards on a phone. This is for the table inside a card, whose cells
 * hold pickers and buttons and which would otherwise have neither, so a CA with a hundred and fifty clients read the list from the top to find one.
 */
import { formatDate } from "../dates/format.ts";
import { applySort } from "./process.ts";
import type { SortState } from "./types";

export type ListValue = string | number | boolean | null | undefined;
/** One value a row is ordered by, and found by where it is words or a day. A sum is in paise and a day is as stored, so both are ordered as what they are. */
export type ListValues<T> = Readonly<Record<string, (row: T) => ListValue>>;

const DAY = /^\d{4}-\d{2}-\d{2}/;
/** What a search reads: words, and a day as the screen shows it (05 Oct 2026) and as a person types it (05/10/2026). A number is not read, because it is paise or a count and not
 *  what the screen shows. */
const readable = (v: ListValue): string => (typeof v !== "string" ? "" : DAY.test(v) ? `${formatDate(v)} ${v.slice(8, 10)}/${v.slice(5, 7)}/${v.slice(0, 4)}` : v);

/** The rows that hold every word typed, somewhere in the row and in any order, in the order asked for. Nothing typed and nothing asked is the list as it came. */
export function listRows<T>(rows: readonly T[], values: ListValues<T>, query: string, sort: SortState | null): T[] {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const found = words.length === 0 ? [...rows] : rows.filter((r) => {
    const text = Object.values(values).map((v) => readable(v(r))).join(" ").toLowerCase();
    return words.every((w) => text.includes(w));
  });
  return applySort(found, sort, Object.entries(values).map(([key, accessor]) => ({ key, header: key, accessor })));
}

/** A heading pressed again turns the order round, as `DataTable`'s does. */
export const nextSort = (now: SortState | null, key: string): SortState => ({ key, dir: now?.key === key && now.dir === "asc" ? "desc" : "asc" });

/** How many rows a list has before the box to search it is worth its line. */
export const SEARCH_FROM = 10;
