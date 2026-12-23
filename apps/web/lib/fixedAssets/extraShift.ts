/**
 * Extra shift depreciation on the screen (Schedule II Part C Note 6, POST-A-597): which class an asset is, and the days of a month it worked double
 * or triple shift. The server holds the classes, judges the days and works out what they add; this reads its answer and the two boxes.
 */

/** The one category whose classes can bear it. Every class the Schedule does not mark NESD is plant and machinery. */
export const EXTRA_SHIFT_CATEGORY = "Plant & Machinery";

export type ShiftClass = { key: string; item: string; label: string; useful_life_years: number };
export type RecordedMonth = { month: string; double_days: number; triple_days: number; charged: boolean; days_in_month: number };
export type ExtraShift = {
  extra_shift_class: string | null; note: string; classes: ShiftClass[]; months_open: string[]; recorded: RecordedMonth[];
};

/** The server's answer, or null where it is not one: a list that did not arrive is never read as "none recorded". */
export function readExtraShift(data: unknown): ExtraShift | null {
  if (typeof data !== "object" || data === null) return null;
  const d = data as Record<string, unknown>;
  if (!Array.isArray(d.classes) || !Array.isArray(d.months_open) || !Array.isArray(d.recorded)) return null;
  return {
    extra_shift_class: typeof d.extra_shift_class === "string" ? d.extra_shift_class : null, note: typeof d.note === "string" ? d.note : "",
    classes: d.classes as ShiftClass[], months_open: d.months_open as string[], recorded: d.recorded as RecordedMonth[],
  };
}

/** A typed number of days, a blank being none, or null where it is not a whole number of days a month can hold. */
export function readDays(typed: string): number | null {
  const text = typed.trim();
  if (text === "") return 0;
  return /^\d{1,2}$/.test(text) && Number(text) <= 31 ? Number(text) : null;
}

export function shiftWords(m: Pick<RecordedMonth, "double_days" | "triple_days">): string {
  const said = ([["double", m.double_days], ["triple", m.triple_days]] as const)
    .filter(([, n]) => n > 0).map(([name, n]) => `${n} day${n === 1 ? "" : "s"} on ${name} shift`);
  return said.join(", ");
}
