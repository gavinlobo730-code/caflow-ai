/**
 * GSTR-1 classification on a sales invoice — the three facts the return is
 * built from, and the vocabulary the form offers for them.
 *
 * WHY THIS MODULE EXISTS
 *     domain/gst/classifier.py routes every outward supply to its GSTR-1 table
 *     by branching on supply_type, invoice_type and is_reverse_charge. Migration
 *     268 gave client_sales_invoices those columns and the API accepts them, but
 *     until now no screen set any of them, so every invoice went out carrying
 *     the defaults: an ordinary domestic taxable sale.
 *
 *     That was correct code with no path to it. The classifier could not be
 *     wrong, because it was never asked.
 *
 * WHAT IS AND ISN'T HERE
 *     Option lists, defaults, and normalisation. No tax logic: which GSTR-1
 *     table a supply lands in is the backend's decision (CLAUDE.md — zero
 *     business logic in the frontend), and nothing here computes or infers it.
 *     This module only makes sure the value a CA picks survives the trip.
 *
 * THE VALUES ARE NOT FREE TEXT
 *     They are CHECK-constrained in migration 268, matching migration 036's
 *     constraints on public.transactions. A value that drifts from that set is
 *     rejected by the database, not by a form validator, so the failure would
 *     reach the CA as an opaque save error. classification.test.ts reads the
 *     migration and asserts these lists are exactly the constrained sets.
 */

/** CGST §23 / GSTR-1 table 8 — how the supply itself is taxed. */
export type SupplyType = "taxable" | "zero_rated" | "nil_rated" | "exempt" | "non_gst";

/** IGST §16(1), (3) and (4) — the zero-rated routes to an SEZ; and CGST §147, a deemed export, which is not zero-rated. */
export type InvoiceType = "Regular" | "SEZ_with_payment" | "SEZ_without_payment" | "Deemed_export";

// The defaults are what every invoice was implicitly treated as before migration
// 268, and what the columns default to. Changing either changes the meaning of
// an invoice saved without touching these controls.
export const DEFAULT_SUPPLY_TYPE: SupplyType = "taxable";
export const DEFAULT_INVOICE_TYPE: InvoiceType = "Regular";

export interface ClassificationOption<T> {
  value: T;
  /** What the CA reads in the dropdown. */
  label: string;
  /** The statutory reason, shown as help text under the control. */
  note: string;
}

export const SUPPLY_TYPES: ReadonlyArray<ClassificationOption<SupplyType>> = [
  { value: "taxable",    label: "Taxable",    note: "An ordinary supply carrying GST." },
  { value: "zero_rated", label: "Zero-rated", note: "Export or SEZ supply — IGST §16(1)." },
  { value: "nil_rated",  label: "Nil-rated",  note: "Taxable at 0%. Declared in GSTR-1 table 8, not as taxable turnover." },
  { value: "exempt",     label: "Exempt",     note: "Exempted under CGST §11. Declared in GSTR-1 table 8." },
  { value: "non_gst",    label: "Non-GST",    note: "Outside GST altogether (e.g. petrol, alcohol). GSTR-1 table 8." },
];

export const INVOICE_TYPES: ReadonlyArray<ClassificationOption<InvoiceType>> = [
  { value: "Regular",             label: "Regular",                 note: "A normal domestic supply." },
  { value: "SEZ_with_payment",    label: "SEZ with payment (IGST)", note: "Supply to an SEZ on payment of IGST — IGST §16(4)." },
  { value: "SEZ_without_payment", label: "SEZ under LUT/Bond",      note: "Supply to an SEZ without payment of tax — IGST §16(3)." },
  { value: "Deemed_export",       label: "Deemed export",           note: "Notified deemed export (CGST §147). Not zero-rated: GSTR-1 Table 6C, and Table 3.1(a) of GSTR-3B." },
];

/**
 * WHOSE TAX IT IS WHEN THE SALE GOES THROUGH AN E-COMMERCE OPERATOR (migration 920; POST-B-094). Three answers and the ordinary one, which is
 * blank. The three values are the server's (`domain/gst/ecommerce_operator`), and which GSTR-1 table each goes to is the server's too.
 */
export type EcommerceSupply = "" | "operator_collects_tcs" | "operator_pays_tax" | "client_is_operator";

export const ECOMMERCE_SUPPLIES: ReadonlyArray<ClassificationOption<EcommerceSupply>> = [
  { value: "",                      label: "No",                                   note: "Sold directly, not through a platform." },
  { value: "operator_collects_tcs", label: "Yes, and the platform deducts TCS",    note: "This client pays the tax and the platform collects tax at source — CGST §52. GSTR-1 Table 14(a)." },
  { value: "operator_pays_tax",     label: "Yes, and the platform pays the GST",   note: "Restaurant food, cabs, some hotel stays and home services — CGST §9(5). GSTR-1 Table 14(b); this client charges no tax." },
  { value: "client_is_operator",    label: "This client is the platform",          note: "A supplier sold through this client, who pays the tax — CGST §9(5). GSTR-1 Table 15." },
];

