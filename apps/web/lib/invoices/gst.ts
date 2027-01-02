/**
 * Pure Sales-Invoice domain primitives — types, the GST preview math, the Indian
 * state master, and status/delivery label maps. NO framework or browser imports, so
 * this module is unit-testable under `node --test` and safe to import anywhere.
 *
 * computeGst() delegates every per-line amount to lib/money/gstLine.ts, which
 * mirrors the backend's arithmetic exactly (integer paise, floor-then-split,
 * exact-decimal taxable). The preview therefore shows the same figures the
 * server will store — it is not an approximation. The backend remains the
 * authority; this just stops the two from ever disagreeing.
 */

import { rateNotChosen } from "./rateChosen.ts";
import { bpsFromPercentInput, paiseFromRupeeInput, typedNumber } from "../money/rupeeInput.ts";
import { lineCess } from "../money/cessLine.ts";
import { applyDiscountsToLines, computeLineGst, taxablePaise,
         quantityFromInput, ratePaiseFromRupees, splitLineGst,
         gstRateBpsFromPercent } from "../money/gstLine.ts";

/**
 * GST rate slabs (%) offered in the line editors.
 *
 * READ 05-12-2026 (POST-A-631): Notification 9/2025-Central Tax (Rate), in force
 * from 22-09-2025, sets the central tax on goods in seven schedules, 2.5%, 9%,
 * 20%, 1.5%, 0.125%, 0.75% and 14%, so with the State's half the goods slabs are
 * 5, 18, 40, 3, 0.25, 1.5 and 28 (28 survives in Schedule VII). IGST Act §5(1)
 * caps the integrated rate at 40% (CGST §9(1) each half at 20%), so the screen
 * must be able to express it. 12 stays because a document raised before that
 * date carries its own rate and must still open with it; 0.1, 1, 6 and 7.5 are
 * kept for services and earlier documents (the services rate notification has
 * not been read). The server accepts 0 to 100 (domain/gst/rate_bounds), so this
 * list offers rates and never refuses one.
 */
export const GST_RATES = [0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40];

/**
 * A stored gst_rate_bps as the percentage a rate select shows — NEVER rounded.
 * The editors used `Math.round(bps / 100)`, so a 150 bps line reopened as 2%,
 * 750 as 8% and 10 or 25 as 0%, and because saving deletes and re-inserts every
 * line the wrong rate was written back: tax silently changed on GSTR-1 and
 * GSTR-3B (CGST §9 charges the rate notified for the supply). PostgREST returns
 * a bigint as a string, hence Number().
 */
export function gstRateToPercent(bps: number | string | null | undefined): number {
  if (bps == null) return 0;
  const n = Number(bps);
  return Number.isFinite(n) ? n / 100 : 0;
}

/**
 * The slabs to render for a line: GST_RATES, plus the line's own rate when it is
 * not one of them, so a stored rate can never open as a select with no matching
 * option (which shows the first option and saves it on the next edit).
 */
export function gstRateOptions(current: number | null | undefined): number[] {
  if (current == null || !Number.isFinite(current) || GST_RATES.includes(current)) return GST_RATES;
  return [...GST_RATES, current].sort((a, b) => a - b);
}

// ── Types ────────────────────────────────────────────────────────────────────
export type InvoiceStatus = "draft" | "issued" | "partially_paid" | "paid" | "cancelled";

export interface Customer {
  id: string;
  name: string;
  gstin: string | null;
  state_code: string | null;
  pan: string | null;
  // IT Act §203A — set only when this customer DEDUCTS TDS on what it pays the
  // client. Form 26AS names a deductor by TAN alone, so it is what lets the
  // 26AS reconciliation match on identity rather than on the company name.
  tan: string | null;
  email: string | null;
  phone: string | null;
  city: string | null;
  state: string | null;
  opening_balance_paise: number;
  /** The day the opening balance is as at. Blank where the client's other opening balances give it. */
  opening_balance_date?: string | null;
  credit_days: number;
  /** SALES-25 (b), migration 414. The most this customer may owe at once.
   *  `null` means nobody recorded one and nothing is assessed; ZERO is a real
   *  limit and means cash only, which is why this is nullable rather than
   *  defaulted. A COMMERCIAL term — no Act sets it and it changes no figure on
   *  any invoice. Optional here, not required, because the column is new: a
   *  browser deployed ahead of its backend must read the absence as "not
   *  recorded" rather than crash. */
  credit_limit_paise?: number | null;
  is_active: boolean;
}

