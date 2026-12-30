"use client";
/** The search box, the headings that order and the line for "nothing matches" of a table that draws its own rows (POST-A-157; `lib/table/useList`). */
import * as React from "react";
import { ArrowDown, ArrowUp, ChevronsUpDown, Search, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { SEARCH_FROM } from "@/lib/table/listRows";
import type { List } from "@/lib/table/useList";

/** The box, once the list is long enough to need it. `label` says what is searched, for somebody who hears it: "Search the billing schedules". */
export function ListSearch<T>({ list, label, className }: { list: List<T>; label: string; className?: string }) {
  if (list.total < SEARCH_FROM && !list.query) return null;
  return (
    <div className={cn("flex items-center gap-3 px-4 py-2 print:hidden", className)}>
      <div className="relative w-64 max-w-full">
        <Search size={13} aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ps-hint" />
        <input value={list.query} onChange={(e) => list.setQuery(e.target.value)} placeholder="Search" aria-label={label}
          className="w-full rounded-lg border border-ps-border bg-white py-1.5 pl-8 pr-7 text-xs text-ps-body placeholder:text-ps-hint" />
        {list.query && (
          <button type="button" aria-label="Clear search" onClick={() => list.setQuery("")} className="absolute right-2 top-1/2 -translate-y-1/2 text-ps-hint hover:text-ps-label"><X size={13} /></button>
        )}
      </div>
      <span role="status" className="text-xs text-ps-hint">{list.query ? `${list.rows.length} of ${list.total}` : ""}</span>
    </div>
  );
}

/** A heading that orders the list. It is a button inside the heading, so a keyboard reaches it and the heading still says how the list is ordered. */
export function SortTh<T>({ list, by, className, children, ...rest }: { list: List<T>; by: string } & React.ThHTMLAttributes<HTMLTableCellElement>) {
  const dir = list.sort?.key === by ? list.sort.dir : null;
  const Icon = dir === null ? ChevronsUpDown : dir === "asc" ? ArrowUp : ArrowDown;
  return (
    <th {...rest} className={className} aria-sort={dir === null ? "none" : dir === "asc" ? "ascending" : "descending"}>
      <button type="button" onClick={() => list.sortBy(by)} className="inline-flex items-center gap-1 rounded text-left tracking-[inherit] [text-transform:inherit] hover:text-ps-ink">
        {children}<Icon size={11} aria-hidden className={cn("shrink-0 print:hidden", dir === null && "text-ps-disabled")} />
      </button>
    </th>
  );
}

/** The one row of a list whose search matches nothing. Drawn after the rows, inside the body. */
export function NoMatchRow<T>({ list, span }: { list: List<T>; span: number }) {
  if (list.rows.length > 0 || list.total === 0) return null;
  return (
    <tr>
      <td colSpan={span}>
        <div className="px-4 py-6 text-center text-xs text-ps-label">
          Nothing here matches “{list.query.trim()}”. <button type="button" onClick={() => list.setQuery("")} className="text-link hover:underline">Clear the search</button>
        </div>
      </td>
    </tr>
  );
}
