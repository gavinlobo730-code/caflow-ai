/**
 * The tax and the total as the supplier's own bill has them (POST-A-948): what the bill editor holds, and what it sends.
 *
 * A supplier works the tax out once on the whole bill and rounds it, and the lines here are worked out one at a time, so the two can be a few paise
 * apart, and GSTR-2B carries the supplier's. The server puts the difference where it belongs and refuses one of a rupee or more
 * (`domain/gst/printed_figures`); nothing is worked out here.
 */
import { paiseFromRupeeInput, rupeeInputFromPaise, type TypedBox } from "../money/rupeeInput.ts";

export interface PrintedFigures {
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
  total: string;
}

export const NOTHING_PRINTED: PrintedFigures = { cgst: "", sgst: "", igst: "", cess: "", total: "" };

/** What the boxes show for a bill on file: its own figures where it was recorded with the supplier's, and nothing where it was not. */
export function printedOnFile(bill?: {
  tax_as_printed?: boolean | null; round_off_paise?: number | null; cgst_paise?: number | null; sgst_paise?: number | null;
  igst_paise?: number | null; cess_paise?: number | null; total_paise?: number | null;
} | null): PrintedFigures {
  if (!bill || (!bill.tax_as_printed && !bill.round_off_paise)) return NOTHING_PRINTED;
  const tax = (paise?: number | null) => (bill.tax_as_printed && paise ? rupeeInputFromPaise(paise) : "");
  return {
    cgst: tax(bill.cgst_paise), sgst: tax(bill.sgst_paise), igst: tax(bill.igst_paise), cess: tax(bill.cess_paise),
    total: bill.total_paise ? rupeeInputFromPaise(bill.total_paise) : "",
  };
}

/** The boxes a person can fill on this bill: the tax the supplier charged, and the total. */
export function printedBoxes(printed: PrintedFigures, of: { isInterstate: boolean; isReverseCharge: boolean; hasCess: boolean }):
  { key: keyof PrintedFigures; label: string; value: string }[] {
  const tax: [keyof PrintedFigures, string][] = of.isReverseCharge ? []
    : [...(of.isInterstate ? [["igst", "IGST"]] : [["cgst", "CGST"], ["sgst", "SGST"]]) as [keyof PrintedFigures, string][],
       ...(of.hasCess ? [["cess", "Compensation cess"]] as [keyof PrintedFigures, string][] : [])];
  return [...tax, ["total", "Total on the bill"] as [keyof PrintedFigures, string]].map(([key, label]) => ({ key, label, value: printed[key] }));
}

/** The boxes as the reader of unread text takes them. */
export function printedTyped(boxes: ReturnType<typeof printedBoxes>): TypedBox[] {
  return boxes.map((b) => [`${b.label} on the supplier's bill`, b.value] as TypedBox);
}

/** What is sent: only the boxes that are drawn and filled, or null for none, which records the bill at our own working. */
export function printedPayload(boxes: ReturnType<typeof printedBoxes>): Record<string, number> | null {
  const sent: Record<string, number> = {};
  for (const b of boxes) {
    const paise = b.value.trim() ? paiseFromRupeeInput(b.value) : null;
    if (paise !== null) sent[`${b.key}_paise`] = paise;
  }
  return Object.keys(sent).length ? sent : null;
}
