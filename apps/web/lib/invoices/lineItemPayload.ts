/**
 * Shared line-item → API-payload mapping for Sales Invoices and Credit Notes
 * (Beta-readiness Part 4). Both forms build lines from the same percentage-based
 * shape (qty/rate as strings, gst_rate as a plain percentage like 18) and send
 * them to endpoints whose lines are InvoiceLineIn (apps/api/models/invoices.py),
 * which declares gst_rate_percent — NOT gst_rate_bps. A previous gst_rate_bps
 * field on this payload was silently dropped by Pydantic, so every line fell
 * back to the model's 18% default regardless of the rate actually picked in
 * the UI. Centralizing the mapping here means the correct field name only has
 * to be right once.
 */

import { chosenRate } from "./rateChosen.ts";
import { ratePaiseFromRupees } from "../money/gstLine.ts";
import { chargeLabel, type ChargeKind } from "./charges.ts";
import { bpsFromPercentInput, paiseFromRupeeInput, typedNumber } from "../money/rupeeInput.ts";

export interface InvoiceLineInput {
  description: string;
  hsn_sac: string;
  qty: string;
  rate: string; // rupees
  gst_rate: number | null; // percentage, e.g. 18; null until somebody chooses
  unit?: string; // UQC, e.g. "NOS", "KGS"; blank -> server default "NOS"
  /**
   * Which service_catalogue preset this line was picked from — mandatory on
   * every line (migration 206), and also the traceability link for the
   * Products & Services delete-guard (migration 184). Never read by any GST/
   * journal computation.
   */
  serviceCatalogueId?: string | null;
  /** The sales-order line this line bills (POST-A-104, migration 589). Sales invoices only: the server checks it against the
   *  client's orders and what is left unbilled. */
  salesOrderLineId?: string | null;
  /** The sales ledger this line posts to (POST-B-177); empty leaves it to the server: the item's own ledger, else Sales. */
  incomeAccountId?: string | null;
  /** The cost centre this line belongs to (POST-A-965). */
  costCentreId?: string | null;
  /** Freight, packing, insurance or another charge made with the supply (POST-B-199): an amount, with no product of its own. */
  chargeKind?: ChargeKind | null;
  /**
   * A §15(3)(a) discount as a PERCENTAGE, as typed. Sales invoices only —
   * `SalesInvoiceLineIn` is the model that has it, and the credit/debit note
   * models deliberately do not (§15(3)(b) is the note itself, not a field on
   * one). Passing it on a note payload is simply dropped by Pydantic, which is
   * the same silent-drop trap this module's header describes; the note editors
   * never set it.
   */
  discountPercent?: string;
  /**
   * GST compensation cess, ad valorem limb, as a PERCENTAGE as typed.
   * GST (Compensation to States) Act 2017 s.8(2) levies "on the basis of
   * VALUE, quantity or on such basis" — this is the value basis.
   *
   * Sales invoices, purchase bills and, since migration 615 (POST-A-058), the
   * four s.34 notes: the shared `InvoiceLineIn` the notes use carries it, so a
   * note that adjusts a cess-bearing document can adjust its cess too.
   */
  cessPercent?: string;
  /**
   * The quantity limb of the same levy, in RUPEES PER UNIT as typed — per unit
   * of this line's own UQC, because that is the only quantity the line has.
   * Coal at Rs.400 per tonne on a line kept in KGS is 0.40 here.
   */
  cessPerUnit?: string;
}