export interface SalesInvoice {
  id: string;
  invoice_no: string;
  invoice_date: string;
  due_date: string | null;
  customer_id: string;
  customer_name?: string;
  taxable_paise: number;
  gst_paise: number;
  total_paise: number;
  paid_paise?: number;
  /**
   * What is still recoverable: total + debit notes − paid − credited.
   *
   * A GENERATED column (migration 278), so it cannot drift from its parts, and
   * the only figure any screen should treat as "outstanding". `total_paise −
   * paid_paise` looks like the same thing and is not: it ignores §34 credit
   * notes entirely, so a ₹10,00,000 invoice with ₹8,00,000 collected and
   * ₹50,000 credited reads as ₹2,00,000 owing instead of ₹1,50,000 (SALES-05).
   *
   * Optional because older callers select it and some do not; `outstandingOf`
   * below is the one place that decides what to do when it is absent.
   */
  outstanding_paise?: number;
  status: InvoiceStatus;
  supply_state_code: string | null;
  is_interstate: boolean;
  // Collections metadata (server-maintained by the overdue sweep / reminders).
  is_overdue?: boolean;
  days_overdue?: number;
  reminder_count?: number;
  last_reminded_at?: string | null;
  // Multi-Currency (Phase 3 backend) — undefined/"INR" for a domestic invoice.
  /** CGST Rule 138(1) with Explanation 2, decided server-side and served with
   *  the invoice. See ComplianceInvoice.eway_assessment in lib/invoices/
   *  compliance.ts — the browser has a mirror, but only as a fallback. */
  eway_assessment?: import("@/lib/invoices/compliance").ServedEwayAssessment | null;
  /** The supply's treatment, DERIVED server-side from supply_type +
   *  invoice_type + the IGST charged (apps/api/domain/gst/treatment.py), in the
   *  vocabulary the compliance screens use. One answer, from the fields GSTR-1
   *  is built from — see SALES-19. */
  gst_treatment?: import("@/lib/invoices/compliance").GstTreatment | null;
  txn_currency?: string | null;
  exchange_rate?: number | null;
  txn_total?: number | null;
  paid_txn?: number | null;
  /** What is still owed in the invoice's own currency: the database's sum, its notes and receipts included. */
  txn_outstanding?: number | null;
}

/**
 * What an invoice still has owing, from the server's own generated column.
 *
 * ONE PLACE, because the fallback is the interesting part. When
 * `outstanding_paise` was not selected we fall back to `total − paid`, which is
 * the OLD, wrong arithmetic — so the fallback is a bug waiting to be reached,
 * and having it in one named function means a screen that hits it can be found
 * by looking here rather than by re-reading five subtractions. Every caller in
 * the sales screen selects the column.
 */
export function outstandingOf(inv: { total_paise: number; paid_paise?: number | null; outstanding_paise?: number | null }): number {
  if (typeof inv.outstanding_paise === "number") return inv.outstanding_paise;
  return inv.total_paise - (inv.paid_paise ?? 0);
}

export interface InvoiceLine {
  description: string;
  hsn_sac: string;
  qty: string;
  rate: string; // in rupees
  /** The percentage chosen, or null until somebody chooses: a new line starts on none (POST-A-998), since 18% was what nobody had said. */
  gst_rate: number | null;
  /** Unit of measure (UQC), e.g. "NOS", "KGS", "HRS". Blank = server default "NOS". */
  unit: string;
  /** service_catalogue pick for this line — mandatory on every line (migration 206). */
  serviceCatalogueId?: string | null;
  /** The sales-order line this line bills (POST-A-104). Carried, never shown as a box: set when the invoice was raised from an
   *  order, and sent back on every save so a draft edit does not silently stop billing it. */
  salesOrderLineId?: string | null;
  /** The sales ledger this line posts to (POST-B-177). Empty is its item's own ledger, else Sales: the server settles it at save. Set by the
   *  sales invoice editor alone; a note's line follows the invoice it corrects. */
  incomeAccountId?: string | null;
  /** The cost centre this line belongs to (POST-A-965). Empty is none. */
  costCentreId?: string | null;
  /** Freight, packing, insurance or another charge (POST-B-199): an amount and no product. `goesWith` is the row it is taxed as, on the invoice
   *  editor alone, and is never sent. */
  chargeKind?: ChargeKind | null;
  goesWith?: number | null;
  /**
   * A discount recorded in the invoice — CGST §15(3)(a) — as a PERCENTAGE, as
   * typed. Excluded from the value of supply, so the GST is charged on the net.
   *
   * The editor offers a percentage per line because a trade discount comes off
   * a price list; the API also accepts a flat `discount_paise` for an importer
   * or an integration, which is why the payload carries both shapes.
   *
   * Absent on a credit or debit note, which use this same type: §15(3)(b) — a
   * discount AFTER the supply — needs a pre-supply agreement and the
   * recipient's ITC reversal, and is the §34 note itself, not a field on it.
   */
  discountPercent?: string;
  /**
   * GST compensation cess — GST (Compensation to States) Act 2017 s.8(2),
   * which levies "on the basis of VALUE, QUANTITY or on such basis". Two
   * fields because real Schedule entries use each and cigarettes use both:
   * `cessPercent` is the ad valorem limb as typed, `cessPerUnit` the specific
   * limb in RUPEES PER UNIT of this line's own UQC.
   *
   * Carried by a credit or debit note too, which share this type, since
   * migration 615 gave the four s.34 note tables the same columns (POST-A-058).
   */
  cessPercent?: string;
  cessPerUnit?: string;
}

