/**
 * CSV/XLSX bulk-import mappers for the client workspace.
 *
 * One self-contained module per the project's import pattern: every mapper is a
 * PURE function (flat parsed rows → typed API payloads + per-row errors) that maps
 * onto the EXISTING create endpoints — no parallel write logic. Money is always
 * integer paise (rupees × 100) and tax rates are basis points (percent × 100), to
 * match the backend; never floating point.
 *
 * Covers: Customers, Vendors, Purchase Bills, Receipts, Payroll Employees.
 * (Sales invoices have their own mapper at lib/invoices/importMapping.ts.)
 */

import { datesToSend } from "../purchases/lateBill.ts";
import { OPENING_DAY_HINT } from "../accounting/openingDay.ts";
import { paiseFromRupeeInput, bpsFromPercentInput, parseQuantity } from "../money/rupeeInput.ts";
import { gstRateCellProblem } from "./gstRate.ts";
// Relative, not "@/…": the node test runner resolves no tsconfig paths and
// imports this module directly — see the sibling import above.
import { PAYMENT_MODES } from "../payments/modes.ts";
import { gstinProblem } from "../gst/gstin.ts";
import { panProblem } from "../identifiers/pan.ts";

// ── Shared helpers ───────────────────────────────────────────────────────────

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

// GSTIN — CGST Act §25, through `lib/gst/gstin.gstinProblem`, which is the
// one browser implementation and is pinned to apps/api by
// tests/fixtures/gstin.json. A private shape regex lived here and accepted
// every transposition inside the PAN, which is the commonest wrong GSTIN and
// exactly the one a spreadsheet import introduces.
// PAN — IT Act §139A, through `lib/identifiers/pan.panProblem`, which
// normalises exactly as `domain/validators.validate_pan` does. A private
// shape regex here tested the raw cell.

export interface ImportColumn { key: string; label: string; required: boolean; hint?: string; }

function str(v: string | undefined): string { return (v ?? "").trim(); }
/** A spreadsheet cell with the marks a person puts in one taken off: the
 *  currency symbol, a stray percent sign. Commas are left for the one reader (POST-A-570). */
function cell(v: string | undefined): string { return str(v).replace(/[\s₹%]/g, ""); }

/**
 * Rupees string → integer paise, or NaN when the cell is not an amount.
 *
 * NaN rather than null because every call site below already gates on
 * `Number.isFinite`, which is what makes this a safe swap: what changes is
 * WHICH cells are finite. It was `Math.round(parseFloat(cell) * 100)`, and
 * parseFloat is not a rupee parser — it reads "1,25,000" as **1**, which is
 * finite, so every one of those guards passed and a spreadsheet exported from
 * Tally imported one rupee. "1e3" was ₹1,000 and "1200abc" was ₹1,200 on the
 * same reasoning.
 */
function toPaise(rupees: string | undefined): number {
  const p = paiseFromRupeeInput(cell(rupees));
  return p === null ? NaN : p;
}

/** Percent string → basis points (e.g. "18" → 1800), or NaN. Same reasoning. */
function toBps(percent: string | undefined): number {
  const b = bpsFromPercentInput(cell(percent));
  return b === null ? NaN : b;
}

/** A quantity cell → the number the line payload carries, or NaN. */
function toQty(v: string | undefined): number {
  const q = parseQuantity(cell(v));
  return q === null ? NaN : q;
}
/** Permissive boolean parse for spreadsheet cells: yes/true/1/y → true. */
function toBool(v: string | undefined, fallback = false): boolean {
  const s = str(v).toLowerCase();
  if (!s) return fallback;
  return ["yes", "y", "true", "1", "t"].includes(s);
}

export interface NameRef { id: string; name: string; }

// ── Customers → POST /api/customers/ ─────────────────────────────────────────

export interface BuiltCustomer {
  client_id: string;
  name: string;
  gstin?: string;
  state_code?: string;
  pan?: string;
  email?: string;
  phone?: string;
  city?: string;
  state?: string;
  opening_balance_paise: number;
  opening_balance_date?: string;
  credit_days?: number;
}

/** Asked by the server of a row that carries an opening balance, where nothing in this client's books gives the day (POST-A-998). */
const OPENING_DAY_COLUMN: ImportColumn = { key: "opening_date", label: "Opening Balance As At", required: false, hint: `YYYY-MM-DD. ${OPENING_DAY_HINT}` };

export const CUSTOMER_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "name", label: "Name", required: true, hint: "Customer / party name" },
  { key: "gstin", label: "GSTIN", required: false, hint: "15-char GSTIN, e.g. 27AABCU9603R1ZN (optional)" },
  { key: "state_code", label: "State Code", required: false, hint: "2-digit GST state code (auto-derived from GSTIN if blank)" },
  { key: "pan", label: "PAN", required: false, hint: "10-char PAN, e.g. AABCU9603R (optional)" },
  { key: "email", label: "Email", required: false, hint: "Billing email (optional)" },
  { key: "phone", label: "Phone", required: false, hint: "Contact phone (optional)" },
  { key: "city", label: "City", required: false, hint: "City (optional)" },
  { key: "state", label: "State", required: false, hint: "State name (optional)" },
  { key: "opening_balance", label: "Opening Balance (₹)", required: false, hint: "Opening receivable in rupees, e.g. 0" },
  OPENING_DAY_COLUMN,
  { key: "credit_days", label: "Credit Days", required: false, hint: "Blank where no payment terms are agreed: the invoices then have no due date" },
];

export function buildCustomers(rows: Record<string, string>[], clientId: string): { records: BuiltCustomer[]; errors: string[] } {
  const records: BuiltCustomer[] = [];
  const errors: string[] = [];
  const seen = new Set<string>();

  rows.forEach((r, i) => {
    const rowNo = i + 1;
    const name = str(r.name);
    if (!name) { errors.push(`Row ${rowNo}: name is required`); return; }
    if (seen.has(name.toLowerCase())) { errors.push(`Row ${rowNo}: duplicate name "${name}" in this file`); return; }

    const gstin = str(r.gstin).toUpperCase() || undefined;
    const gstinIssue = gstinProblem(gstin);
    if (gstinIssue) { errors.push(`Row ${rowNo}: ${gstinIssue}`); return; }
    const pan = str(r.pan).toUpperCase() || undefined;
    const panIssue = panProblem(pan);
    if (panIssue) { errors.push(`Row ${rowNo}: ${panIssue}`); return; }

    const stateCode = str(r.state_code) || (gstin ? gstin.slice(0, 2) : undefined);
    const creditDaysRaw = str(r.credit_days);
    const creditDays = creditDaysRaw ? parseInt(creditDaysRaw, 10) : undefined;
    if (creditDays !== undefined && (!Number.isFinite(creditDays) || creditDays < 0)) {
      errors.push(`Row ${rowNo}: credit_days must be a non-negative whole number`); return;
    }
    // A blank/absent opening_balance must map to 0, not NaN — toPaise("") is
    // NaN, which JSON.stringify turns into `null` on the wire, and the
    // backend's opening_balance_paise: int = 0 (non-Optional) rejects a
    // literal null with a validation error, failing every row that leaves
    // this optional column blank.
    const openingBalanceRaw = str(r.opening_balance);
    const openingBalancePaise = openingBalanceRaw ? toPaise(r.opening_balance) : 0;
    if (openingBalanceRaw && !Number.isFinite(openingBalancePaise)) {
      errors.push(`Row ${rowNo}: opening_balance must be a valid number`); return;
    }
    const openingDay = str(r.opening_date);
    if (openingDay && !DATE_RE.test(openingDay)) { errors.push(`Row ${rowNo}: opening_date must be YYYY-MM-DD`); return; }

    seen.add(name.toLowerCase());
    records.push({
      client_id: clientId,
      name,
      gstin,
      state_code: stateCode || undefined,
      pan,
      email: str(r.email) || undefined,
      phone: str(r.phone) || undefined,
      city: str(r.city) || undefined,
      state: str(r.state) || undefined,
      opening_balance_paise: openingBalancePaise,
      opening_balance_date: openingDay || undefined,
      credit_days: creditDays,
    });
  });

  return { records, errors };
}

// ── Vendors → POST /api/vendors/ ─────────────────────────────────────────────

// NO SECTION LIST HERE, DELIBERATELY. This held ["194C","194I","194J","194H",
// "194A"] and rejected the row for anything else — which meant it refused
// eight sections the engine DOES hold (193, 194, 194B, 194D, 194G, 194K,
// 194LA, 194Q). A third list, narrower than the screen's and narrower than the
// registry, silently unimportable.
//
// The server is the authority and now says something a CA can act on: a
// section the engine cannot answer for is refused at the vendor master with a
// sentence naming it and listing what IS available
// (domain/tds/residency.deduction_section_refusal). Re-stating a subset of
// that here can only be wrong in one of two directions.

