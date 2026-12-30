"use client";
/** The list of one kind of document that comes before the invoice or the bill (quotations, orders, challans, goods receipts), and the lines of one: a row for each, its first cell
 *  the button that opens it. With a `list` it has the search box and the headings that order it (POST-A-157). */
import type { ReactNode } from "react";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import type { List } from "@/lib/table/useList";

export function CycleTable<T>({ head, rows, empty, onRow, list, label = "" }: {
  /** A heading, or a heading and what of `list` it orders by. */
  head: readonly (string | readonly [string, string])[];
  rows: ReactNode[][];
  empty: string;
  /** Opens the row at this place of `rows`. */
  onRow?: (index: number) => void;
  list?: List<T>;
  /** What the search box searches, in words: "Search the quotations". */
  label?: string;
}) {
  if (!rows.length && !list?.total) return <p className="p-4 text-sm text-ps-hint">{empty}</p>;
  const cell = "px-3 py-2";
  return (
    <div className="overflow-x-auto rounded border border-ps-border">
      {list && <ListSearch list={list} label={label} of="this page's client" />}
      <table className="w-full text-sm">
        <thead className="bg-ps-muted text-left text-xs uppercase text-ps-label">
          <tr>
            {head.map((h) => (typeof h === "string"
              ? <th key={h} className={cell}>{h}</th>
              : list ? <SortTh key={h[0]} list={list} by={h[1]} className={cell}>{h[0]}</SortTh> : <th key={h[0]} className={cell}>{h[0]}</th>))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} onClick={onRow ? () => onRow(i) : undefined} className={`border-t border-ps-border ${onRow ? "cursor-pointer hover:bg-ps-hover" : ""}`}>
              {r.map((c, j) => (
                <td key={j} className="px-3 py-2 tabular-nums">
                  {onRow && j === 0 ? (
                    // A click anywhere in the row opens it; its first cell is also a button, so the keyboard reaches what is inside the row.
                    <button type="button" className="text-left text-link underline-offset-2 hover:underline focus-visible:underline" onClick={(e) => { e.stopPropagation(); onRow(i); }}>{c}</button>
                  ) : c}
                </td>
              ))}
            </tr>
          ))}
          {list && <NoMatchRow list={list} span={head.length} />}
        </tbody>
      </table>
    </div>
  );
}