function isEcommerceSupply(v: unknown): v is EcommerceSupply {
  return ECOMMERCE_SUPPLIES.some((o) => o.value === v);
}

/** Editor state, before it becomes a payload. */
export interface ClassificationState {
  supplyType: SupplyType;
  invoiceType: InvoiceType;
  isReverseCharge: boolean;
}

export interface EcommerceState {
  ecommerceSupply: EcommerceSupply;
  /** The other side's GSTIN: the platform's, or the supplier's where this client is the platform. */
  ecommerceGstin: string;
}

/** Read off a loaded invoice or a copy, falling back to "no" on a word this screen does not know (see `classificationFrom`). */
export function ecommerceFrom(row: { ecommerce_supply?: string | null; ecommerce_gstin?: string | null } | null | undefined): EcommerceState {
  const ecommerceSupply = isEcommerceSupply(row?.ecommerce_supply) ? row.ecommerce_supply : "";
  return { ecommerceSupply, ecommerceGstin: ecommerceSupply ? row?.ecommerce_gstin ?? "" : "" };
}

/** Where the goods go (POST-A-920), as the create and draft-edit endpoints receive it. Both are always sent, so an emptied box is cleared; a country goes only with an export. */
export function toDestinationPayload(s: { deliveryAddress: string; destinationCountry: string }, isExport: boolean): { delivery_address: string | null; destination_country: string | null } {
  return { delivery_address: s.deliveryAddress.trim() || null, destination_country: isExport ? s.destinationCountry || null : null };
}

/** What the create and draft-edit endpoints receive. Both are always sent, so an answer taken back is cleared; "no" is sent as null. */
export function toEcommercePayload(s: EcommerceState): { ecommerce_supply: Exclude<EcommerceSupply, ""> | null; ecommerce_gstin: string | null } {
  return s.ecommerceSupply
    ? { ecommerce_supply: s.ecommerceSupply, ecommerce_gstin: s.ecommerceGstin.trim().toUpperCase() || null }
    : { ecommerce_supply: null, ecommerce_gstin: null };
}

/** What the create / draft-update endpoints receive. */
export interface ClassificationPayload {
  supply_type: SupplyType;
  invoice_type: InvoiceType;
  is_reverse_charge: boolean;
}

function isSupplyType(v: unknown): v is SupplyType {
  return SUPPLY_TYPES.some((o) => o.value === v);
}

function isInvoiceType(v: unknown): v is InvoiceType {
  return INVOICE_TYPES.some((o) => o.value === v);
}

/**
 * Read the classification off a loaded invoice (or a duplicate seed).
 *
 * Anything unrecognised falls back to the default rather than being passed
 * through. A duplicate seed is JSON out of localStorage and an invoice row may
 * predate a vocabulary change, so an unknown string here is plausible — and
 * sending one back would fail migration 268's CHECK constraint at save time,
 * turning a stale value into an unexplained error on an unrelated edit.
 */
export function classificationFrom(row: {
  supply_type?: string | null;
  invoice_type?: string | null;
  is_reverse_charge?: boolean | null;
} | null | undefined): ClassificationState {
  return {
    supplyType: isSupplyType(row?.supply_type) ? row.supply_type : DEFAULT_SUPPLY_TYPE,
    invoiceType: isInvoiceType(row?.invoice_type) ? row.invoice_type : DEFAULT_INVOICE_TYPE,
    isReverseCharge: !!row?.is_reverse_charge,
  };
}

/**
 * Editor state → API payload.
 *
 * All three are sent every time, including at their defaults. Omitting them
 * would leave the server to fall back — which is exactly the behaviour that
 * made every invoice look like a plain taxable sale — and it would mean a CA
 * who corrected an SEZ draft back to Regular could not save that correction.
 */
export function toClassificationPayload(state: ClassificationState): ClassificationPayload {
  return {
    supply_type: isSupplyType(state.supplyType) ? state.supplyType : DEFAULT_SUPPLY_TYPE,
    invoice_type: isInvoiceType(state.invoiceType) ? state.invoiceType : DEFAULT_INVOICE_TYPE,
    is_reverse_charge: !!state.isReverseCharge,
  };
}

/** GSTN's code for a place of supply outside India. */
const OUTSIDE_INDIA = "96";

/**
 * The question the editor asks the server about these boxes (`/api/sales-invoices/classification-notice`), or null for an ordinary
 * domestic taxable sale, where there is nothing that could disagree. The rule and the sentence are the server's.
 */