export interface BuiltVendor {
  client_id: string;
  name: string;
  gstin?: string;
  state_code?: string;
  pan?: string;
  email?: string;
  phone?: string;
  tds_applicable: boolean;
  tds_section?: string;
  residential_status?: "resident" | "non_resident";
  tds_rate_bps: number;
  opening_balance_paise: number;
  opening_balance_date?: string;
}

export const VENDOR_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "name", label: "Name", required: true, hint: "Vendor / supplier name" },
  { key: "gstin", label: "GSTIN", required: false, hint: "15-char GSTIN (optional)" },
  { key: "pan", label: "PAN", required: false, hint: "10-char PAN (optional)" },
  { key: "email", label: "Email", required: false, hint: "Contact email (optional)" },
  { key: "phone", label: "Phone", required: false, hint: "Contact phone (optional)" },
  { key: "tds_applicable", label: "TDS Applicable", required: false, hint: "yes / no" },
  { key: "tds_section", label: "TDS Section", required: false, hint: "e.g. 194C, 194J(B), 194I(A) (if TDS applicable)" },
  { key: "residential_status", label: "Resident for Income Tax", required: false, hint: "yes / no (needed if TDS applicable)" },
  { key: "opening_balance", label: "Opening Balance (₹)", required: false, hint: "Opening payable in rupees, e.g. 0" },
  OPENING_DAY_COLUMN,
];

export function buildVendors(rows: Record<string, string>[], clientId: string): { records: BuiltVendor[]; errors: string[] } {
  const records: BuiltVendor[] = [];
  const errors: string[] = [];
  const seen = new Set<string>();

  rows.forEach((r, i) => {
    const rowNo = i + 1;
    const name = str(r.name);
    if (!name) { errors.push(`Row ${rowNo}: name is required`); return; }
    if (seen.has(name.toLowerCase())) { errors.push(`Row ${rowNo}: duplicate name "${name}" in this file`); return; }

    const gstin = str(r.gstin).toUpperCase() || undefined;
    const gstinIssue = gstinProblem(gstin);
    if (gstinIssue) { errors.push(`Row ${rowNo}: ${gstinIssue}`); return; }
    const pan = str(r.pan).toUpperCase() || undefined;
    const panIssue = panProblem(pan);
    if (panIssue) { errors.push(`Row ${rowNo}: ${panIssue}`); return; }

    const tdsApplicable = toBool(r.tds_applicable);
    let tdsSection: string | undefined;
    if (tdsApplicable) {
      tdsSection = str(r.tds_section).toUpperCase();
      // Presence only. WHICH section is valid is the engine's question, and it
      // answers it with a sentence naming the section and listing the ones it
      // holds; a list here could only be a stale copy of that.
      if (!tdsSection) {
        errors.push(`Row ${rowNo}: tds_section is required when TDS applies`); return;
      }
    }
    // Asked and never taken to be yes (POST-A-998): a resident and a non-resident bear different tax. `toBool` reads anything that is not a yes as
    // a no, so the words are read here.
    const residentText = str(r.residential_status).toLowerCase();
    const residence = ["yes", "y", "resident", "true"].includes(residentText) ? "resident" as const
      : ["no", "n", "non-resident", "non_resident", "non resident", "false"].includes(residentText) ? "non_resident" as const : undefined;
    if (residentText && !residence) {
      errors.push(`Row ${rowNo}: Resident for Income Tax must be yes or no, not "${str(r.residential_status)}"`); return;
    }
    if (tdsApplicable && !residence) {
      errors.push(`Row ${rowNo}: say whether "${name}" is a resident for income tax (yes or no), because TDS applies`); return;
    }
    // A blank/absent opening_balance must map to 0, not NaN — toPaise("") is
    // NaN, which JSON.stringify turns into `null` on the wire, and the
    // backend's opening_balance_paise: int = 0 (non-Optional) rejects a
    // literal null with a validation error, failing every row that leaves
    // this optional column blank.
    const openingBalanceRaw = str(r.opening_balance);
    const openingBalancePaise = openingBalanceRaw ? toPaise(r.opening_balance) : 0;
    if (openingBalanceRaw && !Number.isFinite(openingBalancePaise)) {
      errors.push(`Row ${rowNo}: opening_balance must be a valid number`); return;
    }
    const openingDay = str(r.opening_date);
    if (openingDay && !DATE_RE.test(openingDay)) { errors.push(`Row ${rowNo}: opening_date must be YYYY-MM-DD`); return; }

    seen.add(name.toLowerCase());
    records.push({
      client_id: clientId,
      name,
      gstin,
      state_code: gstin ? gstin.slice(0, 2) : undefined,
      pan,
      email: str(r.email) || undefined,
      phone: str(r.phone) || undefined,
      tds_applicable: tdsApplicable,
      tds_section: tdsSection,
      residential_status: residence,
      // NO RATE IS READ, so a LITERAL zero — the one value
      // scripts/a-screen-does-not-set-a-vendors-tds-rate.test.ts allows, and
      // written here rather than through a local so that guard can see it.
      // vendors.tds_rate_bps is the dead field PUR-06 removed from the vendor
      // form: the engine resolves the rate from the section, the payee's PAN,
      // the year's aggregate and s.206AA, and never reads this column.
      // Requiring it here made a CSV import demand a number that is ignored —
      // and every rate a CA typed into that column was, in production, the
      // s.194C COMPANY rate applied to individual contractors.
      tds_rate_bps: 0,
      opening_balance_paise: openingBalancePaise,
      opening_balance_date: openingDay || undefined,
    });
  });

  return { records, errors };
}

// ── Products & Services → POST /api/service-catalogue/ ──────────────────────

export interface BuiltService {
  client_id: string;
  name: string;
  description?: string;
  kind: "good" | "service";
  category?: string;
  hsn_sac?: string;
  gst_rate_bps?: number;
  default_rate_paise: number;
  purchase_price_paise?: number;
  notes?: string;
  unit?: string;
  opening_qty_units?: number;
  opening_cost_paise?: number;
}

export const SERVICE_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "name", label: "Name", required: true, hint: "Product / service name" },
  { key: "description", label: "Description", required: false, hint: "Line description shown on the invoice (optional)" },
  { key: "kind", label: "Kind", required: true, hint: "product / service" },
  { key: "category", label: "Category", required: false, hint: "e.g. Compliance (optional)" },
  { key: "hsn_sac", label: "HSN/SAC", required: false, hint: "Must already be in the firm's HSN/SAC library (optional)" },
  { key: "gst_rate", label: "GST %", required: false, hint: "e.g. 18 — left blank, each line that names the item asks for it" },
  { key: "selling_price", label: "Selling Price (₹)", required: false, hint: "Default selling price in rupees (optional)" },
  { key: "purchase_price", label: "Purchase Price (₹)", required: false, hint: "Default purchase price in rupees (optional)" },
  { key: "unit", label: "Unit", required: false, hint: "GST Unit Quantity Code, e.g. KGS, NOS, LTR — Product rows only (optional)" },
  { key: "opening_qty", label: "Opening Qty", required: false, hint: "Opening stock quantity — Product rows only (optional)" },
  { key: "opening_cost", label: "Opening Stock Value (₹)", required: false, hint: "Total cost of the opening quantity, not per-unit — Product rows only (optional)" },
  { key: "notes", label: "Notes", required: false, hint: "Internal note (optional)" },
];

