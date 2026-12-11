/**
 * How a financial statement (the Profit and Loss, the Balance Sheet) is shaped (POST-A-707, "Shape this report"), held in its
 * address so a shaped statement can be linked, opened in a new tab and saved under "My reports". It names a period by its
 * kind ("this financial year"), never by a year, so a saved statement opens on the year being looked at; only a custom range
 * carries its own dates, because those dates are the choice. Every figure is still the server's statement for each window.
 */
import type { Granularity, PeriodMode } from "../dates/periods.ts";

export const STATEMENT_PERIODS: readonly PeriodMode[] = ["today", "yesterday", "this_week", "last_3_months", "this_fy", "last_fy", "all_time", "custom"];
export const STATEMENT_COLUMNS: readonly Granularity[] = ["total", "month", "quarter", "year"];

export interface StatementShape {
  period: PeriodMode;
  /** A custom range's ends (YYYY-MM-DD), or "" while not given. */
  from: string;
  to: string;
  /** One total column, or the period split by month, quarter or year. */
  by: Granularity;
  /** Set the same period a year before beside it (one column each). */
  compare: boolean;
}

export const STATEMENT_OWN_SHAPE: StatementShape = { period: "this_fy", from: "", to: "", by: "total", compare: false };

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

export function readStatementShape(params: { get(name: string): string | null }): StatementShape {
  const period = STATEMENT_PERIODS.find((p) => p === params.get("period")) ?? "this_fy";
  const by = STATEMENT_COLUMNS.find((g) => g === params.get("by")) ?? "total";
  const day = (v: string | null) => (v !== null && ISO_DAY.test(v) ? v : "");
  return {
    period,
    from: period === "custom" ? day(params.get("from")) : "",
    to: period === "custom" ? day(params.get("to")) : "",
    by,
    compare: params.get("compare") === "previous",
  };
}

/** The shape written back into an address: only what differs from the statement's own shape is written. */
export function writeStatementShape(base: URLSearchParams, shape: StatementShape): URLSearchParams {
  const q = new URLSearchParams(base);
  const put = (k: string, v: string, own: string) => { if (v && v !== own) q.set(k, v); else q.delete(k); };
  put("period", shape.period, "this_fy");
  put("from", shape.period === "custom" ? shape.from : "", "");
  put("to", shape.period === "custom" ? shape.to : "", "");
  put("by", shape.by, "total");
  put("compare", shape.compare ? "previous" : "", "");
  return q;
}

/** Whether a shape differs from the statement's own (this financial year, one total, nothing beside it). */
export const isShaped = (shape: StatementShape): boolean =>
  shape.period !== "this_fy" || shape.by !== "total" || shape.compare;