export function classificationQuestion(state: ClassificationState, placeOfSupply: string,
                                       tax: { cgst_paise: number; sgst_paise: number; cess_paise: number; igst_paise?: number },
                                       through?: EcommerceState & { invoiceDate: string }): string | null {
  const viaPlatform = !!through?.ecommerceSupply;
  if (!viaPlatform && state.supplyType === DEFAULT_SUPPLY_TYPE && state.invoiceType === DEFAULT_INVOICE_TYPE
      && placeOfSupply !== OUTSIDE_INDIA) return null;
  return new URLSearchParams({
    supply_type: state.supplyType,
    invoice_type: state.invoiceType,
    place_of_supply: placeOfSupply,
    has_central_or_state_tax: String(tax.cgst_paise > 0 || tax.sgst_paise > 0),
    has_cess: String(tax.cess_paise > 0),
    ...(viaPlatform ? {
      ecommerce_supply: through.ecommerceSupply, invoice_date: through.invoiceDate,
      has_tax: String([tax.cgst_paise, tax.sgst_paise, tax.igst_paise ?? 0, tax.cess_paise].some((p) => p > 0)),
    } : {}),
  }).toString();
}

// ── Reading the classification out of an import file ─────────────────────────
//
// WHY THESE DO NOT BEHAVE LIKE classificationFrom
//     classificationFrom falls back to the default when it meets a value it
//     does not recognise, which is right for a row loaded out of the database:
//     the vocabulary may have moved on, and showing the default beats showing
//     an error on an unrelated edit.
//
//     An import file is the opposite case. A cell reading "exemtp" is a typo a
//     CA needs to see, and silently importing it as `taxable` would declare an
//     exempt supply as taxable turnover — the exact mis-declaration migration
//     268 exists to prevent, surfacing months later as a wrong GSTR-1 table 8
//     and an overstated liability. So these return null and the caller rejects
//     the row.

/** Case and separator tolerant: "SEZ with payment" and "sez_with_payment" both
 *  reach SEZ_with_payment. A CA typing a spreadsheet is not typing an enum. */
function normaliseToken(raw: string): string {
  return raw.trim().toLowerCase().replace(/[\s-]+/g, "_");
}

/** An import cell → SupplyType, or null when it names nothing valid. */
export function parseSupplyType(raw: string | undefined): SupplyType | null {
  const token = normaliseToken(raw ?? "");
  if (!token) return null;
  return SUPPLY_TYPES.find((o) => normaliseToken(o.value) === token)?.value ?? null;
}

/** An import cell → InvoiceType, or null when it names nothing valid. */
export function parseInvoiceType(raw: string | undefined): InvoiceType | null {
  const token = normaliseToken(raw ?? "");
  if (!token) return null;
  return INVOICE_TYPES.find((o) => normaliseToken(o.value) === token)?.value ?? null;
}

const TRUE_TOKENS = new Set(["yes", "y", "true", "1"]);
const FALSE_TOKENS = new Set(["no", "n", "false", "0"]);

/**
 * An import cell → reverse-charge flag, or null when it names neither.
 *
 * Spreadsheets spell a boolean many ways and Excel will happily hand over
 * "TRUE", "Yes" or "1" for the same tick. Anything outside these two sets is
 * rejected rather than coerced: "N/A" quietly becoming false would drop the
 * §9(3)/§9(4) reverse-charge flag off a supply that carries it.
 */
export function parseReverseCharge(raw: string | undefined): boolean | null {
  const token = normaliseToken(raw ?? "");
  if (!token) return null;
  if (TRUE_TOKENS.has(token)) return true;
  if (FALSE_TOKENS.has(token)) return false;
  return null;
}

/** An import cell → who pays the tax on a sale through a platform, or null when it names nothing valid. A blank cell is the caller's "no". */
export function parseEcommerceSupply(raw: string | undefined): EcommerceSupply | null {
  const token = normaliseToken(raw ?? "");
  if (!token) return null;
  return ECOMMERCE_SUPPLIES.find((o) => o.value && o.value === token)?.value ?? null;
}
export const ECOMMERCE_SUPPLY_VALUES = ECOMMERCE_SUPPLIES.map((o) => o.value).filter(Boolean).join(", ");

/** The accepted spellings, for import hints and error messages. */
export const SUPPLY_TYPE_VALUES = SUPPLY_TYPES.map((o) => o.value).join(", ");
export const INVOICE_TYPE_VALUES = INVOICE_TYPES.map((o) => o.value).join(", ");

/**
 * True when this invoice is anything other than a plain domestic taxable sale.
 *
 * Presentational only — it decides whether the form draws attention to the
 * classification, never what the invoice means.
 */
export function isNonStandard(state: ClassificationState): boolean {
  return state.supplyType !== DEFAULT_SUPPLY_TYPE
    || state.invoiceType !== DEFAULT_INVOICE_TYPE
    || state.isReverseCharge;
}