export function buildServices(rows: Record<string, string>[], clientId: string): { records: BuiltService[]; errors: string[] } {
  const records: BuiltService[] = [];
  const errors: string[] = [];
  const seen = new Set<string>();

  rows.forEach((r, i) => {
    const rowNo = i + 1;
    const name = str(r.name);
    if (!name) { errors.push(`Row ${rowNo}: name is required`); return; }
    const nameKey = name.toLowerCase().replace(/\s+/g, " ");
    if (seen.has(nameKey)) { errors.push(`Row ${rowNo}: duplicate name "${name}" in this file`); return; }

    // "good" is the internal/API value (matches hsn_type and the backend
    // model); "product" is accepted as an alias since that's the label the
    // app itself now shows everywhere ("New Product/Service", the Kind
    // dropdown) — a CA typing what they see in the app must not be rejected.
    const kindRaw = str(r.kind).toLowerCase();
    const isGood = kindRaw === "good" || kindRaw === "product";
    const kind: "good" | "service" = isGood ? "good" : "service";
    if (!isGood && kindRaw !== "service") {
      errors.push(kindRaw ? `Row ${rowNo}: kind must be "product" or "service"` : `Row ${rowNo}: say whether it is a "product" or a "service" (kind)`); return;
    }

    const gstRaw = str(r.gst_rate);
    // Blank is "no usual rate": a line that names the item then asks for one.
    const gstRateBps = gstRaw ? toBps(r.gst_rate) : undefined;
    if (gstRateBps !== undefined && (!Number.isFinite(gstRateBps) || gstRateBps < 0 || gstRateBps > 10000)) {
      errors.push(`Row ${rowNo}: GST % must be between 0 and 100`); return;
    }

    const sellingRaw = str(r.selling_price);
    const sellingPaise = sellingRaw ? toPaise(r.selling_price) : 0;
    if (sellingRaw && (!Number.isFinite(sellingPaise) || sellingPaise < 0)) {
      errors.push(`Row ${rowNo}: selling price must be a non-negative number`); return;
    }
    const purchaseRaw = str(r.purchase_price);
    const purchasePaise = purchaseRaw ? toPaise(r.purchase_price) : undefined;
    if (purchaseRaw && (purchasePaise === undefined || !Number.isFinite(purchasePaise) || purchasePaise < 0)) {
      errors.push(`Row ${rowNo}: purchase price must be a non-negative number`); return;
    }

    // Unit + opening stock — goods only. A service row can't carry either
    // (CGST Rule 46(i): UQC applies to goods, not services); silently
    // dropping them for a service row (rather than erroring) matches how
    // the manual form only shows these fields for kind=good.
    const unit = isGood ? (str(r.unit).toUpperCase() || undefined) : undefined;
    let openingQty: number | undefined;
    let openingCostPaise: number | undefined;
    if (isGood) {
      const openingQtyRaw = str(r.opening_qty);
      if (openingQtyRaw) {
        // THE SAME THREE DECIMALS THE COLUMN HAS, through the helper the
        // invoice and bill line importers already use (INV-09). This was
        // `num()`, which is `parseFloat`: it reads "1,000" as **1** and
        // accepts 1.2345, which Postgres rounds to NUMERIC(10,3) while
        // `seed_opening_balance` derives the opening VALUE from the unrounded
        // figure — the drift `domain/quantity.py`'s own docstring says it
        // exists to stop.
        openingQty = toQty(r.opening_qty);
        if (!Number.isFinite(openingQty) || (openingQty as number) < 0) {
          errors.push(`Row ${rowNo}: opening qty must be a non-negative number with at most 3 decimals`); return;
        }
        if (openingQty === 0) openingQty = undefined;
      }
      const openingCostRaw = str(r.opening_cost);
      if (openingCostRaw) {
        openingCostPaise = toPaise(r.opening_cost);
        if (!Number.isFinite(openingCostPaise) || openingCostPaise < 0) {
          errors.push(`Row ${rowNo}: opening stock value must be a non-negative number`); return;
        }
      }
    }

    seen.add(nameKey);
    records.push({
      client_id: clientId,
      name,
      description: str(r.description) || undefined,
      kind,
      category: str(r.category) || undefined,
      hsn_sac: str(r.hsn_sac) || undefined,
      gst_rate_bps: gstRateBps,
      default_rate_paise: sellingPaise,
      purchase_price_paise: purchasePaise,
      notes: str(r.notes) || undefined,
      unit,
      opening_qty_units: openingQty,
      opening_cost_paise: openingCostPaise,
    });
  });

  return { records, errors };
}

// ── Purchase bills → POST /api/purchase-bills/ ──────────────────────────────

export interface BuiltBillLine {
  description: string;
  hsn_sac?: string;
  quantity: number;
  rate_paise: number;
  // PurchaseBillLineIn (apps/api/models/invoices.py) declares gst_rate_percent,
  // not gst_rate_bps — the latter used to be silently dropped by Pydantic,
  // defaulting every imported line to 18% GST (Beta-readiness Part 4).
  gst_rate_percent: number;
  unit?: string;
  // Links this line to a Product/Service catalogue item so a RECEIVED bill
  // actually restocks inventory — services/inventory_service.py's
  // apply_purchase_to_inventory only moves stock for lines carrying this
  // (see PurchaseBillLineIn.service_catalogue_id). Mirrors
  // lib/invoices/importMapping.ts's BuiltLine.service_catalogue_id. REQUIRED:
  // the server refuses a bill line with no catalogue item, so a mapper edit that
  // let an unlinked line through would be a type error here and not a row that
  // fails at POST in the final report.
  service_catalogue_id: string;
  /** Whether the GST on the line is claimed, and the clause where it is not. */
  itc_eligible: boolean;
  blocked_credit_reason?: string;
}

export interface BuiltBill {
  client_id: string;
  vendor_id: string;
  bill_date: string;
  /** The day on the supplier's invoice, where the bill is booked on a later one (POST-A-964). */
  supplier_invoice_date?: string | null;
  due_date?: string;
  bill_no?: string;
  /** The tax and the total the supplier's own bill carries, where the file has them (POST-A-949). The server judges the difference. */
  printed?: Partial<Record<PrintedKey, number>>;
  lines: BuiltBillLine[];
  ref: string;
}

/** The subset of ServiceCatalogueItem this mapper needs to pre-fill a line.
 * Mirrors lib/invoices/importMapping.ts's own ServiceRef, but prefills rate
 * from purchase_price_paise (not the selling default_rate_paise) — these
 * are PURCHASE lines. */
export interface PurchaseServiceRef {
  id: string;
  name: string;
  description?: string | null;
  hsn_sac?: string | null;
  gst_rate_bps?: number | null;
  purchase_price_paise?: number | null;
  unit?: string | null;
}

type PrintedKey = "cgst_paise" | "sgst_paise" | "igst_paise" | "cess_paise" | "total_paise";

/** The five figures as printed on the supplier's bill: the column, and what the API calls it. */
const PRINTED_COLUMNS: [string, string, PrintedKey][] = [
  ["bill_cgst", "CGST on the bill (₹)", "cgst_paise"], ["bill_sgst", "SGST on the bill (₹)", "sgst_paise"], ["bill_igst", "IGST on the bill (₹)", "igst_paise"],
  ["bill_cess", "Cess on the bill (₹)", "cess_paise"], ["bill_total", "Total on the bill (₹)", "total_paise"],
];

/** Put what this row says is printed on the bill onto the bill, or say why not. The figures are the whole bill's, so one row is enough and two may not differ. */
function takePrinted(bill: BuiltBill, r: Record<string, string>): string | null {
  for (const [column, label, key] of PRINTED_COLUMNS) {
    if (!str(r[column])) continue;
    const paise = toPaise(r[column]);
    if (!Number.isFinite(paise)) return `${column} "${str(r[column])}" is not an amount`;
    const said = bill.printed?.[key];
    if (said !== undefined && said !== paise) return `${label} is given twice for bill "${bill.ref}" with two different figures. It is the whole bill's, so give it once`;
    bill.printed = { ...bill.printed, [key]: paise };
  }
  return null;
}

/** Whether the GST on a purchase is claimed is the CA's answer, and a file that did not say it was taken as "yes" on every line: a blocked credit was claimed
 *  (POST-A-998). Asked of a line that bears GST; on one that bears none no answer changes anything. */
const INPUT_CREDIT_COLUMNS: ImportColumn[] = [
  { key: "input_credit", label: "Input Credit", required: false, hint: "yes if the GST on this line is claimed as input credit, no if it is blocked. Needed on every line that bears GST" },
  { key: "blocked_credit_reason", label: "Why Blocked", required: false, hint: "Needed where Input Credit is no: the clause of section 17(5), e.g. 17(5)(a) motor car" },
];
function readInputCredit(r: Record<string, string>, gstBps: number): { said: { itc_eligible: boolean; blocked_credit_reason?: string } | null; problem: string | null } {
  const word = str(r.input_credit).toLowerCase();
  const why = str(r.blocked_credit_reason);
  if (!word && gstBps === 0) return { said: { itc_eligible: true }, problem: null };
  if (["yes", "y", "true", "1"].includes(word)) return { said: { itc_eligible: true }, problem: null };
  if (["no", "n", "false", "0"].includes(word)) {
    return why ? { said: { itc_eligible: false, blocked_credit_reason: why }, problem: null } : { said: null, problem: "give the reason the credit is blocked in Why Blocked" };
  }
  return { said: null, problem: word ? `input_credit must be yes or no (not "${str(r.input_credit)}")` : "say in Input Credit whether the GST on this line is claimed: yes or no" };
}

export const PURCHASE_BILL_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "vendor", label: "Vendor", required: true, hint: "Existing vendor name (must already exist for this client)" },
  { key: "bill_no", label: "Bill No", required: false, hint: "Vendor's bill number (also groups multiple line rows into one bill)" },
  { key: "bill_date", label: "Bill Date", required: true, hint: "YYYY-MM-DD" },
  { key: "due_date", label: "Due Date", required: false, hint: "YYYY-MM-DD (optional)" },
  { key: "booked_on", label: "Date in our books", required: false,
    hint: "YYYY-MM-DD (optional), only for a bill that came after its month's GSTR-3B was filed: a later day, in the month you are booking it" },
  { key: "product_service", label: "Product/Service", required: true, hint: "REQUIRED on every line — existing catalogue item name (the server rejects a line with no catalogue item); links this line so a received bill restocks inventory, and pre-fills HSN/rate/GST/unit" },
  { key: "description", label: "Description", required: false, hint: "Required unless the Product/Service has its own description" },
  { key: "hsn_sac", label: "HSN/SAC", required: false, hint: "HSN or SAC code (optional; overrides the Product/Service's own)" },
  { key: "quantity", label: "Quantity", required: true, hint: "e.g. 1" },
  { key: "rate", label: "Rate (₹)", required: false, hint: "Per-unit rate in rupees — required unless the Product/Service has a purchase price" },
  { key: "gst_rate", label: "GST %", required: false, hint: "e.g. 18 (for 18%) — required unless the Product/Service has a default rate" },
  ...INPUT_CREDIT_COLUMNS,
  ...PRINTED_COLUMNS.map(([key, label]) => ({
    key, label, required: false,
    hint: "As printed on the supplier's bill (optional), for the whole bill, on any one of its rows. A difference of under a rupee is recorded as printed; a rupee or more is refused",
  })),
];

