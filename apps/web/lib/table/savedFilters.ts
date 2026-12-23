/**
 * Named sets of a list's filters, kept in this browser (POST-A-142, the owner's decision of 16-12-2026 for the deadlines list).
 *
 * A saved filter is the search, the filters and the sort: what chooses the rows and puts them in order. It is NOT the columns, the
 * widths or the page size, which are how the list is drawn and are remembered once for the list (`useTablePreferences`).
 *
 * WHAT A SAVED FILTER IS NEVER ALLOWED TO DO: narrow a list to something its own boxes do not show. A filter names its choices by
 * value, and a choice can go: the person it named has nothing on the list now, or the list was opened for one kind of return and has no
 * Type box. Such a part is LEFT OUT and named, never applied where nobody can see it. Dates are kept as they were picked, so each
 * saved filter says in words what it holds and a date that has passed is read before it is used.
 */
import { formatDate } from "../dates/format.ts";
import type { FilterDef, FilterValue, SortState } from "./types.ts";

export interface SavedFilter {
  name: string;
  search: string;
  filters: Record<string, FilterValue>;
  sort: SortState | null;
}

export const NAME_MAX = 40;
export const SAVED_MAX = 20;

type Chosen = Pick<SavedFilter, "search" | "filters" | "sort">;

const isBlank = (v: FilterValue | undefined): boolean =>
  v == null || v === "" || (Array.isArray(v) && v.length === 0)
  || (typeof v === "object" && !Array.isArray(v) && Object.values(v).every((x) => x == null || x === ""));

/** The filters that say something, so an emptied box and one never touched are the same filter. */
function chosen(filters: Record<string, FilterValue>): Record<string, FilterValue> {
  return Object.fromEntries(Object.entries(filters).filter(([, v]) => !isBlank(v)));
}

/** What was stored, or an empty list: a browser's storage is a file anybody can edit, so each entry is read and not trusted. */
export function readSavedFilters(raw: string | null | undefined): SavedFilter[] {
  let list: unknown;
  try { list = JSON.parse(raw ?? "[]"); } catch { return []; }
  if (!Array.isArray(list)) return [];
  return list.filter((x): x is SavedFilter => !!x && typeof x === "object" && typeof (x as SavedFilter).name === "string"
    && typeof (x as SavedFilter).search === "string" && !!(x as SavedFilter).filters && typeof (x as SavedFilter).filters === "object"
    && !Array.isArray((x as SavedFilter).filters))
    .map((x) => ({ name: x.name, search: x.search, filters: x.filters, sort: x.sort && typeof x.sort.key === "string" ? x.sort : null }))
    .slice(0, SAVED_MAX);
}

const sameName = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

export function named(list: readonly SavedFilter[], name: string): SavedFilter | undefined {
  return list.find((x) => sameName(x.name, name));
}

/** The list with this one in it, in the place of one of the same name; or the sentence that says why not. */
export function withSaved(list: readonly SavedFilter[], name: string, now: Chosen): { list: SavedFilter[] } | { problem: string } {
  const called = name.trim().replace(/\s+/g, " ");
  if (!called) return { problem: "Give it a name first." };
  if (called.length > NAME_MAX) return { problem: `Keep the name to ${NAME_MAX} characters.` };
  const filters = chosen(now.filters);
  if (!now.search.trim() && Object.keys(filters).length === 0) return { problem: "Nothing is searched for or filtered, so there is nothing to save." };
  const entry: SavedFilter = { name: called, search: now.search.trim(), filters, sort: now.sort };
  if (named(list, called)) return { list: list.map((x) => (sameName(x.name, called) ? entry : x)) };
  if (list.length >= SAVED_MAX) return { problem: `${SAVED_MAX} are kept at most. Remove one first.` };
  return { list: [...list, entry].sort((a, b) => a.name.localeCompare(b.name)) };
}

export const withoutSaved = (list: readonly SavedFilter[], name: string): SavedFilter[] => list.filter((x) => !sameName(x.name, name));

function offered<T>(def: FilterDef<T>, value: FilterValue): FilterValue {
  if (def.type !== "select") return value;
  const known = new Set(def.options.map((o) => o.value));
  if (Array.isArray(value)) return value.filter((v) => known.has(v));
  return typeof value === "string" && known.has(value) ? value : null;
}

/** What of a saved filter this list can show in its own boxes, and the names of the parts it cannot. */
export function applicable<T>(saved: SavedFilter, defs: readonly FilterDef<T>[], labels: Readonly<Record<string, string>> = {}): Chosen & { leftOut: string[] } {
  const filters: Record<string, FilterValue> = {};
  const leftOut: string[] = [];
  for (const [key, value] of Object.entries(chosen(saved.filters))) {
    const def = defs.find((d) => d.key === key);
    const shown = def ? offered(def, value) : null;
    if (def && !isBlank(shown)) filters[key] = shown;
    if (!def || isBlank(shown) || (Array.isArray(value) && Array.isArray(shown) && shown.length < value.length)) leftOut.push(def?.label ?? labels[key] ?? key);
  }
  return { search: saved.search, filters, sort: saved.sort, leftOut };
}

function inWords<T>(def: FilterDef<T>, value: FilterValue): string {
  if (def.type === "select") {
    const word = (v: string) => def.options.find((o) => o.value === v)?.label ?? "a choice not on this list now";
    return Array.isArray(value) ? value.map(word).join(" or ") : word(String(value));
  }
  if (def.type === "boolean") return value ? def.trueLabel ?? "yes" : def.falseLabel ?? "no";
  const range = (value ?? {}) as { from?: string; to?: string; min?: number; max?: number };
  if (def.type === "dateRange") {
    if (range.from && range.to) return `${formatDate(range.from)} to ${formatDate(range.to)}`;
    return range.from ? `from ${formatDate(range.from)}` : `up to ${formatDate(range.to)}`;
  }
  return "an amount range";
}

/** What a saved filter holds, in one line: "Status: pending · Due Date: 01 Dec 2026 to 31 Dec 2026 · Search: gupta". */
export function describeSaved<T>(saved: Chosen, defs: readonly FilterDef<T>[]): string {
  const parts = defs.filter((d) => !isBlank(saved.filters[d.key])).map((d) => `${d.label}: ${inWords(d, saved.filters[d.key])}`);
  if (saved.search.trim()) parts.push(`Search: ${saved.search.trim()}`);
  return parts.join(" · ");
}

/** The saved filter that is on the list now, if one is exactly it. */
export function inForce(list: readonly SavedFilter[], now: Chosen): SavedFilter | undefined {
  const key = (x: Chosen) => JSON.stringify([x.search.trim(), Object.entries(chosen(x.filters)).sort(([a], [b]) => a.localeCompare(b)), x.sort?.key ?? null, x.sort?.dir ?? null]);
  const want = key(now);
  return list.find((x) => key(x) === want);
}
