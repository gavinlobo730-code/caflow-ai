/**
 * The months a rent bill is for (POST-A-723).
 *
 * s.194-I tests the rent "for a month or part of a month" to the landlord against ₹50,000 (its proviso; s.393(1) Table Sl. No. 2(ii) of the
 * 2025 Act), so a bill for rent says which month or months it covers. WHETHER a bill asks is the server's answer (the TDS preview's
 * `tds_aggregate_period`, "month" for a supplier whose section is rent); this module only lists the months to choose from and builds what is
 * sent, which the server checks again (`models/invoices._rent_months_problem`).
 */

export interface RentMonthChoice {
  /** The first day of the month, which is how the server names a month. */
  value: string;
  label: string;
}

import { formatMonthYear } from "../dates/format.ts";

function monthOf(day: string): { y: number; m: number } | null {
  const hit = /^(\d{4})-(\d{2})/.exec(day || "");
  if (!hit) return null;
  const y = Number(hit[1]);
  const m = Number(hit[2]);
  return m >= 1 && m <= 12 ? { y, m } : null;
}

function firstDay(y: number, m: number): string {
  return `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-01`;
}

/** The first day of the month a date falls in, or "" for text that is not a date. */
export function monthStart(day: string): string {
  const at = monthOf(day);
  return at ? firstDay(at.y, at.m) : "";
}

/** "2025-06-01" -> "Jun 2025", in the product's one month format. */
export function monthLabel(day: string): string {
  return monthOf(day) ? formatMonthYear(day, day) : day;
}

/** The months a rent bill dated `billDate` may say it is for: eleven before its own month to eleven after (a bill covers at most twelve
 *  months, in arrears or in advance), with a month already recorded on the bill kept on the list if it falls outside. */
export function rentMonthChoices(billDate: string, recorded?: string | null): RentMonthChoice[] {
  const at = monthOf(billDate);
  const out: RentMonthChoice[] = [];
  if (at) {
    for (let i = -11; i <= 11; i++) {
      const idx = at.m - 1 + i;
      const y = at.y + Math.floor(idx / 12);
      const m = ((idx % 12) + 12) % 12 + 1;
      const value = firstDay(y, m);
      out.push({ value, label: monthLabel(value) });
    }
  }
  const kept = recorded ? monthStart(recorded) : "";
  if (kept && !out.some((c) => c.value === kept)) out.unshift({ value: kept, label: monthLabel(kept) });
  return out;
}

/** How many months a bill may cover: one to twelve. */
export const RENT_MONTH_COUNTS: number[] = Array.from({ length: 12 }, (_, i) => i + 1);

/** What a save or a preview sends about the months. Nothing where the field is not drawn or the person left "the bill's own month" on a bill
 *  that recorded none; the bill's own month and 1 where a bill that recorded months is put back to its own month, since the server reads a
 *  null as "not sent". */
export function rentMonthsPayload(input: {
  drawn: boolean;
  from: string;
  count: number;
  billDate: string;
  hadMonths: boolean;
}): { rent_month_from?: string; rent_month_count?: number } {
  if (!input.drawn) return {};
  if (input.from) return { rent_month_from: monthStart(input.from), rent_month_count: input.count };
  if (input.hadMonths && monthStart(input.billDate)) return { rent_month_from: monthStart(input.billDate), rent_month_count: 1 };
  return {};
}