/** The two cess limbs a STORED line carries, as the editor's two boxes show them: the ad valorem limb in basis points as a
 *  percentage, the per-unit limb in paise as rupees. Absent (undefined) where the limb is nil, which is every line that bears no cess.
 *
 *  An editor that opens a stored line MUST carry these: a draft's save re-sends every line and the server derives the cess from what is
 *  sent, so a limb the editor did not rehydrate is a cess silently taken off a document nobody meant to change. PostgREST returns a
 *  bigint as a string, hence Number(). */
export function cessInputsFromStored(line: {
  cess_rate_bps?: number | string | null;
  cess_specific_paise_per_unit?: number | string | null;
}): Pick<InvoiceLine, "cessPercent" | "cessPerUnit"> {
  const bps = Number(line.cess_rate_bps ?? 0);
  const perUnit = Number(line.cess_specific_paise_per_unit ?? 0);
  return {
    cessPercent: Number.isFinite(bps) && bps > 0 ? String(bps / 100) : undefined,
    cessPerUnit: Number.isFinite(perUnit) && perUnit > 0 ? String(perUnit / 100) : undefined,
  };
}

/** Whether any line of a document carries a cess limb — the editors open their two cess columns for it, so the fields can never be
 *  hidden from a document that has them. */
export function linesCarryCess(lines: Pick<InvoiceLine, "cessPercent" | "cessPerUnit">[]): boolean {
  return lines.some((l) => Boolean(l.cessPercent?.trim() || l.cessPerUnit?.trim()));
}

/** A document-level discount, already resolved to the units the server takes. */
export interface DocumentDiscount {
  percentBps?: number | null;
  amountPaise?: number | null;
}

/** Server line shape (from GET /api/sales-invoices/{id}). */
export interface ServerInvoiceLine {
  id?: string;
  description: string;
  hsn_sac: string | null;
  quantity: number;
  unit?: string | null;
  rate_paise: number;
  gst_rate_bps: number;
  taxable_amount_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  line_total_paise: number;
  /** Which service_catalogue preset (if any) this line was picked from — see
   * lib/invoices/lineItemPayload.ts's InvoiceLineInput.serviceCatalogueId. */
  service_catalogue_id?: string | null;
  /** §15(3)(a), migration 364. `discount_paise` includes this line's pro-rata
   *  share of any document-level discount; the percentage is only what was
   *  typed on the line itself, which is why an edit rehydrates that one. */
  discount_paise?: number | null;
  discount_percent_bps?: number | null;
  /** GST compensation cess, migration 374. Both limbs plus the derived
   *  amount: the ad valorem rate in bps, the specific rate in paise per unit
   *  of this line's UQC, and the paise they produce together. */
  cess_rate_bps?: number | null;
  cess_specific_paise_per_unit?: number | null;
  cess_paise?: number | null;
  /** The sales-order line this line bills, where the invoice was raised from an order (POST-A-104, migration 589). */
  sales_order_line_id?: string | null;
  /** The sales ledger this line posts to, or null for the client's Sales ledger (POST-B-177, migration 864). */
  income_account_id?: string | null;
  /** The cost centre this line belongs to (POST-A-965, migration 1005). */
  cost_centre_id?: string | null;
  /** What this line charges with the supply (POST-B-199, migration 876), or null on an ordinary line. */
  charge_kind?: ChargeKind | null;
}

