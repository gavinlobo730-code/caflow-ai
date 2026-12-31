/**
 * Sales-invoice CSV/XLSX import — pure mapping & validation (PR-2, refined
 * for fully-manual invoice numbering + Product/Service-driven lines).
 *
 * Groups flat line-rows into invoices and maps them onto the EXISTING
 * /api/sales-invoices/ create payload (no parallel invoice logic). All money is
 * converted to integer paise here; GST rate is sent as gst_rate_percent, the
 * field InvoiceLineIn (apps/api/models/invoices.py) actually declares — a
 * previous gst_rate_bps field here was silently dropped by Pydantic and every
 * imported line fell back to the model's 18% default (Beta-readiness Part 4).
 * Kept pure so it is unit-tested.
 *
 * invoice_no is now REQUIRED on every row and IS the grouping key — rows
 * sharing one invoice_no become one multi-line invoice (the old separate
 * invoice_ref column existed only to fake this; it's retired now that a real
 * invoice number is required anyway). The server validates its shape (CGST
 * Rule 46(b)) and rejects a duplicate for this client exactly as a manually
 * typed one would — same endpoint, same check, no separate import-only path.
 *
 * product_service is REQUIRED on every row, exactly as it is on the four
 * credit/debit-note importers: InvoiceLineIn / SalesInvoiceLineIn
 * (apps/api/models/invoices.py) make service_catalogue_id mandatory on every
 * line, so a row with no Product/Service passes any browser-side check that
 * does not ask for it and then fails at POST with "Product/Service is required
 * on every line item" in the final report, after the CA has already read a
 * clean preview. The mapper refuses it here instead, and a name that is not in
 * the catalogue yet is the "+ Add" action of the Resolve step. It does NOT
 * create a catalogue item from a spreadsheet cell: an item needs an HSN from the
 * firm library, a kind and a GST rate, which a cell cannot supply.
 *
 * A row that names an existing Product/Service gets hsn_sac/rate/gst_rate as
 * OPTIONAL OVERRIDES (blank = use the catalogue item's own values) — mirroring
 * how picking a preset pre-fills a manually-created line. description works
 * the same way EXCEPT it never falls back to the product's Name (matching the
 * manual editor's serviceToLine): a row still needs an explicit description,
 * either in its own column or on the matched preset. The values are copied
 * onto the line AND the line is linked via service_catalogue_id
 * (InvoiceLineIn.service_catalogue_id, migration 184) — the link is also what
 * makes an issued invoice actually draw down inventory
 * (services/inventory_service.py's apply_sale_to_inventory is gated on this field
 * being set per line).
 *
 * unit has no import column — like the manual editor, it's never surfaced to
 * the CA at all (nobody sets it explicitly). It's still read silently from a
 * matched product_service's own unit, and the server defaults it to "NOS"
 * when blank (CGST Rule 46(i) requires SOME unit of measure for goods, but
 * not a value the CA has to think about).
 */

import {
  DEFAULT_INVOICE_TYPE, DEFAULT_SUPPLY_TYPE,
  ECOMMERCE_SUPPLY_VALUES, INVOICE_TYPE_VALUES, SUPPLY_TYPE_VALUES,
  parseEcommerceSupply, parseInvoiceType, parseReverseCharge, parseSupplyType,
  type EcommerceSupply, type InvoiceType, type SupplyType,
} from "./classification.ts";
import { paiseFromRupeeInput, bpsFromPercentInput, parseQuantity } from "../money/rupeeInput.ts";
import { gstRateCellProblem } from "../imports/gstRate.ts";

export interface CustomerRef { id: string; name: string; }

/** The subset of ServiceCatalogueItem this mapper needs to pre-fill a line. */
export interface ServiceRef {
  id: string;
  name: string;
  description?: string | null;
  hsn_sac?: string | null;
  gst_rate_bps?: number | null;
  default_rate_paise?: number | null;
  unit?: string | null;
}

export interface BuiltLine {
  description: string;
  hsn_sac?: string;
  quantity: number;
  rate_paise: number;        // integer paise (rupees × 100)
  gst_rate_percent: number;  // e.g. 18 for 18%
  unit?: string;
  /** Links this line to the matched Product/Service catalogue item — see
   * the module docstring above. REQUIRED, as BuiltNoteLine's is: the server
   * refuses a line without it, so a mapper edit that let an unlinked line
   * through would be a type error here rather than a row that fails at POST. */
  service_catalogue_id: string;
}

