/**
 * The rate rows of one document in a GSTR-1 file, as the server wrote them.
 *
 * The file has two shapes and GSTN's own offline tool writes both: an invoice or a note to a customer in India keeps each rate row inside
 * `itm_det`, and an export keeps the row itself in `itms`. A row carries only the tax heads that apply to it, so an inter-State row has no CGST
 * at all. A document taxed at two rates has two rows, and the tables on the GSTR-1 screen used to show the first of them alone.
 *
 * Nothing is worked out here: an absent head reads as nil and every figure is the file's own.
 */
import { formatDate } from "../dates/format.ts";

/** A date as a GST return writes it, DD-MM-YYYY, in the words every other screen uses. Any other shape is read as it always was. */
export function returnDateLabel(value: string | null | undefined): string {
  const m = /^(\d{2})-(\d{2})-(\d{4})$/.exec(value ?? "");
  return formatDate(m ? `${m[3]}-${m[2]}-${m[1]}` : value);
}

export type RateRow = { rt: number; txval: number; iamt: number; camt: number; samt: number; csamt: number };

const figure = (value: unknown): number => (typeof value === "number" && Number.isFinite(value) ? value : 0);

export function rateRows(document: Record<string, unknown> | null | undefined): RateRow[] {
  const items = Array.isArray(document?.itms) ? (document.itms as Record<string, unknown>[]) : [];
  return items.map((item) => {
    const row = (item?.itm_det as Record<string, unknown> | undefined) ?? item ?? {};
    return {
      rt: figure(row.rt), txval: figure(row.txval), iamt: figure(row.iamt), camt: figure(row.camt), samt: figure(row.samt), csamt: figure(row.csamt),
    };
  });
}