/** Full invoice detail (header + lines + accounting + customer embed). */
export interface InvoiceDetail {
  id: string;
  invoice_no: string;
  invoice_date: string;
  due_date: string | null;
  credit_days?: number | null;
  customer_id: string;
  reference_no?: string | null;
  supply_state_code: string | null;
  is_interstate: boolean;
  // GSTR-1 classification (migration 268) — what the return is built from.
  // domain/gst/classifier.py branches on these to pick the table; see
  // lib/invoices/classification.ts for the vocabulary and its defaults.
  // Optional here because a duplicate seed may be older JSON, not because the
  // column is nullable — it is NOT NULL with a default.
  supply_type?: string | null;
  invoice_type?: string | null;
  is_reverse_charge?: boolean | null;
  /** Whose tax it is when sold through an e-commerce operator (migration 920; POST-B-094), and the other side's GSTIN. Null: sold directly. */
  ecommerce_supply?: string | null;
  ecommerce_gstin?: string | null;
  /** The income tax collected from the buyer (TCS; migration 1018; POST-A-590). A null kind: none is. `tcs_paise` is in `total_paise` and in no GST figure. */
  tcs_kind?: string | null;
  tcs_part_paise?: number | null;
  tcs_base_paise?: number;
  tcs_rate_bps?: number;
  tcs_paise?: number;
  tcs_reason?: string | null;
  tcs_certificate_no?: string | null;
  /** Where the goods go, and the country of an export (migration 930; POST-A-920). Null: not recorded. */
  delivery_address?: string | null;
  destination_country?: string | null;
  // The shipping bill an export is refunded against (migration 349) — GSTR-1
  // Table 6A's sbnum / sbdt / sbpcode. Null on everything that is not an
  // export, which is most invoices, and null on an export whose shipping bill
  // customs has not issued yet.
  shipping_bill_no?: string | null;
  shipping_bill_date?: string | null;
  port_code?: string | null;
  /** The client's GST registration it is issued under (POST-B-091); null is the main registration. */
  registration_gstin?: string | null;
  notes: string | null;
  /** The documents kept with the invoice (POST-B-202, migration 876). */
  attachments?: KeptDocument[] | null;
  // Invoice-level round-off to the nearest ₹1 is opt-in (migration 247);
  // absent/false means the invoice carries its exact calculated amount.
  round_off_enabled?: boolean | null;
  round_off_paise?: number | null;
  taxable_amount_paise: number;
  /** §15(3)(a) totals for the whole invoice, migration 364. */
  discount_paise?: number | null;
  discount_percent_bps?: number | null;
  total_gst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  total_paise: number;
  paid_paise: number;
  // Sub-ledger corrections applied against this invoice (CGST Act §34) — a
  // credit note REDUCES the receivable, a (sales) debit note INCREASES it:
  //   net outstanding = (total_paise + debit_note_paise) - paid_paise - credited_paise
  credited_paise?: number;
  debit_note_paise?: number;
  status: InvoiceStatus;
  journal_entry_id: string | null;
  issued_at: string | null;
  created_by_name: string | null;
  customers?: { id: string; name: string; email: string | null; gstin: string | null; phone: string | null } | null;
  lines: ServerInvoiceLine[];
  // Multi-Currency (Phase 3 backend) — optional; absent/undefined or "INR" means
  // an ordinary INR invoice. Set once at creation, never editable afterward.
  /** CGST Rule 138(1) with Explanation 2, decided server-side and served with
   *  the invoice. See ComplianceInvoice.eway_assessment in lib/invoices/
   *  compliance.ts — the browser has a mirror, but only as a fallback. */
  eway_assessment?: import("@/lib/invoices/compliance").ServedEwayAssessment | null;
  /** CGST Rule 48(4) — must this supply carry an IRN? Decided server-side by
   *  apps/api/domain/gst/irn_scope.py and served with the invoice; the browser
   *  has no copy of the rule (POST-A-998). */
  irn_assessment?: import("@/lib/invoices/compliance").ServedIrnScope | null;
  /** The server's sentence when the invoice charges a compensation cess after the rate went Nil (POST-A-764). */
  cess_notice?: string | null;
  /** Set where the supply type, invoice type and place of supply disagree. */
  classification_notice?: string | null;
  /** What to look at before the document is sent: a tax invoice where the law wants a bill of supply, or the other way round (POST-A-919). */
  document_notice?: string | null;
  /** What to know of an invoice through an e-commerce operator who pays its tax (POST-B-094): where it is declared, and the services covered. */
  operator_notice?: string | null;
  /** The supply's treatment, DERIVED server-side from supply_type +
   *  invoice_type + the IGST charged (apps/api/domain/gst/treatment.py), in the
   *  vocabulary the compliance screens use. One answer, from the fields GSTR-1
   *  is built from — see SALES-19. */
  gst_treatment?: import("@/lib/invoices/compliance").GstTreatment | null;
  txn_currency?: string | null;
  exchange_rate?: number | null;
  txn_total?: number | null;
  txn_taxable?: number | null;
  txn_total_gst?: number | null;
  /** What is still owed in the invoice's own currency. */
  txn_outstanding?: number | null;
  /** How many decimals that currency has; null where the currency list does not hold it. */
  minor_unit?: number | null;
  rate_overridden?: boolean | null;
}