export interface BuiltInvoice {
  client_id: string;
  customer_id: string;
  invoice_no: string;        // required — also the grouping key
  invoice_date: string;
  due_date?: string;
  supply_state_code?: string;
  // Always present, never optional. Sending the resolved value even at its
  // default is what toClassificationPayload does for the form, and for the same
  // reason: leaving the server to fall back is the behaviour that made every
  // invoice look like a plain taxable sale in the first place.
  supply_type: SupplyType;
  invoice_type: InvoiceType;
  is_reverse_charge: boolean;
  /** Only on a sale through an e-commerce platform (POST-B-094). */
  ecommerce_supply?: EcommerceSupply;
  ecommerce_gstin?: string;
  lines: BuiltLine[];
}

export interface BuildResult {
  invoices: BuiltInvoice[];
  errors: string[];       // human-readable, per-row failure reasons
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** A spreadsheet cell with the marks a person puts in taken off. */
function cell(v: string | undefined): string { return (v ?? "").trim().replace(/[\s₹%]/g, ""); }

/**
 * Rupees cell → integer paise, or NaN when the cell is not an amount.
 *
 * NaN because the call site already gates on `Number.isFinite`; what changes is
 * WHICH cells are finite. `Math.round(parseFloat(cell) * 100)` read "1,25,000"
 * as **1** — finite, so the guard passed — and a sales invoice imported from a
 * Tally export carried one rupee of taxable value onto GSTR-1.
 */
function toPaise(v: string | undefined): number {
  const p = paiseFromRupeeInput(cell(v));
  return p === null ? NaN : p;
}

/** Percent cell → basis points, or NaN. Same reasoning. */
function toBps(v: string | undefined): number {
  const b = bpsFromPercentInput(cell(v));
  return b === null ? NaN : b;
}

/** Quantity cell → the number the line payload carries, or NaN. */
function toQty(v: string | undefined): number {
  const q = parseQuantity(cell(v));
  return q === null ? NaN : q;
}

export interface ImportColumn { key: string; label: string; required: boolean; hint?: string; }

/** The import columns (also drives the downloadable template). */
export const SALES_INVOICE_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "invoice_no", label: "Invoice Number", required: true, hint: "The real invoice number. Share it across rows to group them into one multi-line invoice." },
  { key: "customer", label: "Customer", required: true, hint: "Existing customer name (must already exist for this client)" },
  { key: "invoice_date", label: "Invoice Date", required: true, hint: "YYYY-MM-DD — must match across rows sharing an invoice number" },
  { key: "due_date", label: "Due Date", required: false, hint: "YYYY-MM-DD (optional) — must match across rows sharing an invoice number" },
  { key: "supply_state_code", label: "Supply State Code", required: false, hint: "2-digit GST state code, e.g. 27 (optional)" },
  { key: "product_service", label: "Product/Service", required: true, hint: "REQUIRED on every line — existing catalogue item name (the server rejects a line with no catalogue item); pre-fills description/HSN/rate/GST/unit" },
  { key: "description", label: "Description", required: false, hint: "Required unless the Product/Service has its own description" },
  { key: "hsn_sac", label: "HSN/SAC", required: false, hint: "HSN or SAC code (optional; overrides the Product/Service's own)" },
  { key: "quantity", label: "Quantity", required: true, hint: "e.g. 1" },
  { key: "rate", label: "Rate (₹)", required: false, hint: "Per-unit rate in rupees, e.g. 1500.00 — required unless the Product/Service has a default price" },
  { key: "gst_rate", label: "GST %", required: false, hint: "e.g. 18 (for 18%) — required unless the Product/Service has a default rate" },
  // GSTR-1 classification (task #157). Header-level, like invoice_date — the
  // classifier branches on the invoice, not the line. Left blank, each falls to
  // migration 268's column default, which is a plain domestic taxable sale.
  { key: "supply_type", label: "Supply Type", required: false, hint: `How the supply is taxed — one of: ${SUPPLY_TYPE_VALUES}. Blank = ${DEFAULT_SUPPLY_TYPE}. Must match across rows sharing an invoice number.` },
  { key: "invoice_type", label: "Invoice Type", required: false, hint: `One of: ${INVOICE_TYPE_VALUES}. Blank = ${DEFAULT_INVOICE_TYPE}. Must match across rows sharing an invoice number.` },
  { key: "reverse_charge", label: "Reverse Charge", required: false, hint: "yes / no (blank = no) — CGST §9(3)/§9(4). Must match across rows sharing an invoice number." },
  { key: "ecommerce_supply", label: "Through a Platform", required: false, hint: `Only for a sale through an e-commerce platform — one of: ${ECOMMERCE_SUPPLY_VALUES}. Blank = sold directly. Must match across rows sharing an invoice number.` },
  { key: "ecommerce_gstin", label: "Platform GSTIN", required: false, hint: "The platform's GSTIN; where the client is the platform, the supplier's. Only with Through a Platform." },
];

