"use client";
/** The search box, the headings that order and the line for "nothing matches" of a table that draws its own rows (POST-A-157; `lib/table/useList`). */
import * as React from "react";
import { useEffect, useLayoutEffect, useRef } from "react";
import { usePathname } from "next/navigation";
import { ArrowDown, ArrowUp, ChevronsUpDown, Download, Search, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { todayIstISO } from "@/lib/dates/format";
import { keepList, keptList, listKey } from "@/lib/table/keptList";
import { SEARCH_FROM } from "@/lib/table/listRows";
import { downloadShown } from "@/lib/table/shownTable";
import type { List } from "@/lib/table/useList";

/** The box, once the list is long enough to need it, and the way to take the list away as a file. `label` says what is searched, for somebody who hears it ("Search the billing
 *  schedules"), and names the file. `of` says whose list it is: the client's id, the team's, the run's, or the practice. With the page the two are what the search and the
 *  order are kept under, so a list of another client or another run opens whole. `file={false}` is a list that has a file of its own, or is not a table. */
export function ListSearch<T>({ list, label, of, file = true, className }: { list: List<T>; label: string; of: string; file?: boolean; className?: string }) {
  const { query, sort, restore, table } = list;
  const key = listKey(usePathname(), label, of);
  // Before the first paint, so the list does not open whole and then shrink. Once a list: `restore` is new at each draw.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => { restore(keptList(key)); }, [key]);
  // What is on screen as one list gives way to another is still the first one's search, so nothing is kept until the new list has been drawn once.
  const drawn = useRef("");
  useEffect(() => { if (drawn.current === key) keepList(key, { query, sort }); drawn.current = key; }, [key, query, sort]);
  if (list.total < SEARCH_FROM && !query) return null;
  return (
    <div className={cn("flex flex-wrap items-center gap-3 px-4 py-2 print:hidden", className)}>
      <div className="relative w-64 max-w-full">
        <Search size={13} aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ps-hint" />
        <input value={query} onChange={(e) => list.setQuery(e.target.value)} placeholder="Search" aria-label={label}
          className="w-full rounded-lg border border-ps-border bg-white py-1.5 pl-8 pr-7 text-xs text-ps-body placeholder:text-ps-hint" />
        {query && (
          <button type="button" aria-label="Clear search" onClick={() => list.setQuery("")} className="absolute right-2 top-1/2 -translate-y-1/2 text-ps-hint hover:text-ps-label"><X size={13} /></button>
        )}
      </div>
      <span role="status" className="text-xs text-ps-hint">{query ? `${list.rows.length} of ${list.total}` : ""}</span>
      {file && list.rows.length > 0 && (
        <button type="button" onClick={() => { if (table.current) downloadShown(table.current, label, todayIstISO()); }}
          className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-ps-border bg-white px-2.5 py-1.5 text-xs text-ps-label hover:bg-ps-bg">
          <Download size={13} aria-hidden /> Download
        </button>
      )}
    </div>
  );
}

/** A heading that orders the list. It is a button inside the heading, so a keyboard reaches it and the heading still says how the list is ordered. */
export function SortTh<T>({ list, by, className, children, ...rest }: { list: List<T>; by: string } & React.ThHTMLAttributes<HTMLTableCellElement>) {
  const dir = list.sort?.key === by ? list.sort.dir : null;
  const Icon = dir === null ? ChevronsUpDown : dir === "asc" ? ArrowUp : ArrowDown;
  return (
    <th {...rest} ref={(heading) => { if (heading) list.table.current = heading.closest("table"); }} className={className} aria-sort={dir === null ? "none" : dir === "asc" ? "ascending" : "descending"}>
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