// product_service is REQUIRED here for the reason it is on the credit/debit-note
// importers below: PurchaseBillLineIn makes service_catalogue_id mandatory on
// every line, and a row that names none used to pass the preview and fail at
// POST in the final report. A missing catalogue item is created at the Resolve
// step ("+ Add"), never from a spreadsheet cell (an item needs an HSN, a kind and
// a GST rate that a cell cannot supply).
export function buildPurchaseBills(
  rows: Record<string, string>[],
  clientId: string,
  vendors: NameRef[],
  services: PurchaseServiceRef[] = [],
): { bills: BuiltBill[]; errors: string[] } {
  const byName = new Map(vendors.map((v) => [v.name.trim().toLowerCase(), v.id]));
  const servicesByName = new Map(services.map((s) => [s.name.trim().toLowerCase(), s]));
  const groups = new Map<string, BuiltBill>();
  const errors: string[] = [];

  rows.forEach((r, i) => {
    const rowNo = i + 1;
    const vendorName = str(r.vendor);
    const billDate = str(r.bill_date);
    const dueDate = str(r.due_date);
    const bookedOn = str(r.booked_on);
    const billNo = str(r.bill_no);
    const productName = str(r.product_service);
    const vendorId = byName.get(vendorName.toLowerCase());
    const service = productName ? servicesByName.get(productName.toLowerCase()) : undefined;

    if (!vendorId) { errors.push(`Row ${rowNo}: unknown vendor "${vendorName}" — create the vendor first`); return; }
    if (!DATE_RE.test(billDate)) { errors.push(`Row ${rowNo}: bill_date must be YYYY-MM-DD`); return; }
    if (dueDate && !DATE_RE.test(dueDate)) { errors.push(`Row ${rowNo}: due_date must be YYYY-MM-DD`); return; }
    if (bookedOn && !DATE_RE.test(bookedOn)) { errors.push(`Row ${rowNo}: booked_on must be YYYY-MM-DD`); return; }
    if (!productName) { errors.push(`Row ${rowNo}: product_service is required on every line (Product/Service is mandatory on every bill line)`); return; }
    if (!service) { errors.push(`Row ${rowNo}: unknown product/service "${productName}" — create it first`); return; }

    const description = str(r.description) || (service.description?.trim() ?? "");
    if (!description) { errors.push(`Row ${rowNo}: description is required (or use a Product/Service that has its own description set)`); return; }

    const qty = toQty(r.quantity);
    if (!Number.isFinite(qty) || qty <= 0) { errors.push(`Row ${rowNo}: quantity must be a positive number`); return; }

    const rateRaw = str(r.rate);
    const ratePaise = rateRaw ? toPaise(r.rate) : (service.purchase_price_paise ?? NaN);
    if (!Number.isFinite(ratePaise) || ratePaise < 0) { errors.push(`Row ${rowNo}: rate (₹) must be a non-negative number (or give a Product/Service with a purchase price)`); return; }

    const gstRaw = str(r.gst_rate);
    const gstBps = gstRaw ? toBps(r.gst_rate) : (service.gst_rate_bps ?? NaN);
    const gstProblem = gstRateCellProblem(gstBps, rowNo, gstRaw);
    if (gstProblem) { errors.push(gstProblem); return; }
    const gst = gstBps / 100;

    const credit = readInputCredit(r, gstBps);
    if (!credit.said) { errors.push(`Row ${rowNo}: ${credit.problem}`); return; }

    const ref = billNo || `${vendorName.toLowerCase()}|${billDate}`;
    const line: BuiltBillLine = {
      description,
      hsn_sac: str(r.hsn_sac) || service.hsn_sac?.trim() || undefined,
      quantity: qty,
      rate_paise: ratePaise,
      gst_rate_percent: gst,
      unit: service.unit?.trim() || undefined,
      service_catalogue_id: service.id,
      ...credit.said,
    };

    const existing = groups.get(ref);
    if (existing && existing.vendor_id !== vendorId) {
      errors.push(`Row ${rowNo}: bill_no "${ref}" is used with a different vendor`); return;
    }
    const bill: BuiltBill = existing ?? {
      client_id: clientId,
      vendor_id: vendorId,
      ...datesToSend(billDate, bookedOn, false),
      due_date: dueDate || undefined,
      bill_no: billNo || undefined,
      lines: [],
      ref,
    };
    const printedProblem = takePrinted(bill, r);
    if (printedProblem) { errors.push(`Row ${rowNo}: ${printedProblem}`); return; }
    bill.lines.push(line);
    groups.set(ref, bill);
  });

  return { bills: Array.from(groups.values()), errors };
}

// ── Receipts → POST /api/receipts/ ──────────────────────────────────────────


export interface BuiltReceipt {
  client_id: string;
  customer_id: string;
  receipt_date: string;
  amount_paise: number;
  payment_mode: string;
  reference_no?: string;
}

export const RECEIPT_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "customer", label: "Customer", required: true, hint: "Existing customer name (must already exist for this client)" },
  { key: "receipt_date", label: "Receipt Date", required: true, hint: "YYYY-MM-DD" },
  { key: "amount", label: "Amount (₹)", required: true, hint: "Amount received in rupees" },
  { key: "payment_mode", label: "Payment Mode", required: true, hint: "bank / cash / cheque / upi / neft / rtgs" },
  { key: "reference_no", label: "Reference No", required: false, hint: "UTR / cheque no (optional)" },
];

export function buildReceipts(
  rows: Record<string, string>[],
  clientId: string,
  customers: NameRef[],
): { records: BuiltReceipt[]; errors: string[] } {
  const byName = new Map(customers.map((c) => [c.name.trim().toLowerCase(), c.id]));
  const records: BuiltReceipt[] = [];
  const errors: string[] = [];

  rows.forEach((r, i) => {
    const rowNo = i + 1;
    const customerName = str(r.customer);
    const receiptDate = str(r.receipt_date);
    const customerId = byName.get(customerName.toLowerCase());
    const mode = str(r.payment_mode).toLowerCase();
    const amountPaise = toPaise(r.amount);

    if (!customerId) { errors.push(`Row ${rowNo}: unknown customer "${customerName}" — create the customer first`); return; }
    if (!DATE_RE.test(receiptDate)) { errors.push(`Row ${rowNo}: receipt_date must be YYYY-MM-DD`); return; }
    // GATED ON WHAT WAS ACTUALLY PARSED. This read `Number.isFinite(num(
    // r.amount))` — `parseFloat`, the very parser `toPaise`'s docstring says is
    // not a rupee parser — so "1200abc" passed it at 1200 while `toPaise`
    // returned NaN, and `NaN <= 0` is FALSE, so the row went through and the
    // receipt was posted with `amount_paise: null`. `num` is deleted with this,
    // its last call site, so it cannot come back.
    if (!Number.isFinite(amountPaise) || amountPaise <= 0) { errors.push(`Row ${rowNo}: amount (₹) must be greater than zero`); return; }
    // `includes` on a readonly tuple narrows its argument to the union, and
    // `mode` is a string off a spreadsheet — the widening is the point of the
    // check, not a type hole to tighten.
    if (!(PAYMENT_MODES as readonly string[]).includes(mode)) { errors.push(`Row ${rowNo}: payment_mode must be one of ${PAYMENT_MODES.join(", ")}`); return; }

    records.push({
      client_id: clientId,
      customer_id: customerId,
      receipt_date: receiptDate,
      amount_paise: amountPaise,
      payment_mode: mode,
      reference_no: str(r.reference_no) || undefined,
    });
  });

  return { records, errors };
}