/**
 * Build invoice payloads from parsed CSV/XLSX rows.
 * - Rows sharing an invoice_no become one invoice with multiple lines.
 * - Unknown customers/products, bad dates/numbers, and header fields that
 *   disagree with an invoice_no's already-established row are reported and
 *   the offending row is skipped (the rest of that invoice's rows still
 *   import) — the same "reject the row, keep the group" precedent this
 *   mapper already used for a mismatched customer.
 */
export function buildSalesInvoices(
  rows: Record<string, string>[],
  clientId: string,
  customers: CustomerRef[],
  services: ServiceRef[] = [],
): BuildResult {
  const customersByName = new Map(customers.map((c) => [c.name.trim().toLowerCase(), c.id]));
  const servicesByName = new Map(services.map((s) => [s.name.trim().toLowerCase(), s]));
  const groups = new Map<string, BuiltInvoice>();
  const errors: string[] = [];

  rows.forEach((r, i) => {
    const rowNo = i + 1;
    const invoiceNo = (r.invoice_no ?? "").trim();
    const customerName = (r.customer ?? "").trim();
    const invoiceDate = (r.invoice_date ?? "").trim();
    const dueDate = (r.due_date ?? "").trim();
    const supplyStateCode = (r.supply_state_code ?? "").trim();
    const productName = (r.product_service ?? "").trim();
    const customerId = customersByName.get(customerName.toLowerCase());
    const service = productName ? servicesByName.get(productName.toLowerCase()) : undefined;

    if (!invoiceNo) { errors.push(`Row ${rowNo}: invoice_no is required`); return; }
    if (!customerId) { errors.push(`Row ${rowNo}: unknown customer "${customerName}" — create the customer first`); return; }
    if (!DATE_RE.test(invoiceDate)) { errors.push(`Row ${rowNo}: invoice_date must be YYYY-MM-DD`); return; }
    if (dueDate && !DATE_RE.test(dueDate)) { errors.push(`Row ${rowNo}: due_date must be YYYY-MM-DD`); return; }
    // Mandatory on every line (InvoiceLineIn.require_service_catalogue_id), asked
    // in the two steps parseSalesNoteRows asks it: nothing named, then named but
    // not in the catalogue. A name the catalogue lacks is the Resolve step's
    // "+ Add"; a blank cell has nothing to resolve and is the CA's to fill.
    if (!productName) { errors.push(`Row ${rowNo}: product_service is required on every line (Product/Service is mandatory on every invoice line)`); return; }
    if (!service) { errors.push(`Row ${rowNo}: unknown product/service "${productName}" — create it first`); return; }

    // GSTR-1 classification. Blank means "the default", a value that is present
    // but unrecognised is a typo the CA must see — importing "exemtp" as
    // taxable would declare an exempt supply as taxable turnover.
    const supplyRaw = (r.supply_type ?? "").trim();
    const supplyType = supplyRaw ? parseSupplyType(supplyRaw) : DEFAULT_SUPPLY_TYPE;
    if (!supplyType) { errors.push(`Row ${rowNo}: unknown supply_type "${supplyRaw}" — use one of: ${SUPPLY_TYPE_VALUES}`); return; }

    const invoiceTypeRaw = (r.invoice_type ?? "").trim();
    const invoiceType = invoiceTypeRaw ? parseInvoiceType(invoiceTypeRaw) : DEFAULT_INVOICE_TYPE;
    if (!invoiceType) { errors.push(`Row ${rowNo}: unknown invoice_type "${invoiceTypeRaw}" — use one of: ${INVOICE_TYPE_VALUES}`); return; }

    const reverseRaw = (r.reverse_charge ?? "").trim();
    const parsedReverse = reverseRaw ? parseReverseCharge(reverseRaw) : false;
    if (parsedReverse === null) { errors.push(`Row ${rowNo}: reverse_charge must be yes or no, not "${reverseRaw}"`); return; }
    const isReverseCharge = parsedReverse;

    const throughRaw = (r.ecommerce_supply ?? "").trim();
    const through = throughRaw ? parseEcommerceSupply(throughRaw) : "";
    if (through === null) { errors.push(`Row ${rowNo}: unknown ecommerce_supply "${throughRaw}" — use one of: ${ECOMMERCE_SUPPLY_VALUES}, or leave it blank`); return; }
    const throughGstin = (r.ecommerce_gstin ?? "").trim().toUpperCase();
    if (throughGstin && !through) { errors.push(`Row ${rowNo}: ecommerce_gstin is given but ecommerce_supply is blank — say who pays the tax, or clear both`); return; }

    const description = (r.description ?? "").trim() || (service.description?.trim() ?? "");
    if (!description) { errors.push(`Row ${rowNo}: description is required (or use a Product/Service that has its own description set)`); return; }

    const qty = toQty(r.quantity);
    if (!Number.isFinite(qty) || qty <= 0) { errors.push(`Row ${rowNo}: quantity must be a positive number`); return; }

    const rateRaw = (r.rate ?? "").trim();
    const ratePaise = rateRaw ? toPaise(r.rate) : (service.default_rate_paise ?? NaN);
    if (!Number.isFinite(ratePaise) || ratePaise < 0) { errors.push(`Row ${rowNo}: rate (₹) must be a non-negative number (or give a Product/Service with a default price)`); return; }

    const gstRaw = (r.gst_rate ?? "").trim();
    const gstBps = gstRaw ? toBps(r.gst_rate) : (service.gst_rate_bps ?? NaN);
    const gstProblem = gstRateCellProblem(gstBps, rowNo, gstRaw);
    if (gstProblem) { errors.push(gstProblem); return; }

    const line: BuiltLine = {
      description,
      hsn_sac: (r.hsn_sac ?? "").trim() || service.hsn_sac?.trim() || undefined,
      quantity: qty,
      rate_paise: ratePaise,   // integer paise — never float
      gst_rate_percent: gstBps / 100,
      unit: service.unit?.trim() || undefined,
      service_catalogue_id: service.id,
    };

    const existing = groups.get(invoiceNo);
    if (existing) {
      if (existing.customer_id !== customerId) {
        errors.push(`Row ${rowNo}: invoice_no "${invoiceNo}" is already used with a different customer`); return;
      }
      if (existing.invoice_date !== invoiceDate) {
        errors.push(`Row ${rowNo}: invoice_no "${invoiceNo}" is already used with a different invoice_date`); return;
      }
      if ((existing.due_date ?? "") !== dueDate) {
        errors.push(`Row ${rowNo}: invoice_no "${invoiceNo}" is already used with a different due_date`); return;
      }
      if ((existing.supply_state_code ?? "") !== supplyStateCode) {
        errors.push(`Row ${rowNo}: invoice_no "${invoiceNo}" is already used with a different supply_state_code`); return;
      }
      // The classification is a property of the invoice, not the line, so two
      // rows of one invoice disagreeing is a mistake in the file. Silently
      // keeping the first row's value would mean the CA's correction on row 2
      // vanished — and one invoice cannot be both exempt and taxable.
      if (existing.supply_type !== supplyType) {
        errors.push(`Row ${rowNo}: invoice_no "${invoiceNo}" is already used with a different supply_type`); return;
      }
      if (existing.invoice_type !== invoiceType) {
        errors.push(`Row ${rowNo}: invoice_no "${invoiceNo}" is already used with a different invoice_type`); return;
      }
      if (existing.is_reverse_charge !== isReverseCharge) {
        errors.push(`Row ${rowNo}: invoice_no "${invoiceNo}" is already used with a different reverse_charge`); return;
      }
      if ((existing.ecommerce_supply ?? "") !== through || (existing.ecommerce_gstin ?? "") !== throughGstin) {
        errors.push(`Row ${rowNo}: invoice_no "${invoiceNo}" is already used with a different ecommerce_supply or ecommerce_gstin`); return;
      }
      existing.lines.push(line);
    } else {
      groups.set(invoiceNo, {
        client_id: clientId,
        customer_id: customerId,
        invoice_no: invoiceNo,
        invoice_date: invoiceDate,
        due_date: dueDate || undefined,
        supply_state_code: supplyStateCode || undefined,
        supply_type: supplyType,
        invoice_type: invoiceType,
        is_reverse_charge: isReverseCharge,
        ...(through ? { ecommerce_supply: through, ecommerce_gstin: throughGstin || undefined } : {}),
        lines: [line],
      });
    }
  });

  return { invoices: Array.from(groups.values()), errors };
}
