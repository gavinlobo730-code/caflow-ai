"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { SlidersHorizontal } from "lucide-react";
import { type PeriodColumn, type Granularity } from "@/lib/dates/periods";
import { STATEMENT_OWN_SHAPE, isShaped, writeStatementShape, type StatementShape } from "@/lib/reports/statementShape";

/**
 * "Shape this report" for a financial statement (POST-A-707): the panel opens beside the statement when asked for, so the
 * figures change as it is set and the statement keeps its width the rest of the time. It chooses the columns (one total, or
 * the period by month, quarter or year) and whether the same period a year before is set beside it; the period itself is the
 * picker above the statement. Every column is the server's own statement for its window.
 */

const BY_LABEL: Record<Granularity, string> = { total: "One total", month: "By month", quarter: "By quarter", year: "By year" };

export function StatementShapePanel({ idPrefix, shape, onChange, open, yearBefore, canCompare = true }: {
  idPrefix: string;
  /** False where a statement's columns are one window added up (the cash flow), so a year set beside it would be added in. */
  canCompare?: boolean;
  shape: StatementShape;
  onChange: (next: StatementShape) => void;
  open: boolean;
  /** The window set beside the chosen one, or null where there is none to ask for. */
  yearBefore: PeriodColumn | null;
}) {
  const params = useSearchParams();
  return (
    <aside className={`rounded-xl border border-ps-border bg-white p-4 shadow-sm print:hidden lg:w-64 lg:shrink-0 ${open ? "" : "hidden"}`}
      aria-label="Shape this report">
      <p className="flex items-center gap-1.5 text-xs font-semibold text-ps-ink"><SlidersHorizontal size={13} aria-hidden /> Shape this report</p>
      <fieldset className="mt-3" disabled={canCompare && shape.compare}>
        <legend className="text-3xs font-medium uppercase tracking-wide text-ps-hint">Columns</legend>
        {(Object.keys(BY_LABEL) as Granularity[]).map((g) => (
          <label key={g} className="mt-1.5 flex items-center gap-2 text-xs text-ps-body">
            <input type="radio" name={`${idPrefix}-by`} checked={(canCompare && shape.compare ? "total" : shape.by) === g} onChange={() => onChange({ ...shape, by: g })} />
            {BY_LABEL[g]}
          </label>
        ))}
        {canCompare && shape.compare && <p className="mt-1.5 text-3xs text-ps-hint">With the year before beside it, each period is one column.</p>}
      </fieldset>
      {canCompare && <label className="mt-3 flex items-start gap-2 text-xs text-ps-body">
        <input type="checkbox" className="mt-0.5" checked={shape.compare && yearBefore !== null} disabled={yearBefore === null}
          onChange={(e) => onChange({ ...shape, compare: e.target.checked })} />
        <span>
          {yearBefore ? `Set ${yearBefore.label} beside it` : "Set the year before beside it"}
          <span className="block text-3xs text-ps-hint">
            {yearBefore ? "Each period's own statement, side by side." : "Choose a financial year or a range with both ends: there is no year before all time."}
          </span>
        </span>
      </label>}
      {isShaped(shape) && (
        <Link replace scroll={false} className="mt-3 block text-xs text-link hover:underline"
          href={`?${writeStatementShape(new URLSearchParams(params.toString()), STATEMENT_OWN_SHAPE).toString()}`}>
          Back to the statement&apos;s own shape
        </Link>
      )}
    </aside>
  );
}

/** The button that opens and closes the panel, and, while it is closed, what the statement is shaped to, so a shaped statement
 *  is never mistaken for its own shape. */
export function StatementShapeButton({ open, onToggle, shape, yearBefore, canCompare = true }: {
  canCompare?: boolean;
  open: boolean;
  onToggle: () => void;
  shape: StatementShape;
  yearBefore: PeriodColumn | null;
}) {
  const shaped = [
    !(canCompare && shape.compare) && shape.by !== "total" ? BY_LABEL[shape.by].toLowerCase() : null,
    canCompare && shape.compare && yearBefore ? `beside ${yearBefore.label}` : null,
  ].filter(Boolean);
  return (
    <>
      <button type="button" onClick={onToggle} aria-expanded={open}
        className="inline-flex items-center gap-1.5 rounded border border-ps-border bg-white px-3 py-1 text-xs font-medium text-ps-body hover:bg-ps-bg">
        <SlidersHorizontal size={13} aria-hidden /> {open ? "Close the shaping" : "Shape this report"}
      </button>
      {!open && shaped.length > 0 && <span className="text-xs text-ps-label">Shaped: {shaped.join(", ")}</span>}
    </>
  );
}