/** ISO 4217 currency master row (Multi-Currency Phase 1 — GET /api/currencies). */
export interface CurrencyOption {
  code: string;
  symbol: string | null;
  display_name: string | null;
  minor_unit: number;
}

export const STATUS_BADGE: Record<string, string> = {
  draft: "bg-ps-muted text-ps-label",
  issued: "bg-state-working-surface text-state-working",
  partially_paid: "bg-state-attention-surface text-state-attention",
  paid: "bg-state-ready-surface text-state-ready",
  // A cancelled invoice is a closed fact, as a cancelled bill is on its drawer (PB_STATUS_BADGE): `done`, not `problem`.
  cancelled: "bg-state-done-surface text-state-done",
};

export interface InvoiceDelivery {
  id: string;
  invoice_id: string;
  sent_to: string;
  sent_by_email: string | null;
  status: "queued" | "sending" | "sent" | "failed" | "bounced";
  provider_message_id: string | null;
  error_message: string | null;
  sent_at: string | null;
  created_at: string;
  kind?: "invoice" | "reminder";
}

/** Human labels for invoice_deliveries.status. */
export const DELIVERY_STATUS_LABEL: Record<string, string> = {
  queued: "Queued", sending: "Sending", sent: "Sent", failed: "Failed", bounced: "Bounced",
};

/**
 * Sum a document's lines into stored-shape paise.
 *
 * The per-line arithmetic lives in lib/money/gstLine.ts, which mirrors the
 * backend operation for operation — so this is an exact projection of what the
 * server will persist, not an approximation of it. Do not inline GST math here.
 */
export function computeGst(
  lines: InvoiceLine[],
  isInterstate: boolean,
  discount?: DocumentDiscount,
): {
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  total_paise: number;
  /** Gross before any §15(3)(a) discount — taxable + discount, by construction. */
  gross_paise: number;
  discount_paise: number;
  /** GST compensation cess. Its own figure and NOT part of gst_paise, because
   *  it is its own levy (Compensation Act s.8, not CGST s.9) and s.11(2)'s
   *  proviso ring-fences its credit out of the Table 6 set-off. It IS part of
   *  total_paise, because the customer pays it. */
  cess_paise: number;
} {
  let taxable_paise = 0;
  let cgst_paise = 0;
  let sgst_paise = 0;
  let igst_paise = 0;
  let gross_paise = 0;
  let discount_paise = 0;
  let cess_paise = 0;

  // §15(3)(a): the discount is excluded from the VALUE of supply, so it comes
  // off before the tax. Resolved for the whole document at once because a
  // document-level discount is allocated pro-rata and a line cannot know its
  // own share until every line's own discount is settled — the same reason,
  // and the same module, as apps/api/services/sales_invoices/invoice_pricing.py.
  const gross = lines.map((l) =>
    taxablePaise(quantityFromInput(l.qty), ratePaiseFromRupees(l.rate)));
  const resolved = applyDiscountsToLines(
    lines.map((l, i) => ({
      gross_paise: gross[i],
      discount_percent_bps: percentBpsOf(l.discountPercent),
    })),
    discount?.percentBps,
    discount?.amountPaise,
  );

  lines.forEach((line, i) => {
    gross_paise += gross[i];
    if (resolved) {
      // The discounted path. splitLineGst rather than computeLineGst, because
      // the taxable value has already been settled above.
      const r = resolved[i];
      const h = splitLineGst(r.taxable_paise, gstRateBpsFromPercent(line.gst_rate ?? 0), isInterstate);
      discount_paise += r.discount_paise;
      taxable_paise += r.taxable_paise;
      cgst_paise += h.cgst_paise;
      sgst_paise += h.sgst_paise;
      igst_paise += h.igst_paise;
      cess_paise += cessOf(line, r.taxable_paise);
      return;
    }
    // The server would refuse this discount (larger than the line, or than the
    // bill). Preview the UNDISCOUNTED figures rather than an invented capped
    // one: the editor's validation is what tells the CA, and a preview that
    // quietly applied a different discount would be the drift this whole
    // module exists to prevent.
    const g = computeLineGst({ ...line, gst_rate: line.gst_rate ?? 0 }, isInterstate);
    taxable_paise += g.taxable_paise;
    cgst_paise    += g.cgst_paise;
    sgst_paise    += g.sgst_paise;
    igst_paise    += g.igst_paise;
    cess_paise    += cessOf(line, g.taxable_paise);
  });

  const gst_paise = igst_paise + cgst_paise + sgst_paise;
  // Cess is in the total (the customer owes it) and out of gst_paise (Table 6
  // never sets it off). Adding it here rather than at the caller is what keeps
  // the round-off previewing on the same base the server rounds.
  const total_paise = taxable_paise + gst_paise + cess_paise;
  return { taxable_paise, cgst_paise, sgst_paise, igst_paise, total_paise,
           gross_paise, discount_paise, cess_paise };
}