export interface InvoiceLinePayload {
  description: string;
  hsn_sac: string | undefined;
  quantity: number;
  rate_paise: number;
  gst_rate_percent: number;
  unit: string | undefined;
  service_catalogue_id: string | null | undefined;
  /** Basis points: 500 = 5.00%. Omitted entirely when no discount was typed —
   *  the server then charges on the whole value, which is the truth. */
  discount_percent_bps?: number;
  /** Compensation cess, ad valorem limb, in basis points. Omitted when the CA
   *  typed nothing, which is the truth for every line that bears no cess. */
  cess_rate_bps?: number;
  /** Compensation cess, quantity limb, in paise per unit of this line's UQC. */
  cess_specific_paise_per_unit?: number;
  /** The sales-order line this line bills; omitted on a line that bills none (POST-A-104). */
  sales_order_line_id?: string;
  /** The sales ledger this line posts to; omitted when none was chosen (POST-B-177). */
  income_account_id?: string;
  /** Omitted when the line belongs to none (POST-A-965). */
  cost_centre_id?: string;
  /** Present on a charge alone (POST-B-199). */
  charge_kind?: ChargeKind;
}

export function toInvoiceLinePayload(line: InvoiceLineInput): InvoiceLinePayload {
  return {
    // A charge with nothing typed is printed as what it is (POST-B-199).
    description: line.description.trim() || (line.chargeKind ? chargeLabel(line.chargeKind) : ""),
    hsn_sac: line.hsn_sac.trim() || undefined,
    quantity: typedNumber(line.qty),
    // Shared with the preview math (lib/money/gstLine.ts) so the paise the
    // summary reasons about is byte-identical to the paise actually sent.
    rate_paise: ratePaiseFromRupees(line.rate),
    gst_rate_percent: chosenRate(line),
    unit: line.unit?.trim() || undefined,
    service_catalogue_id: line.serviceCatalogueId ?? undefined,
    ...(line.salesOrderLineId ? { sales_order_line_id: line.salesOrderLineId } : {}),
    ...(line.incomeAccountId ? { income_account_id: line.incomeAccountId } : {}),
    ...(line.costCentreId ? { cost_centre_id: line.costCentreId } : {}),
    ...(line.chargeKind ? { charge_kind: line.chargeKind } : {}),
    // bpsFromPercentInput is the one parser (lib/money/rupeeInput.ts). It
    // REFUSES anything that is not a number rather than coercing it to 0 —
    // a discount silently read as zero is an invoice charging tax the customer
    // was told they would not pay.
    ...(discountBps(line.discountPercent) === null
      ? {}
      : { discount_percent_bps: discountBps(line.discountPercent) as number }),
    // Compensation cess, both limbs, through the same two parsers and for the
    // same reason: `bpsFromPercentInput` and `paiseFromRupeeInput` REFUSE a
    // non-amount rather than coercing it to 0, and a cess silently read as
    // zero is an invoice under-charging a tax the client still owes.
    ...cessPayload(line),
  };
}

/** A sales note's line: an invoice's, without the two things a note's own route has no place for and would ignore, a discount and the order line it bills. */
export function toNoteLinePayload(line: InvoiceLineInput): Omit<InvoiceLinePayload, "discount_percent_bps" | "sales_order_line_id"> {
  return toInvoiceLinePayload({ ...line, discountPercent: undefined, salesOrderLineId: null });
}

/** The two compensation-cess limbs of a line as the API takes them, each omitted when nothing was typed (the truth for a line that
 *  bears no cess). Shared by every editor that sends a line, the two purchase-side notes included, so a limb is parsed one way. */
export function cessPayload(line: Pick<InvoiceLineInput, "cessPercent" | "cessPerUnit">): Pick<InvoiceLinePayload, "cess_rate_bps" | "cess_specific_paise_per_unit"> {
  return {
    ...(discountBps(line.cessPercent) === null
      ? {}
      : { cess_rate_bps: discountBps(line.cessPercent) as number }),
    ...(perUnitPaise(line.cessPerUnit) === null
      ? {}
      : { cess_specific_paise_per_unit: perUnitPaise(line.cessPerUnit) as number }),
  };
}

function perUnitPaise(typed?: string): number | null {
  if (typed === undefined || typed === null || typed.trim() === "") return null;
  return paiseFromRupeeInput(typed.trim());
}

function discountBps(typed?: string): number | null {
  if (typed === undefined || typed === null || typed.trim() === "") return null;
  return bpsFromPercentInput(typed.trim());
}
