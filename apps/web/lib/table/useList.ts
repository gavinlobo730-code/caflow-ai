"use client";
import { useEffect, useState } from "react";
import { listRows, nextSort, type ListValues } from "./listRows";
import { pruneSelection } from "./pruneSelection";
import type { SortState } from "./types";

export interface List<T> {
  /** The rows to draw. */
  rows: T[];
  total: number;
  query: string;
  setQuery: (query: string) => void;
  sort: SortState | null;
  sortBy: (key: string) => void;
}

/** Search and order for a table that draws its own rows. `values` names what a row can be ordered by; `ListSearch`, `SortTh` and `NoMatchRow` (components/ui/list-tools) draw the rest. */
export function useList<T>(rows: readonly T[], values: ListValues<T>, first: SortState | null = null): List<T> {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState(first);
  // Worked out at each draw and not kept: a value may read something beside the rows (a client's name from a map), and a list drawn whole is short enough for it to cost nothing.
  return { rows: listRows(rows, values, query, sort), total: rows.length, query, setQuery, sort, sortBy: (key) => setSort((now) => nextSort(now, key)) };
}

/** What is ticked names only rows on the screen (`pruneSelection`): a row that a search or a fresh read takes off the list is no longer chosen, so an action on "3 selected" acts on
 *  three rows a person can see. */
export function useShownSelection(shownIds: readonly string[], setSelected: (change: (now: Set<string>) => Set<string>) => void): void {
  const shown = shownIds.join("\n");
  useEffect(() => { setSelected((now) => pruneSelection(now, shown.split("\n"))); }, [shown, setSelected]);
}