// ── Payroll employees → POST /api/payroll/employees/import ──────────────────
//
// `buildEmployees` USED TO LIVE HERE and has been deleted rather than left
// beside its replacement. It validated a payroll master IN THE BROWSER — PAN's
// shape under §139A, Aadhaar's truncation to four digits, the default HRA of
// 40% — and the screen then POSTed /employees once per row in a loop.
//
// Three problems, and the third is the one that hurt:
//
//   * business logic in the frontend, which the house rules forbid outright,
//     and which a second client would have to reimplement identically;
//   * one Singapore-to-Mumbai round trip per employee, so a fifty-row file was
//     fifty cross-region round trips;
//   * IT ACCEPTED PART OF A FILE. Rows that validated were written and the rest
//     were listed, so a CA was left with thirty-one of fifty employees and no
//     way to tell which nineteen were missing. Fixing the file and re-importing
//     then created a SECOND copy of the thirty-one, because nothing identified
//     an employee across two imports — and a duplicated employee is paid twice,
//     filed twice on the ECR under one UAN, and issued two Form 16s.
//
// `domain/payroll/employee_import.py` now owns all of it: the whole file is
// validated, the whole file is refused, and migration 333's `employee_code`
// makes a re-import UPDATE rather than duplicate.
//
// What stays here is the COLUMN LIST, because it is presentation — the headers
// CsvImportModal maps a spreadsheet onto. It mirrors the server's COLUMNS and
// the server is the authority; a column added here and not there is simply
// ignored, which is the safe direction.

/** What an update from a re-import did and did not change, said beside the count (POST-A-472): the server's rule, worded once. */
export const EMPLOYEE_REIMPORT_NOTE =
  "An updated employee keeps what is on file for every column the file leaves out and for a blank cell, except a blank designation, department or bank name, which is cleared.";

export const EMPLOYEE_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "employee_code", label: "Employee Code", required: false, hint: "Your own code, e.g. EMP001 — re-importing a row with the same code UPDATES that employee instead of adding a second one. On an update a column the file leaves out, or a blank cell, keeps what is on file; a blank designation, department or bank name clears it, and a blank PAN, UAN, ESIC number, bank account or IFSC over one on file refuses the file" },
  { key: "name", label: "Name", required: true, hint: "Employee full name" },
  { key: "pan", label: "PAN", required: false, hint: "10-char PAN (optional)" },
  { key: "date_of_birth", label: "Date of Birth", required: false, hint: "YYYY-MM-DD or DD/MM/YYYY — decides the old-regime slab at 60 and 80" },
  { key: "gender", label: "Gender", required: false, hint: "male / female / other (Maharashtra PT exemption)" },
  { key: "designation", label: "Designation", required: false, hint: "e.g. Manager (optional)" },
  { key: "department", label: "Department", required: false, hint: "e.g. Accounts (optional)" },
  { key: "cost_centre", label: "Cost Centre", required: false, hint: "The code or name of one of the client's cost centres; this person's pay is then shown under it (optional)" },
  { key: "joining_date", label: "Joining Date", required: false, hint: "YYYY-MM-DD or DD/MM/YYYY" },
  { key: "basic", label: "Basic Salary (₹/month)", required: true, hint: "Monthly basic in rupees, e.g. 25000" },
  { key: "hra_percent", label: "HRA %", required: false, hint: "Must be given for a new employee: house rent allowance as a percentage of basic pay, 0 for none" },
  { key: "da_percent", label: "DA %", required: false, hint: "Must be given for a new employee: dearness allowance as a percentage of basic pay, 0 for none" },
  { key: "other_allowances", label: "Other Allowances (₹)", required: false, hint: "Monthly, in rupees" },
  { key: "lta", label: "LTA (₹)", required: false, hint: "Monthly, in rupees" },
  { key: "medical", label: "Medical (₹)", required: false, hint: "Monthly, in rupees" },
  { key: "special_allowance", label: "Special Allowance (₹)", required: false, hint: "Monthly, in rupees" },
  { key: "uan", label: "UAN", required: false, hint: "12 digits — the ECR rejects anything else" },
  { key: "esi_number", label: "ESIC IP Number", required: false, hint: "The employee's ESIC insurance number" },
  { key: "aadhaar", label: "Aadhaar", required: false, hint: "12-digit Aadhaar (optional) — only the last 4 digits are stored" },
  { key: "pf_applicable", label: "PF Applicable", required: false, hint: "yes / no. Must be given for a new employee" },
  { key: "esi_applicable", label: "ESI Applicable", required: false, hint: "yes / no. Must be given for a new employee" },
  { key: "pt_applicable", label: "PT Applicable", required: false, hint: "yes / no — no only for somebody the State's professional tax Act leaves out. Blank for a new employee means yes, where the PT State is given" },
  { key: "pt_state", label: "PT State", required: false, hint: "The State they work in, for every employee: its name or two-letter code, e.g. Gujarat or GJ. Professional tax and the Labour Welfare Fund both go by it, and a payroll run names anybody without one" },
  { key: "works_in_greater_chennai", label: "Works In Greater Chennai", required: false, hint: "yes / no, for an employee in Tamil Nadu (TN) — yes if the place of work is inside the Greater Chennai Corporation's limits" },
  { key: "pt_half_yearly_income", label: "Average Half-Yearly Income (₹)", required: false, hint: "Greater Chennai only: last financial year's pay without bonus or gratuity, divided by two. Leave blank where last year's payslips are all here" },
  { key: "pt_half_yearly_income_year", label: "Year Of That Income", required: false, hint: "The financial year that income is of, e.g. 2025-26" },
  { key: "eps_eligible", label: "Pension Scheme Member", required: false, hint: "yes / no. Must be given for a new employee in the provident fund: no only where the Employees' Pension Scheme, 2026 does not reach them: wages above the wage ceiling on the day they joined the provident fund and still above it on 17-09-2026 (G.S.R. 847(E) brings in anyone whose wages that day were at or below it). It decides whether 8.33% is diverted to the pension fund on the ECR" },
  { key: "gratuity_act_covered", label: "Gratuity Applies", required: false, hint: "yes / no, or blank for not recorded — gratuity under section 53 of the Code on Social Security, 2020 (the repealed Payment of Gratuity Act, 1972 tested headcount: §1(3)). It decides which limb of IT Act §10(10) exempts a leaver's gratuity" },
  { key: "person_with_disability", label: "Person With A Disability", required: false, hint: "yes / no, or blank for not recorded — yes asks the ESI wage limit of Rs 25,000 a month of this employee, not Rs 21,000" },
  { key: "bank_account_no", label: "Bank Account No", required: false, hint: "For the salary advice" },
  { key: "bank_ifsc", label: "Bank IFSC", required: false, hint: "e.g. HDFC0001234" },
  { key: "bank_name", label: "Bank Name", required: false },
];

// ── Payroll opening positions (POST-A-082, part 2) ───────────────────────────
// The columns of the opening-position spreadsheet, mirroring
// `domain/payroll/opening_position_import.COLUMNS` (the authority, held equal by
// tests/test_a_spreadsheet_of_payroll_opening_positions_is_read_whole.py). Every
// decision about a cell is the server's; this list is only what the import
// dialog maps a file onto and writes as its template.
//
// NONE OF THESE IS `required` HERE, though the server requires every column but two: the shared import dialog DROPS a row with a blank
// required cell before sending anything ("will be skipped"), which made a file with one blank cell record every other row and none for that
// employee, with the server's row numbers shifted. The server refuses a blank (naming the column and the row) and the whole file with it, so
// the dialog sends every row and the server decides (found by the independent review).
export const OPENING_POSITION_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "employee_code", label: "Employee Code", required: false, hint: "The code on the People tab; an employee with no code is recorded on the form" },
  { key: "first_month_here", label: "First Month Here", required: false, hint: "YYYY-MM, the first month this product runs the payroll" },
  { key: "months_paid", label: "Months Already Paid", required: false, hint: "Whole months of this financial year paid before it" },
  { key: "gross", label: "Gross Paid So Far (₹)", required: false, hint: "Write 0 for nothing: a blank is not entered and refuses the file" },
  { key: "tds", label: "Tax Withheld (₹)", required: false, hint: "s.192, so far this year; 0 for nothing" },
  { key: "pf_employee", label: "PF Employee (₹)", required: false, hint: "0 for nothing" },
  { key: "pf_employer", label: "PF Employer (₹)", required: false, hint: "0 for nothing" },
  { key: "esi_employee", label: "ESI Employee (₹)", required: false, hint: "0 for nothing" },
  { key: "esi_employer", label: "ESI Employer (₹)", required: false, hint: "0 for nothing" },
  { key: "pt", label: "Professional Tax (₹)", required: false, hint: "0 for nothing" },
  { key: "esi_contributed_earlier_in_period", label: "ESI Earlier In Period", required: false, hint: "yes / no, or blank for not known (not read as no)" },
  { key: "source_note", label: "Where The Figures Came From", required: false, hint: "e.g. the old system's payroll register and its date" },
];