/** One line's compensation cess, on the taxable value already settled by
 *  §15(3)(a). Delegates to lib/money/cessLine.ts, which is the mirror of
 *  apps/api/domain/gst/compensation_cess.py and is pinned to it by
 *  shared/gst-parity-vectors.json. */
/** One line's compensation cess for a preview: the two limbs as typed, through the one parser each, on the taxable value the GST heads
 *  are charged on. 0 when neither limb is typed. Exported for the editors whose own preview does not go through `computeGst` (the two
 *  purchase-side notes), so every screen previews a line's cess the same way. */
export function previewLineCess(line: Pick<InvoiceLine, "qty" | "cessPercent" | "cessPerUnit">, taxablePaiseValue: number): number {
  return cessOf(line, taxablePaiseValue);
}

function cessOf(line: Pick<InvoiceLine, "qty" | "cessPercent" | "cessPerUnit">, taxablePaiseValue: number): number {
  const bps = percentBpsOf(line.cessPercent);
  const perUnitRupees = line.cessPerUnit?.trim();
  const perUnit = perUnitRupees ? paiseFromRupeeInput(perUnitRupees) : null;
  if (bps === null && perUnit === null) return 0;
  return lineCess(
    taxablePaiseValue,
    quantityFromInput(line.qty),
    bps ?? 0,
    perUnit ?? 0,
  ).cess_paise;
}

/**
 * A typed discount percentage → basis points, or null for "no discount".
 *
 * Delegates to lib/money/rupeeInput.bpsFromPercentInput, which is the one
 * parser: "5" is 500 bps, "2.5" is 250, and anything that is not a number at
 * all is refused rather than silently becoming 0. A blank cell means no
 * discount, which is not the same as a 0% one — but both compute to nothing,
 * so they are one value here.
 */
export function percentBpsOf(typed?: string | null): number | null {
  if (typed === undefined || typed === null || typed.trim() === "") return null;
  const bps = bpsFromPercentInput(typed.trim());
  return bps === null ? null : bps;
}

// ── Indian state master (GST state codes) ────────────────────────────────────
// RE-EXPORTED, not redefined. This file used to hold its own thirty-entry copy
// — missing Goa, Puducherry, Ladakh, DNH&DD, Lakshadweep and Andaman &
// Nicobar — and InvoiceEditor and CustomerFormModal passed it to StateLookup
// explicitly, so it OVERRODE the complete list StateLookup defaults to. Two
// lists in one tree is how a picker silently loses six states and UTs.
//
// Relative path on purpose: this module is the pure layer (see ./shared's
// header) and must stay importable under node with no "@/" alias.
export { INDIAN_STATES, type IndianState } from "../constants/indianStates.ts";


// ── Totals preview (Batch 3) ─────────────────────────────────────────────────
// Live totals for the editor summary. Preview only — the backend is authoritative.
// The round-off mirror matches the Batch 1 rule (nearest ₹1, half-up) so the grand
// total previews on a whole rupee, exactly as the posted invoice will.
export function previewRoundOffPaise(amountPaise: number): number {
  const remainder = ((amountPaise % 100) + 100) % 100; // safe for negatives
  if (remainder === 0) return 0;
  return remainder < 50 ? -remainder : 100 - remainder;
}

