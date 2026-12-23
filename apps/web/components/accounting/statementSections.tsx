"use client";

/**
 * How a Schedule III statement is drawn: a section with its lines and total, the column heads, a step of the profit and loss account and a
 * grand total. The Schedule III report and the year-end statements of a company that follows Ind AS draw from these, so one line looks the
 * same on both. On a phone the caption has the line to itself and the two amounts sit under it, because two columns of amounts leave a
 * caption no room beside them.
 */

import { Fragment } from "react";
import { formatPaise } from "@/lib/services/formatting";
import type { StatementLine, StatementSection } from "@/lib/accounting/divisionIi";

export type DrawAmount = (figure: number | null | undefined) => string;

/** Schedule III presents amounts in brackets when negative, and an em dash for
 *  nil. A missing COMPARATIVE is different from a nil one and renders blank —
 *  see the comparatives banner for why. */
export function amount(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "";
  if (paise === 0) return "—";
  return paise < 0 ? `(${formatPaise(Math.abs(paise))})` : formatPaise(paise);
}

const ROW = "flex flex-wrap sm:flex-nowrap items-baseline justify-end px-4";
const CAPTION = "basis-full sm:basis-0 sm:flex-1";
// Half the row on a phone, so the two years stay beside each other in a narrow column too.
const WIDTH = "w-1/2 max-w-32 sm:w-36 sm:max-w-none text-right";
const FIGURE = `tabular-nums ${WIDTH}`;

/** The parts a line adds up from, under it and smaller. An amount nobody can work out yet is said in words, never left blank. */
function LineParts({ line, showPrior, draw }: { line: StatementLine; showPrior: boolean; draw: DrawAmount }) {
  const cell = (paise: number | null) => (paise === null ? "Not known yet" : draw(paise));
  return (
    <>
      {(line.parts ?? []).map((part) => (
        <div key={part.label} className="flex flex-wrap items-baseline justify-end px-4 py-1.5 border-b border-ps-border">
          {/* The statute's own label is a sentence long, so it has the line to itself and the amounts sit under it. */}
          <span className="text-xs text-ps-label basis-full pl-4">{part.label}</span>
          <span className="text-xs tabular-nums text-ps-body w-28 sm:w-36 text-right">{cell(part.paise)}</span>
          {showPrior && (
            <span className="text-xs tabular-nums text-ps-label w-28 sm:w-36 text-right">{cell(part.prior_paise)}</span>
          )}
        </div>
      ))}
      {(line.parts_notes ?? []).map((note) => (
        <p key={note} className="px-4 py-1.5 pl-8 text-2xs text-ps-label border-b border-ps-border">{note}</p>
      ))}
    </>
  );
}

/**
 * One statutory section, with the preceding period's corresponding amounts
 * beside it.
 *
 * Schedule III General Instructions para 5: "the corresponding amounts
 * (comparatives) for the immediately preceding reporting period for ALL items
 * shown in the Financial Statements including notes shall also be given." A
 * one-column balance sheet is not a Schedule III balance sheet, so the second
 * column is not optional styling — it is the disclosure.
 *
 * `showPrior` comes from the document, not from whether a number happens to be
 * present: with no preceding period there is no column at all, rather than a
 * column of blanks a reader would take for nil.
 */
export function SectionTable({ section, showPrior, draw = amount }: { section: StatementSection; showPrior: boolean; draw?: DrawAmount }) {
  return (
    <div className="mb-4">
      <div className="bg-ps-bg px-4 py-2 border-b border-ps-border">
        <p className="text-xs font-semibold text-ps-body uppercase tracking-wide">{section.heading}</p>
      </div>
      {section.lines.map((line) => (
        <Fragment key={line.label}>
        <div className={`${ROW} py-2 border-b border-ps-border last:border-b-0`}>
          <span className={`text-sm text-ps-body ${CAPTION} ${line.indent ? "pl-4" : ""}`}>{line.label}</span>
          <span className={`text-sm text-ps-ink font-medium ${FIGURE}`}>{draw(line.paise)}</span>
          {showPrior && <span className={`text-sm text-ps-label ${FIGURE}`}>{draw(line.prior_paise)}</span>}
        </div>
        <LineParts line={line} showPrior={showPrior} draw={draw} />
        </Fragment>
      ))}
      {/* A heading over one line, as share application money is, needs no total of the same amount under it. */}
      {section.lines.length !== 1 && <div className={`${ROW} py-2.5 bg-brand-surface font-semibold`}>
        <span className={`text-sm text-brand-dark ${CAPTION}`}>{section.totalLabel ?? `Total`}</span>
        <span className={`text-sm text-brand ${FIGURE}`}>{draw(section.total_paise)}</span>
        {showPrior && <span className={`text-sm text-ps-label ${FIGURE}`}>{draw(section.prior_total_paise)}</span>}
      </div>}
    </div>
  );
}

/** The column heads. Without them the second column is an unlabelled number. */
export function ColumnHeads({ current, prior }: { current: string; prior: string | null }) {
  return (
    <div className="flex items-baseline justify-end px-4 py-1.5 border-b border-ps-border bg-white">
      <span className={`text-3xs uppercase tracking-wide text-ps-label ${WIDTH}`}>{current}</span>
      {prior && (
        <span className={`text-3xs uppercase tracking-wide text-ps-hint ${WIDTH}`}>{prior}</span>
      )}
    </div>
  );
}

/** A grand total row, in the same two-column grid as everything above it. */
export function GrandTotal({ label, paise, prior, showPrior, draw = amount }: {
  label: string; paise: number; prior: number | null; showPrior: boolean; draw?: DrawAmount;
}) {
  return (
    <div className={`${ROW} py-3 bg-brand text-white font-bold`}>
      <span className={`text-sm ${CAPTION}`}>{label}</span>
      <span className={`text-sm ${FIGURE}`}>{draw(paise)}</span>
      {showPrior && <span className={`text-sm text-brand-light ${FIGURE}`}>{draw(prior)}</span>}
    </div>
  );
}

/** The rows of a profit and loss account under its expenses: the lines, and the profit struck after each group of them. */
export function ProfitSteps({ rows, showPrior, draw = amount }: { rows: StatementLine[]; showPrior: boolean; draw?: DrawAmount }) {
  const last = rows.length - 1;
  return (
    <div className="mx-4 mb-4 mt-2 border border-ps-border rounded-lg overflow-hidden">
      {rows.map((row, i) => (i === last && row.is_total
        ? <GrandTotal key={row.label} label={row.label} paise={row.paise} prior={row.prior_paise ?? null} showPrior={showPrior} draw={draw} />
        : (
          <div key={row.label} className={`${ROW} py-2.5 border-b border-ps-border ${row.is_total ? "bg-ps-bg" : ""}`}>
            <span className={`text-sm ${CAPTION} ${row.is_total ? "font-semibold text-ps-ink" : "text-ps-body pl-4"}`}>{row.label}</span>
            <span className={`text-sm ${FIGURE} ${row.is_total ? "font-bold text-ps-ink" : "text-ps-ink"}`}>{draw(row.paise)}</span>
            {showPrior && <span className={`text-sm text-ps-label ${FIGURE}`}>{draw(row.prior_paise)}</span>}
          </div>
        )))}
    </div>
  );
}