// ── Credit & Debit Notes ─────────────────────────────────────────────────────
// Four entities, one shared row-parsing core per side (sales / purchase) since
// within a side the party type, linked document and service pricing field are
// identical — only the note direction (credit vs debit) and target endpoint differ:
//   Sales Credit Note   → POST /api/credit-notes/            (decrease AR)
//   Sales Debit Note    → POST /api/sales-debit-notes/       (increase AR)
//   Purchase Debit Note → POST /api/debit-notes/             (decrease AP)
//   Purchase Credit Note→ POST /api/purchase-credit-notes/   (increase AP)
//
// All four share InvoiceLineIn (apps/api/models/invoices.py), whose
// model_validator makes service_catalogue_id MANDATORY on every line ("Product/
// Service is required on every line item"). buildSalesInvoices and
// buildPurchaseBills above ask for it on the same terms (PRE-A-011: they used
// to treat product_service as an optional pre-fill and let a row through that
// the server then refused), so all six line importers now say the same thing:
// product_service is a REQUIRED column.
//
// is_interstate: the document a note corrects answers it, whatever the column says (CGST Act section 34). A note that names none takes the column where it says
// yes or no, and where it is blank nothing is sent: the server works it out from the two States on record, and refuses a note with tax on it where one is missing
// (`services/tax_heads_service`, POST-A-998).

/** Yes or no where the cell says one, undefined where it is blank, and a refusal where it says something else: a word nobody can read is not a "no" (POST-A-998). */
function toInterstate(v: string | undefined, rowNo: number): { value: boolean | undefined; problem: string | null } {
  const s = str(v).toLowerCase();
  if (!s) return { value: undefined, problem: null };
  if (["yes", "y", "true", "1", "t"].includes(s)) return { value: true, problem: null };
  if (["no", "n", "false", "0", "f"].includes(s)) return { value: false, problem: null };
  return { value: undefined, problem: `Row ${rowNo}: is_interstate must be yes or no, or blank for the two States to say` };
}

/**
 * The answer to "did the goods come back?" in an import cell (POST-A-378): yes / y / true / 1 is yes, no / n / false / 0 is no, blank is NOT STATED, and anything else is refused.
 * A word nobody can read is not a no: "no goods returned" tells the server to leave stock alone, so a
 * cell that could not be read must not become one. The server decides what each answer does (`domain/inventory/note_goods`); this only carries it.
 */
function toGoodsAnswer(v: string | undefined): { value: boolean | undefined; problem: string | null } {
  const s = str(v).toLowerCase();
  if (!s) return { value: undefined, problem: null };
  if (["yes", "y", "true", "1"].includes(s)) return { value: true, problem: null };
  if (["no", "n", "false", "0"].includes(s)) return { value: false, problem: null };
  return { value: undefined, problem: `goods_returned must be yes or no, or blank if it is not known yet (not "${str(v)}")` };
}

/** The column the two imports whose notes can move stock carry, worded for each: a sales credit note's goods come back into stock, a purchase debit note's go back to the supplier. */
function goodsReturnedColumn(kind: "credit_note" | "debit_note"): ImportColumn {
  const question = kind === "credit_note" ? "did the goods on this note physically come back?" : "did the goods on this note physically go back to the supplier?";
  return {
    key: "goods_returned",
    label: "Goods Returned",
    required: false,
    hint: `yes/no — ${question} A note that names goods cannot be issued until it says; leave blank if you do not know yet. All rows of one note must agree (two notes against one document need a Note Reference each).`,
  };
}

/** An existing Sales Invoice or Purchase Bill this note may link to. */
export interface OriginalDocRef {
  id: string;
  no: string;           // invoice_no or bill_no
  partyId: string;       // customer_id or vendor_id
  isInterstate: boolean;
  /** The currency it is billed in; absent is rupees. */
  currency?: string | null;
}

/** A note is in its document's currency (POST-A-585) and a file's rates are read as rupees, so a row against a document in another currency is refused in words. */
const billedAbroad = (doc: OriginalDocRef, what: "invoice" | "bill", rowNo: number): string | null =>
  !doc.currency || doc.currency === "INR" ? null
    : `Row ${rowNo}: ${what} "${doc.no}" is billed in ${doc.currency}, and the rates in this file are read as rupees. Type its note on the screen instead.`;

/** Same shape as ServiceRef (lib/invoices/importMapping.ts) — duplicated
 * locally (5 fields) rather than importing across modules, matching how
 * PurchaseServiceRef above already stands alone in this file. */
export interface SalesServiceRef {
  id: string;
  name: string;
  description?: string | null;
  hsn_sac?: string | null;
  gst_rate_bps?: number | null;
  default_rate_paise?: number | null;
  unit?: string | null;
}

export interface BuiltNoteLine {
  description: string;
  hsn_sac?: string;
  quantity: number;
  rate_paise: number;
  gst_rate_percent: number;
  unit?: string;
  service_catalogue_id: string;
}
/** A purchase note's line says whether the credit it moves was claimed. */
export type BuiltPurchaseNoteLine = BuiltNoteLine & { itc_eligible: boolean; blocked_credit_reason?: string };

interface NoteGroup<L extends BuiltNoteLine = BuiltNoteLine> {
  partyId: string;
  docId?: string;
  noteDate: string;
  reason?: string;
  /** The document's own, or what the file said; undefined leaves it to the two States. */
  isInterstate?: boolean;
  isReverseCharge: boolean;
  /** The answer to "did the goods come back?", when the file stated it (POST-A-378); undefined is not stated. */
  goodsReturned?: boolean;
  lines: L[];
}

/** Shared line/grouping parser for both Sales Credit Notes and Sales Debit
 * Notes — identical row shape (customer, optional linked sales invoice,
 * product_service-driven lines), differing only in the date column's label
 * and which endpoint the caller eventually posts to. */
function parseSalesNoteRows(
  rows: Record<string, string>[],
  dateColumnKey: string,
  customers: NameRef[],
  invoices: OriginalDocRef[],
  services: SalesServiceRef[],
  readsGoodsAnswer: boolean,
): { groups: Map<string, NoteGroup>; errors: string[] } {
  const customersByName = new Map(customers.map((c) => [c.name.trim().toLowerCase(), c.id]));
  const invoicesByNo = new Map(invoices.map((d) => [d.no.trim().toLowerCase(), d]));
  const servicesByName = new Map(services.map((s) => [s.name.trim().toLowerCase(), s]));
  const groups = new Map<string, NoteGroup>();
  const errors: string[] = [];

  rows.forEach((r, i) => {
    const rowNo = i + 1;
    const customerName = str(r.customer);
    const invoiceNo = str(r.invoice_no);
    const noteRef = str(r.note_ref);
    const noteDate = str(r[dateColumnKey]);
    const interstate = toInterstate(r.is_interstate, rowNo);
    if (interstate.problem) { errors.push(interstate.problem); return; }
    const explicitInterstate = interstate.value;
    // Read, and refused when unreadable, only by the two imports that OFFER the column (a file for another note kind that happens to carry a column of that name is not judged by it).
    const goods = readsGoodsAnswer ? toGoodsAnswer(r.goods_returned) : { value: undefined, problem: null };
    const productName = str(r.product_service);
    const service = productName ? servicesByName.get(productName.toLowerCase()) : undefined;

    let customerId = customersByName.get(customerName.toLowerCase());
    let docId: string | undefined;
    // A cell left blank says nothing: the server asks the invoice or the two States (services/tax_heads_service), and a blank was read as "no" until POST-A-998.
    let isInterstate = explicitInterstate;

    if (invoiceNo) {
      const doc = invoicesByNo.get(invoiceNo.toLowerCase());
      if (!doc) { errors.push(`Row ${rowNo}: unknown invoice_no "${invoiceNo}" — it must already exist for this client`); return; }
      const abroad = billedAbroad(doc, "invoice", rowNo);
      if (abroad) { errors.push(abroad); return; }
      docId = doc.id;
      isInterstate = doc.isInterstate;
      if (customerName && customerId && customerId !== doc.partyId) {
        errors.push(`Row ${rowNo}: customer "${customerName}" does not match the customer on invoice "${invoiceNo}"`); return;
      }
      customerId = doc.partyId;
    }

    if (!customerId) { errors.push(`Row ${rowNo}: unknown customer "${customerName}" — create the customer first, or link a valid invoice_no`); return; }
    if (goods.problem) { errors.push(`Row ${rowNo}: ${goods.problem}`); return; }
    if (!DATE_RE.test(noteDate)) { errors.push(`Row ${rowNo}: ${dateColumnKey} must be YYYY-MM-DD`); return; }
    if (!productName) { errors.push(`Row ${rowNo}: product_service is required on every line (Product/Service is mandatory on every credit/debit note line)`); return; }
    if (!service) { errors.push(`Row ${rowNo}: unknown product/service "${productName}" — create it first`); return; }

    const description = str(r.description) || (service.description?.trim() ?? "");
    if (!description) { errors.push(`Row ${rowNo}: description is required (or use a Product/Service that has its own description set)`); return; }

    const qty = toQty(r.quantity);
    if (!Number.isFinite(qty) || qty <= 0) { errors.push(`Row ${rowNo}: quantity must be a positive number`); return; }

    const rateRaw = str(r.rate);
    const ratePaise = rateRaw ? toPaise(r.rate) : (service.default_rate_paise ?? NaN);
    if (!Number.isFinite(ratePaise) || ratePaise < 0) { errors.push(`Row ${rowNo}: rate (₹) must be a non-negative number (or use a Product/Service with a default price)`); return; }

    const gstRaw = str(r.gst_rate);
    const gstBps = gstRaw ? toBps(r.gst_rate) : (service.gst_rate_bps ?? NaN);
    const gstProblem = gstRateCellProblem(gstBps, rowNo, gstRaw);
    if (gstProblem) { errors.push(gstProblem); return; }
    const gst = gstBps / 100;

    const line: BuiltNoteLine = {
      description,
      hsn_sac: str(r.hsn_sac) || service.hsn_sac?.trim() || undefined,
      quantity: qty,
      rate_paise: ratePaise,
      gst_rate_percent: gst,
      unit: service.unit?.trim() || undefined,
      service_catalogue_id: service.id,
    };

    const key = noteRef || invoiceNo || `${customerName.toLowerCase()}|${noteDate}`;
    const existing = groups.get(key);
    if (existing) {
      if (existing.partyId !== customerId) { errors.push(`Row ${rowNo}: rows grouped under "${key}" reference different customers`); return; }
      if (existing.noteDate !== noteDate) { errors.push(`Row ${rowNo}: rows grouped under "${key}" have different ${dateColumnKey} values`); return; }
      if (goods.value !== undefined) {
        if (existing.goodsReturned !== undefined && existing.goodsReturned !== goods.value) { errors.push(`Row ${rowNo}: rows grouped under "${key}" disagree on goods_returned (if they are two separate notes, give each its own Note Reference)`); return; }
        existing.goodsReturned = goods.value;
      }
      existing.lines.push(line);
    } else {
      groups.set(key, { partyId: customerId, docId, noteDate, reason: str(r.reason) || undefined, isInterstate, isReverseCharge: false, goodsReturned: goods.value, lines: [line] });
    }
  });

  return { groups, errors };
}