export interface PreviewTotals {
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  gst_paise: number;
  /** GST compensation cess (Compensation Act s.8). Separate from gst_paise
   *  and included in grand_total_paise — see computeGst. */
  cess_paise: number;
  round_off_paise: number;
  grand_total_paise: number;
  /** Gross before any §15(3)(a) discount. Absent on callers that predate it. */
  gross_paise?: number;
  discount_paise?: number;
}

/**
 * Compute previewed totals for the summary panel. `applyRoundOff` mirrors what
 * the backend will actually do, so the preview never disagrees with the saved
 * invoice. It is true ONLY for an INR invoice whose round_off_enabled flag is
 * on — round-off became opt-in per invoice in migration 247. Foreign-currency
 * documents, and sales credit/debit notes, are never rupee-rounded.
 *
 * Defaults to FALSE (exact amount) so a caller that omits it gets the safe,
 * un-rounded total rather than silently re-introducing mandatory rounding.
 */
export function previewTotals(
  lines: InvoiceLine[],
  isInterstate: boolean,
  applyRoundOff: boolean = false,
  discount?: DocumentDiscount,
): PreviewTotals {
  const g = computeGst(lines, isInterstate, discount);
  const gst = g.cgst_paise + g.sgst_paise + g.igst_paise;
  const round_off = applyRoundOff ? previewRoundOffPaise(g.total_paise) : 0;
  return {
    taxable_paise: g.taxable_paise,
    cgst_paise: g.cgst_paise,
    sgst_paise: g.sgst_paise,
    igst_paise: g.igst_paise,
    gst_paise: gst,
    cess_paise: g.cess_paise,
    round_off_paise: round_off,
    grand_total_paise: g.total_paise + round_off,
    gross_paise: g.gross_paise,
    discount_paise: g.discount_paise,
  };
}


// ── Editor validation (Batch 3) ──────────────────────────────────────────────
// Mirrors the minimums the backend enforces so the UI can block + explain BEFORE
// calling the API. The server remains authoritative.
// The place-of-supply code set, from the module that already owns it. See the
// note on isValidStateCode for why this is NOT lib/gst/gstin.ts's list.
import { isValidStateCode } from "./compliance.ts";
import { chargesProblem, type ChargeKind } from "./charges.ts";
import type { KeptDocument } from "../documents/keptDocuments.ts";

export interface EditorValidationInput {
  customerId: string;
  invoiceNo: string;
  invoiceDate: string;
  lines: InvoiceLine[];
  isForeign: boolean;
  exchangeRate: string;
  /** The 2-digit place of supply as the editor has it, blank if unset. CGST
   *  Rule 46(n) requires it on a tax invoice and GSTR-1 is rejected without a
   *  valid state code, so it is checked HERE — the CA is at the keyboard now,
   *  and the alternative is meeting the error at the return build weeks later
   *  on an invoice already issued, posted and sent (SALES-29). */
  supplyStateCode?: string | null;
  /** What the invoice declares about the supply (migration 268). */
  supplyType?: string | null;
  isReverseCharge?: boolean | null;
}

export interface EditorValidation {
  errors: {
    customer?: string;
    invoiceNo?: string;
    invoiceDate?: string;
    lines?: string;
    exchangeRate?: string;
    supplyState?: string;
    supplyType?: string;
  };
  /** Number of lines that carry a description + positive qty + positive rate. */
  validLineCount: number;
  ok: boolean;
}

/** CGST Rule 46(b): a tax invoice's serial number must be a consecutive serial
 * number not exceeding sixteen characters, using only alphabets, numerals,
 * and the special characters '-' and '/'.
 *
 * A MIRROR FOR KEYSTROKE FEEDBACK, NOT THE AUTHORITY. The authority is
 * apps/api/domain/gst/invoice_series.py, which the server calls at create, at
 * edit and at issue, and which the Pydantic field validator delegates to — so
 * this file deciding wrongly cannot let a bad number through, only annoy a CA.
 * The two are held together by apps/api/tests/fixtures/invoice_number.json,
 * read by both suites: the same arrangement lib/gst/gstin.ts has, and for the
 * same reason.
 *
 * NUMBERING IS NO LONGER "fully manual" as this comment used to say. Since
 * 2026-09-12 the firm's own Invoice Settings suggest the next number in the
 * series (GET /api/sales-invoices/next-number), the box stays editable, and a
 * break in the sequence WARNS. The suggestion, the warning and the refusal are
 * all computed server-side; nothing about the series is decided here.
 *
 * This still only enforces the structural shape; per-client uniqueness and the
 * consecutive limb are both checked server-side (the browser cannot see every
 * other draft/issued number). */
