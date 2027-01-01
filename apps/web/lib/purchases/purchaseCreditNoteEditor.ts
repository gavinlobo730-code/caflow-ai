/**
 * Pure Purchase-Credit-Note editor domain primitives — types, GST preview
 * totals, and validation. Structural mirror of lib/purchases/
 * debitNoteEditor.ts (the increase-side, CGST Act §34(3): a vendor
 * undercharged us, we now owe more) — same GST math, no ceiling to preview
 * (unlike a debit note, a credit note has nothing to exceed).
 */
import { rateNotChosen } from "../invoices/rateChosen.ts";
import { parseLineAmounts } from "../money/lineInput.ts";
import { typedNumber } from "../money/rupeeInput.ts";
import { blockedCreditProblem, type NoteLineBlockedCredit } from "./noteBlockedCredit.ts";
import { dnLineGst } from "./debitNoteGst.ts";
import { previewLineCess } from "../invoices/gst.ts";

export interface PurchaseCreditNoteEditorLine extends NoteLineBlockedCredit {
  description: string;
  hsn_sac: string;
  qty: string;
  rate: string; // rupees
  gst_rate: number | null; // percent, e.g. 18; null until somebody chooses
  unit: string;
  service_catalogue_id: string;
  /** The cost centre this line belongs to (POST-A-965). Absent is none. */
  costCentreId?: string;
  /** GST compensation cess, ad valorem limb as a percentage and per-unit limb in rupees, as typed (migration 615: the note carries
   *  the cess of the bill it adjusts). Absent on a line that bears none. */
  cessPercent?: string;
  cessPerUnit?: string;
}

export function isValidPurchaseCreditNoteLine(l: PurchaseCreditNoteEditorLine): boolean {
  // parseLineAmounts REFUSES what parseFloat coerced. The old test was
  // `(parseFloat(l.rate) || 0) > 0`, and parseFloat("1,25,000") is 1 — so a
  // rate typed the way Indian amounts are grouped passed as a valid ONE RUPEE
  // line, previewed at ₹1 and saved at ₹1 with nothing said.
  return parseLineAmounts(l.qty, l.rate) !== null && !!l.service_catalogue_id;
}

export interface PurchaseCreditNotePreviewTotals {
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  gst_paise: number;
  /** Compensation cess: its own levy, never part of gst_paise, and part of the total. */
  cess_paise: number;
  grand_total_paise: number;
}

export function previewPurchaseCreditNoteTotals(lines: PurchaseCreditNoteEditorLine[], isInterstate: boolean): PurchaseCreditNotePreviewTotals {
  let taxable = 0, cgst = 0, sgst = 0, igst = 0, cess = 0;
  for (const l of lines) {
    const parsed = parseLineAmounts(l.qty, l.rate);
    if (!parsed || !l.service_catalogue_id) continue;
    const g = dnLineGst(
      // quantity comes from the strict parse. The RATE stays a string read as a
      // number, deliberately: dnLineGst takes rupees and delegates to
      // gstLine.ratePaiseFromRupees, which shared/gst-parity-vectors.json pins
      // to the Python backend on exactly these strings. Converting to paise and
      // dividing back would put a float round-trip inside the one calculation
      // that is pinned. parseLineAmounts above reads grouping ("1,25,000"), so
      // the rate goes through typedNumber, the same grouping reader, and never
      // a bare parseFloat, which would answer 1 (POST-A-567).
      { quantity: parsed.quantity, rate: typedNumber(l.rate), gst_rate_bps: Math.round((l.gst_rate ?? 0) * 100) },
      isInterstate,
    );
    taxable += g.taxable_paise; cgst += g.cgst_paise; sgst += g.sgst_paise; igst += g.igst_paise;
    cess += previewLineCess(l, g.taxable_paise);
  }
  const gst_paise = cgst + sgst + igst;
  return { taxable_paise: taxable, cgst_paise: cgst, sgst_paise: sgst, igst_paise: igst, gst_paise, cess_paise: cess, grand_total_paise: taxable + gst_paise + cess };
}

export interface PurchaseCreditNoteEditorValidationInput {
  vendorId: string;
  creditNoteDate: string;
  lines: PurchaseCreditNoteEditorLine[];
}

export interface PurchaseCreditNoteEditorValidation {
  errors: {
    vendor?: string;
    creditNoteDate?: string;
    lines?: string;
  };
  ok: boolean;
}

export function validatePurchaseCreditNoteEditor(input: PurchaseCreditNoteEditorValidationInput): PurchaseCreditNoteEditorValidation {
  const errors: PurchaseCreditNoteEditorValidation["errors"] = {};
  if (!input.vendorId) errors.vendor = "Select a vendor.";
  if (!input.creditNoteDate) errors.creditNoteDate = "Credit note date is required.";
  if (input.lines.filter(isValidPurchaseCreditNoteLine).length === 0) {
    errors.lines = "Add at least one line with a Product/Service, quantity and rate.";
  }
  const noRate = rateNotChosen(input.lines, isValidPurchaseCreditNoteLine);
  if (!errors.lines && noRate) errors.lines = noRate;
  // CGST Act s.17(5) (POST-A-459): a line marked blocked names its clause, as on the bill. The server refuses it too.
  const blocked = blockedCreditProblem(input.lines);
  if (!errors.lines && blocked) errors.lines = blocked;
  return { errors, ok: Object.keys(errors).length === 0 };
}