const NOTE_LINE_COLUMNS: ImportColumn[] = [
  { key: "product_service", label: "Product/Service", required: true, hint: "Existing catalogue item name — REQUIRED on every credit/debit note line" },
  { key: "description", label: "Description", required: false, hint: "Overrides the Product/Service's own description (optional)" },
  { key: "hsn_sac", label: "HSN/SAC", required: false, hint: "Overrides the Product/Service's own HSN/SAC (optional)" },
  { key: "quantity", label: "Quantity", required: true, hint: "e.g. 1" },
  { key: "rate", label: "Rate (₹)", required: false, hint: "Per-unit rate — required unless the Product/Service has a default price" },
  { key: "gst_rate", label: "GST %", required: false, hint: "e.g. 18 — required unless the Product/Service has a default rate" },
];

// ── Sales Credit Notes → POST /api/credit-notes/ ────────────────────────────

export interface BuiltSalesCreditNote {
  client_id: string;
  customer_id: string;
  credit_note_date: string;
  sales_invoice_id?: string;
  reason?: string;
  is_interstate?: boolean;
  /** Did the goods come back (POST-A-378)? Present only when the file said; the server refuses to issue a note that names goods and has not. */
  goods_returned?: boolean;
  lines: BuiltNoteLine[];
}

export const SALES_CREDIT_NOTE_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "customer", label: "Customer", required: true, hint: "Existing customer name (must already exist for this client)" },
  { key: "invoice_no", label: "Invoice No", required: false, hint: "Existing Sales Invoice number to credit against (optional, recommended). Also groups multiple line rows into one note." },
  { key: "credit_note_date", label: "Credit Note Date", required: true, hint: "YYYY-MM-DD" },
  { key: "reason", label: "Reason", required: false, hint: "Free text, e.g. Sales return (optional)" },
  { key: "is_interstate", label: "Interstate", required: false, hint: "yes/no — only used when Invoice No is blank; a note linked to an invoice always inherits that invoice's own treatment" },
  goodsReturnedColumn("credit_note"),
  { key: "note_ref", label: "Note Reference", required: false, hint: "Your own reference to group multiple lines into one note when Invoice No isn't enough (e.g. two separate notes against the same invoice) — not stored, grouping only" },
  ...NOTE_LINE_COLUMNS,
];

export function buildSalesCreditNotes(
  rows: Record<string, string>[],
  clientId: string,
  customers: NameRef[],
  invoices: OriginalDocRef[],
  services: SalesServiceRef[] = [],
): { notes: BuiltSalesCreditNote[]; errors: string[] } {
  const { groups, errors } = parseSalesNoteRows(rows, "credit_note_date", customers, invoices, services, true);
  const notes = Array.from(groups.values()).map((g) => ({
    client_id: clientId,
    customer_id: g.partyId,
    credit_note_date: g.noteDate,
    sales_invoice_id: g.docId,
    reason: g.reason,
    is_interstate: g.isInterstate,
    ...(g.goodsReturned === undefined ? {} : { goods_returned: g.goodsReturned }),
    lines: g.lines,
  }));
  return { notes, errors };
}

// ── Sales Debit Notes → POST /api/sales-debit-notes/ ────────────────────────

export interface BuiltSalesDebitNote {
  client_id: string;
  customer_id: string;
  debit_note_date: string;
  sales_invoice_id?: string;
  reason?: string;
  is_interstate?: boolean;
  lines: BuiltNoteLine[];
}

export const SALES_DEBIT_NOTE_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "customer", label: "Customer", required: true, hint: "Existing customer name (must already exist for this client)" },
  { key: "invoice_no", label: "Invoice No", required: false, hint: "Existing Sales Invoice number to debit against (optional, recommended). Also groups multiple line rows into one note." },
  { key: "debit_note_date", label: "Debit Note Date", required: true, hint: "YYYY-MM-DD" },
  { key: "reason", label: "Reason", required: false, hint: "Free text, e.g. Undercharge correction (optional)" },
  { key: "is_interstate", label: "Interstate", required: false, hint: "yes/no — used when Invoice No is blank; when Invoice No is given, this mapper still derives it from that invoice" },
  { key: "note_ref", label: "Note Reference", required: false, hint: "Your own reference to group multiple lines into one note when Invoice No isn't enough — not stored, grouping only" },
  ...NOTE_LINE_COLUMNS,
];

export function buildSalesDebitNotes(
  rows: Record<string, string>[],
  clientId: string,
  customers: NameRef[],
  invoices: OriginalDocRef[],
  services: SalesServiceRef[] = [],
): { notes: BuiltSalesDebitNote[]; errors: string[] } {
  const { groups, errors } = parseSalesNoteRows(rows, "debit_note_date", customers, invoices, services, false);
  const notes = Array.from(groups.values()).map((g) => ({
    client_id: clientId,
    customer_id: g.partyId,
    debit_note_date: g.noteDate,
    sales_invoice_id: g.docId,
    reason: g.reason,
    is_interstate: g.isInterstate,
    lines: g.lines,
  }));
  return { notes, errors };
}

/** Shared line/grouping parser for both Purchase Debit Notes and Purchase
 * Credit Notes — identical row shape (vendor, optional linked purchase bill,
 * product_service-driven lines, is_reverse_charge), mirroring
 * parseSalesNoteRows above. */