const INVOICE_NO_RE = /^[A-Za-z0-9\-/]{1,16}$/;

export function validateInvoiceNo(invoiceNo: string): string | undefined {
  const v = invoiceNo.trim();
  if (!v) return "Invoice number is required.";
  if (!INVOICE_NO_RE.test(v)) {
    return "Only letters, digits, '-' and '/' are allowed, up to 16 characters (CGST Rule 46(b)).";
  }
  return undefined;
}

/** A line is "valid" (postable) when it has positive qty & rate and a linked
 * Product/Service (mandatory on every line — migration 206). Description is
 * deliberately NOT required here — it's an optional field on the line. */
export function isValidLine(l: InvoiceLine): boolean {
  return (
    (typedNumber(l.qty) || 0) > 0 &&
    (typedNumber(l.rate) || 0) > 0 &&
    // A charge for freight, packing or insurance is an amount and names no product (POST-B-199).
    (!!l.serviceCatalogueId || !!l.chargeKind)
  );
}

/** Nil-rated, exempt and non-GST all assert that no tax is chargeable.
 *  ZERO-RATED IS DELIBERATELY ABSENT: §16(4) lets an exporter or SEZ
 *  supplier supply ON PAYMENT of IGST and reclaim it under §54, so a
 *  zero-rated invoice carrying tax is lawful. Mirrors
 *  apps/api/domain/gst/supply_classification.UNTAXED_SUPPLY_TYPES. */
const UNTAXED_SUPPLY_TYPES = new Set(["nil_rated", "exempt", "non_gst"]);

function isUntaxedSupplyType(t: string | null | undefined): boolean {
  return UNTAXED_SUPPLY_TYPES.has((t ?? "taxable").trim().toLowerCase());
}

function hasTaxOnAnUntaxedSupply(input: EditorValidationInput): boolean {
  if (!isUntaxedSupplyType(input.supplyType) && !input.isReverseCharge) return false;
  return input.lines.some((l) => isValidLine(l) && Number(l.gst_rate ?? 0) > 0);
}

export function validateInvoiceEditor(input: EditorValidationInput): EditorValidation {
  const errors: EditorValidation["errors"] = {};
  if (!input.customerId) errors.customer = "Select a customer.";
  errors.invoiceNo = validateInvoiceNo(input.invoiceNo);
  if (!errors.invoiceNo) delete errors.invoiceNo;
  if (!input.invoiceDate) errors.invoiceDate = "Invoice date is required.";

  const validLineCount = input.lines.filter(isValidLine).length;
  if (validLineCount === 0) {
    errors.lines = "Add at least one line with a Product/Service, quantity and rate.";
  }
  const charges = chargesProblem(input.lines.map((l, i) => ({ _k: i, ...l })));
  if (charges) errors.lines = charges;
  const noRate = rateNotChosen(input.lines, (l) => isValidLine(l) && !l.chargeKind);
  if (!errors.lines && noRate) errors.lines = noRate;

  if (input.isForeign && (!input.exchangeRate.trim() || !(parseFloat(input.exchangeRate) > 0))) {
    errors.exchangeRate = "Enter a valid exchange rate.";
  }

  // A place of supply — CGST Rule 46(n). The server requires a valid one at
  // ISSUE; stopping the CA here means they fix it while the invoice is still a
  // draft rather than after it has gone to the customer.
  const pos = (input.supplyStateCode ?? "").trim();
  if (pos && !isValidStateCode(pos)) {
    errors.supplyState = `"${pos}" is not a valid GST state code.`;
  }

  // The classification must not contradict the tax the lines carry (SALES-16).
  // apps/api/domain/gst/supply_classification.py is the authority and refuses
  // the same invoice; this is the same message at the point of entry.
  if (hasTaxOnAnUntaxedSupply(input)) {
    errors.supplyType = input.isReverseCharge && !isUntaxedSupplyType(input.supplyType)
      ? "Reverse charge means the recipient pays the tax (CGST §9(3)/(4), Rule 46(p)) — set the line rates to 0% or untick reverse charge."
      : "A nil-rated, exempt or non-GST supply attracts no tax (CGST §2(47)/§2(78)) — set the line rates to 0% or change the supply type to Taxable.";
  }

  return { errors, validLineCount, ok: Object.keys(errors).length === 0 };
}
