/**
 * How a sales or purchase register is shaped (POST-A-707, "Shape this report"), held in its address so a shaped register can be
 * linked, opened in a new tab and saved under "My reports". Every figure is still the server's register; a shape only chooses
 * which of its columns show, whether it is read by month or by party, and whether the year before is set beside it.
 */

/** The columns a register can show besides its label and its total, which always show. */
export const REGISTER_COLUMNS = ["documents", "taxable", "cgst", "sgst", "igst", "cess"] as const;
export type RegisterColumn = (typeof REGISTER_COLUMNS)[number];

export interface RegisterShape {
  group: "month" | "party";
  /** The columns chosen, or null for the register's own choice (every column, cess only where the year has any). */
  cols: RegisterColumn[] | null;
  /** Set the year before beside this one. */
  compare: boolean;
}

export function readRegisterShape(params: { get(name: string): string | null }): RegisterShape {
  const group = params.get("group") === "party" ? "party" : "month";
  const raw = params.get("cols");
  const cols = raw === null ? null : REGISTER_COLUMNS.filter((c) => raw.split(",").includes(c));
  return { group, cols, compare: params.get("compare") === "previous" };
}

/** The shape written back into an address: only what differs from the register's own choice is written. */
export function writeRegisterShape(base: URLSearchParams, shape: RegisterShape): URLSearchParams {
  const q = new URLSearchParams(base);
  if (shape.group === "party") q.set("group", "party"); else q.delete("group");
  if (shape.cols === null) q.delete("cols"); else q.set("cols", shape.cols.join(","));
  if (shape.compare) q.set("compare", "previous"); else q.delete("compare");
  return q;
}

/** Whether a column shows: the chosen ones, or by default every one, with cess only where the year has any. */
export function showsColumn(shape: RegisterShape, col: RegisterColumn, yearHasCess: boolean): boolean {
  if (shape.cols !== null) return shape.cols.includes(col);
  return col !== "cess" || yearHasCess;
}

/** The months of a financial year in its order, April first, as their two-digit numbers. */
export const FY_MONTH_ORDER = ["04", "05", "06", "07", "08", "09", "10", "11", "12", "01", "02", "03"];

/** The twelve months of a financial year label ("2026-27"), April to March, as YYYY-MM: April to December in its first
 *  calendar year, January to March in its second. */
export function fyMonths(fy: string): string[] {
  const first = Number(fy.slice(0, 4));
  return FY_MONTH_ORDER.map((mm) => `${Number(mm) >= 4 ? first : first + 1}-${mm}`);
}