function parsePurchaseNoteRows(
  rows: Record<string, string>[],
  dateColumnKey: string,
  vendors: NameRef[],
  bills: OriginalDocRef[],
  services: PurchaseServiceRef[],
  readsGoodsAnswer: boolean,
): { groups: Map<string, NoteGroup<BuiltPurchaseNoteLine>>; errors: string[] } {
  const vendorsByName = new Map(vendors.map((v) => [v.name.trim().toLowerCase(), v.id]));
  const billsByNo = new Map(bills.map((d) => [d.no.trim().toLowerCase(), d]));
  const servicesByName = new Map(services.map((s) => [s.name.trim().toLowerCase(), s]));
  const groups = new Map<string, NoteGroup<BuiltPurchaseNoteLine>>();
  const errors: string[] = [];

  rows.forEach((r, i) => {
    const rowNo = i + 1;
    const vendorName = str(r.vendor);
    const billNo = str(r.bill_no);
    const noteRef = str(r.note_ref);
    const noteDate = str(r[dateColumnKey]);
    const interstate = toInterstate(r.is_interstate, rowNo);
    if (interstate.problem) { errors.push(interstate.problem); return; }
    const explicitInterstate = interstate.value;
    const isReverseCharge = toBool(r.is_reverse_charge, false);
    // Read, and refused when unreadable, only by the two imports that OFFER the column (a file for another note kind that happens to carry a column of that name is not judged by it).
    const goods = readsGoodsAnswer ? toGoodsAnswer(r.goods_returned) : { value: undefined, problem: null };
    const productName = str(r.product_service);
    const service = productName ? servicesByName.get(productName.toLowerCase()) : undefined;

    let vendorId = vendorsByName.get(vendorName.toLowerCase());
    let docId: string | undefined;
    // A cell left blank says nothing: the server asks the invoice or the two States (services/tax_heads_service), and a blank was read as "no" until POST-A-998.
    let isInterstate = explicitInterstate;

    if (billNo) {
      const doc = billsByNo.get(billNo.toLowerCase());
      if (!doc) { errors.push(`Row ${rowNo}: unknown bill_no "${billNo}" — it must already exist for this client`); return; }
      const abroad = billedAbroad(doc, "bill", rowNo);
      if (abroad) { errors.push(abroad); return; }
      docId = doc.id;
      isInterstate = doc.isInterstate;
      if (vendorName && vendorId && vendorId !== doc.partyId) {
        errors.push(`Row ${rowNo}: vendor "${vendorName}" does not match the vendor on bill "${billNo}"`); return;
      }
      vendorId = doc.partyId;
    }

    if (!vendorId) { errors.push(`Row ${rowNo}: unknown vendor "${vendorName}" — create the vendor first, or link a valid bill_no`); return; }
    if (goods.problem) { errors.push(`Row ${rowNo}: ${goods.problem}`); return; }
    if (!DATE_RE.test(noteDate)) { errors.push(`Row ${rowNo}: ${dateColumnKey} must be YYYY-MM-DD`); return; }
    if (!productName) { errors.push(`Row ${rowNo}: product_service is required on every line (Product/Service is mandatory on every credit/debit note line)`); return; }
    if (!service) { errors.push(`Row ${rowNo}: unknown product/service "${productName}" — create it first`); return; }

    const description = str(r.description) || (service.description?.trim() ?? "");
    if (!description) { errors.push(`Row ${rowNo}: description is required (or use a Product/Service that has its own description set)`); return; }

    const qty = toQty(r.quantity);
    if (!Number.isFinite(qty) || qty <= 0) { errors.push(`Row ${rowNo}: quantity must be a positive number`); return; }

    const rateRaw = str(r.rate);
    const ratePaise = rateRaw ? toPaise(r.rate) : (service.purchase_price_paise ?? NaN);
    if (!Number.isFinite(ratePaise) || ratePaise < 0) { errors.push(`Row ${rowNo}: rate (₹) must be a non-negative number (or use a Product/Service with a purchase price)`); return; }

    const gstRaw = str(r.gst_rate);
    const gstBps = gstRaw ? toBps(r.gst_rate) : (service.gst_rate_bps ?? NaN);
    const gstProblem = gstRateCellProblem(gstBps, rowNo, gstRaw);
    if (gstProblem) { errors.push(gstProblem); return; }
    const gst = gstBps / 100;

    const credit = readInputCredit(r, gstBps);
    if (!credit.said) { errors.push(`Row ${rowNo}: ${credit.problem}`); return; }

    const line: BuiltPurchaseNoteLine = {
      description,
      hsn_sac: str(r.hsn_sac) || service.hsn_sac?.trim() || undefined,
      quantity: qty,
      rate_paise: ratePaise,
      gst_rate_percent: gst,
      unit: service.unit?.trim() || undefined,
      service_catalogue_id: service.id,
      ...credit.said,
    };

    const key = noteRef || billNo || `${vendorName.toLowerCase()}|${noteDate}`;
    const existing = groups.get(key);
    if (existing) {
      if (existing.partyId !== vendorId) { errors.push(`Row ${rowNo}: rows grouped under "${key}" reference different vendors`); return; }
      if (existing.noteDate !== noteDate) { errors.push(`Row ${rowNo}: rows grouped under "${key}" have different ${dateColumnKey} values`); return; }
      if (goods.value !== undefined) {
        if (existing.goodsReturned !== undefined && existing.goodsReturned !== goods.value) { errors.push(`Row ${rowNo}: rows grouped under "${key}" disagree on goods_returned (if they are two separate notes, give each its own Note Reference)`); return; }
        existing.goodsReturned = goods.value;
      }
      existing.lines.push(line);
    } else {
      groups.set(key, { partyId: vendorId, docId, noteDate, reason: str(r.reason) || undefined, isInterstate, isReverseCharge, goodsReturned: goods.value, lines: [line] });
    }
  });

  return { groups, errors };
}

const REVERSE_CHARGE_COLUMN: ImportColumn = { key: "is_reverse_charge", label: "Reverse Charge", required: false, hint: "yes/no — CGST Act §9(3)/9(4) (defaults to no)" };

// ── Purchase Debit Notes → POST /api/debit-notes/ ───────────────────────────

export interface BuiltPurchaseDebitNote {
  client_id: string;
  vendor_id: string;
  debit_note_date: string;
  purchase_bill_id?: string;
  reason?: string;
  is_interstate?: boolean;
  is_reverse_charge: boolean;
  /** Did the goods go back to the supplier (POST-A-378)? Present only when the file said; the server refuses to issue a note that names goods and has not. */
  goods_returned?: boolean;
  lines: BuiltPurchaseNoteLine[];
}

export const PURCHASE_DEBIT_NOTE_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "vendor", label: "Vendor", required: true, hint: "Existing vendor name (must already exist for this client)" },
  { key: "bill_no", label: "Bill No", required: false, hint: "Existing Purchase Bill number to debit against (optional, recommended). Also groups multiple line rows into one note." },
  { key: "debit_note_date", label: "Debit Note Date", required: true, hint: "YYYY-MM-DD" },
  { key: "reason", label: "Reason", required: false, hint: "Free text, e.g. Purchase return (optional)" },
  { key: "is_interstate", label: "Interstate", required: false, hint: "yes/no — only used when Bill No is blank; a note linked to a bill always inherits that bill's own treatment" },
  REVERSE_CHARGE_COLUMN,
  goodsReturnedColumn("debit_note"),
  { key: "note_ref", label: "Note Reference", required: false, hint: "Your own reference to group multiple lines into one note when Bill No isn't enough — not stored, grouping only" },
  ...NOTE_LINE_COLUMNS,
  ...INPUT_CREDIT_COLUMNS,
];

export function buildPurchaseDebitNotes(
  rows: Record<string, string>[],
  clientId: string,
  vendors: NameRef[],
  bills: OriginalDocRef[],
  services: PurchaseServiceRef[] = [],
): { notes: BuiltPurchaseDebitNote[]; errors: string[] } {
  const { groups, errors } = parsePurchaseNoteRows(rows, "debit_note_date", vendors, bills, services, true);
  const notes = Array.from(groups.values()).map((g) => ({
    client_id: clientId,
    vendor_id: g.partyId,
    debit_note_date: g.noteDate,
    purchase_bill_id: g.docId,
    reason: g.reason,
    is_interstate: g.isInterstate,
    is_reverse_charge: g.isReverseCharge,
    ...(g.goodsReturned === undefined ? {} : { goods_returned: g.goodsReturned }),
    lines: g.lines,
  }));
  return { notes, errors };
}

// ── Purchase Credit Notes → POST /api/purchase-credit-notes/ ───────────────

export interface BuiltPurchaseCreditNote {
  client_id: string;
  vendor_id: string;
  credit_note_date: string;
  purchase_bill_id?: string;
  reason?: string;
  is_interstate?: boolean;
  is_reverse_charge: boolean;
  lines: BuiltPurchaseNoteLine[];
}

export const PURCHASE_CREDIT_NOTE_IMPORT_COLUMNS: ImportColumn[] = [
  { key: "vendor", label: "Vendor", required: true, hint: "Existing vendor name (must already exist for this client)" },
  { key: "bill_no", label: "Bill No", required: false, hint: "Existing Purchase Bill number to credit against (optional, recommended). Also groups multiple line rows into one note." },
  { key: "credit_note_date", label: "Credit Note Date", required: true, hint: "YYYY-MM-DD" },
  { key: "reason", label: "Reason", required: false, hint: "Free text, e.g. Vendor undercharge correction (optional)" },
  { key: "is_interstate", label: "Interstate", required: false, hint: "yes/no — used when Bill No is blank; when Bill No is given, this mapper still derives it from that bill" },
  REVERSE_CHARGE_COLUMN,
  { key: "note_ref", label: "Note Reference", required: false, hint: "Your own reference to group multiple lines into one note when Bill No isn't enough — not stored, grouping only" },
  ...NOTE_LINE_COLUMNS,
  ...INPUT_CREDIT_COLUMNS,
];

export function buildPurchaseCreditNotes(
  rows: Record<string, string>[],
  clientId: string,
  vendors: NameRef[],
  bills: OriginalDocRef[],
  services: PurchaseServiceRef[] = [],
): { notes: BuiltPurchaseCreditNote[]; errors: string[] } {
  const { groups, errors } = parsePurchaseNoteRows(rows, "credit_note_date", vendors, bills, services, false);
  const notes = Array.from(groups.values()).map((g) => ({
    client_id: clientId,
    vendor_id: g.partyId,
    credit_note_date: g.noteDate,
    purchase_bill_id: g.docId,
    reason: g.reason,
    is_interstate: g.isInterstate,
    is_reverse_charge: g.isReverseCharge,
    lines: g.lines,
  }));
  return { notes, errors };
}
