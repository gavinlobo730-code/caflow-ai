/** What the server answers about a supplier's bill before it is saved: what was read off its image, whether that adds up, whose GSTIN it is, and which
 *  bills it may be a second copy of. The shapes only: every verdict is the server's. */
import type { ExtractedLine } from "./extractedLine.ts";

export interface ExtractedInvoice {
  vendor_name?: string;
  vendor_gstin?: string;
  invoice_no?: string;
  invoice_date?: string;
  /** Every figure here may be null — null is "the document did not say" and 0
   *  is an answer (AI-01). See ./extractedLine.ts. */
  line_items?: ExtractedLine[];
  taxable_amount_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  igst_paise?: number;
  total_paise?: number;
}

/** `totals_check` from POST /api/document-intelligence-v1/extract-invoice.
 *  The arithmetic is the server's (domain/extraction_totals.py) — the
 *  tolerance is a rule about CGST s.170's round-off, not a display choice, and
 *  the bill editor renders the verdict rather than reaching one. */
export interface ExtractionTotalsCheck {
  /** False when the document's own total could not be read — an unread figure
   *  is not a disagreement. */
  checked: boolean;
  sum_of_parts_paise: number;
  total_paise: number;
  difference_paise: number;
  agrees: boolean;
  tolerance_paise: number;
  note: string | null;
  /** Each failing check's own sentence, with its own amounts (header sum, lines
   *  against the taxable value, tax at the lines' rates). Absent from a backend one
   *  deploy behind, which is why the screen falls back to `note`. */
  failures?: string[];
}

/** `supplier_check` from the same response (domain/extraction_checks.py): the
 *  supplier GSTIN against its own check digit, and IGST against CGST+SGST for the
 *  States involved. Reports; the screen never decides either. */
export interface ExtractionSupplierCheck {
  /** `valid` is null where there was no GSTIN to test, and false only where the
   *  check digit (or the shape) failed. */
  gstin?: { checked: boolean; present: boolean; valid: boolean | null; problem: string | null };
  failures?: { check: string; reason: string }[];
}

/** One bill the server believes this one may be a second copy of.
 *  Shape of domain/purchases/near_duplicate.NearDuplicate. */
export type NearDuplicate = {
  bill_id: string;
  bill_no: string;
  bill_date: string | null;
  total_paise: number;
  reason: "same_number_different_spelling" | "same_amount_near_date";
  detail: string;
};
