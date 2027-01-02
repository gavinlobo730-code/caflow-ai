/**
 * Product & Service master — pure domain helpers (Batch 6; broadened to
 * goods in the HSN/SAC redesign; made client-owned in migration 182). No
 * framework/browser deps, so this is unit-testable under `node --test` and
 * shared by the picker, the client-workspace management page and the editor
 * integration.
 *
 * A catalogue item is a billing preset for goods OR services (name +
 * default HSN/SAC, GST rate, price). Picking one drops a fully pre-priced
 * invoice line; the values are a starting point the CA can edit, and are
 * copied onto the line (never linked), so a later edit/archive of the
 * preset can't change a past invoice. There is deliberately no
 * stock/quantity/valuation/SKU/barcode/warehouse concept here.
 */
import { paiseFromRupeeInput, bpsFromPercentInput, parseQuantity } from "../money/rupeeInput.ts";
import { formatPaise } from "../money/format.ts";
import { editedText } from "../forms/editedValue.ts";
import type { InvoiceLine } from "../invoices/gst";
import type { PurchaseBillLine } from "../purchases/billEditor";

/** What a catalogue item is: a "good" (stock), a "service", or a "capital_good" (a good bought to keep, never stocked and
 * capitalised in the fixed asset register from its bill; migration 816, POST-A-662). The server's word, stored as is. */
export type CatalogueKind = "good" | "service" | "capital_good";

export interface ServiceCatalogueItem {
  id: string;
  client_id: string;
  name: string;
  description?: string | null;
  kind?: CatalogueKind;
  hsn_sac?: string | null;
  gst_rate_bps?: number | null;
  default_rate_paise: number;
  purchase_price_paise?: number | null;
  unit?: string | null;
  category?: string | null;
  notes?: string | null;
  /** The sales ledger a new sales line for this item starts from; null is the client's Sales ledger (POST-B-177, migration 864). */
  income_account_id?: string | null;
  is_active: boolean;
  use_count?: number | null;
  last_used_at?: string | null;
  /** Opening stock balance (kind='good' only) — seeds the moving-average
   * costing ledger once, on first save. Meaningless for services. */
  opening_qty_units?: number | null;
  opening_cost_paise?: number | null;
  /** The "as of" date the opening balance is struck at — distinct from
   * when the row was created. */
  opening_balance_date?: string | null;
  /** Current stock state (kind='good' only) — cached, server-computed by
   * services/inventory_service.py. Read-only here; never set by this form. */
  stock_qty_units?: number | null;
  avg_cost_paise?: number | null;
  /** A SECOND unit the item may be bought or sold in (migration 409). The
   *  stock ledger is always kept in `unit`; nothing stores a quantity in this
   *  one. Both or neither — the database CHECKs the pair. */
  alternate_unit?: string | null;
  /** How many `unit` make ONE `alternate_unit`. Named for the direction: a
   *  factor applied upside down is a 144x error on a box of twelve that still
   *  looks like a plausible quantity. */
  units_per_alternate?: number | null;
  /** The on-hand quantity at or below which to reorder. null is NOT zero —
   *  zero is a real answer meaning "tell me when it runs out". */
  reorder_level_units?: number | null;
  /** Set by the API when a create collided with an existing active name. */
  duplicate?: boolean;
  /** What the server did NOT do about the opening stock this save asked for (POST-A-092, the single-product half): its own sentence, shown as
   *  written, and null when the opening stock landed. Absent when the save asked nothing of the stock, and on an edit that could not be the one
   *  to record it. */
  opening_stock?: { message: string | null };
}

/** Map a preset to the editor line fields it pre-fills (qty is left to the
 * caller). Description is copied as-is, blank if the preset has none — it
 * never falls back to the Name, so a CA who wants a line description has to
 * set one (on the preset or the line itself) rather than getting a silent
 * Name-as-description they never typed. */
export function serviceToLine(item: ServiceCatalogueItem): Pick<InvoiceLine, "description" | "hsn_sac" | "rate" | "gst_rate" | "unit"> {
  return {
    description: (item.description ?? "").trim(),
    hsn_sac: item.hsn_sac ?? "",
    rate: item.default_rate_paise ? String(item.default_rate_paise / 100) : "",
    gst_rate: item.gst_rate_bps == null ? null : item.gst_rate_bps / 100,
    unit: item.unit ?? "",
  };
}

/** Purchase-side counterpart of `serviceToLine` — uses `purchase_price_paise`,
 * NOT `default_rate_paise` (the SELL price). Shared (sweep-client-purchases-07)
 * so every purchase-side picker prefills the same way instead of drifting: the
 * New Purchase Bill line and the Recurring Bill template line both pick a
 * Product/Service from the same catalogue and must land on the same GST rate,
 * HSN/SAC, unit and rate for it, or the two forms silently disagree about what
 * one catalogue item means. The parameter is a `Pick`, not the full
 * `ServiceCatalogueItem`, because callers load different projections of the
 * row (a purchase-bill draft holds the whole item; a recurring template only
 * ever needs these five fields off it).
 */
export function purchaseServiceToLine(
  item: Pick<ServiceCatalogueItem, "description" | "hsn_sac" | "purchase_price_paise" | "gst_rate_bps" | "unit">,
): Pick<PurchaseBillLine, "description" | "hsn_sac" | "rate" | "gst_rate" | "unit"> {
  return {
    description: (item.description ?? "").trim(),
    hsn_sac: item.hsn_sac ?? "",
    rate: item.purchase_price_paise ? String(item.purchase_price_paise / 100) : "",
    gst_rate: item.gst_rate_bps == null ? null : item.gst_rate_bps / 100,
    unit: item.unit ?? "",
  };
}

/** User-facing label for a catalogue item's kind — "good" (the CGST goods/
 * HSN vs services/SAC distinction used throughout the domain model and the
 * HSN/SAC library) reads as "Product" everywhere a CA sees it, matching the
 * "Product/Service" naming this whole module uses; the stored value stays
 * "good" so it keeps lining up with hsn_type and the backend model. */
export function formatServiceKind(kind?: CatalogueKind | null): string {
  if (kind === "capital_good") return "Capital good";
  return kind === "good" ? "Product" : "Service";
}

/** "18% GST" / "" (unknown rate stays blank — never shown as 0%). */
export function formatServiceRate(bps?: number | null): string {
  if (bps == null) return "";
  const pct = bps / 100;
  return `${Number.isInteger(pct) ? pct : pct.toFixed(2)}% GST`;
}

/** "₹50,000" / "₹123.45" from integer paise (Indian grouping; shows paise only
 * when the amount isn't a whole rupee, so a stored ₹123.45 is never truncated). */
export function formatServicePrice(paise?: number | null): string {
  if (!paise) return "";
  // The one money formatter, so every amount in a column has its paise (POST-A-689: the inventory list showed ₹9, ₹53.10 and
  // ₹7,052 in one column, because this writer dropped the paise only when they were nil).
  return formatPaise(paise);
}

/** The muted secondary line for a picker/list row. */
export function serviceSecondaryLine(item: ServiceCatalogueItem): string {
  return [
    item.hsn_sac ? `SAC ${item.hsn_sac}` : "",
    formatServiceRate(item.gst_rate_bps),
    formatServicePrice(item.default_rate_paise),
  ].filter(Boolean).join(" · ");
}

// ── Management-form validation + payload mapping ──────────────────────────────
export interface ServiceFormInput {
  name: string;
  description: string;
  kind: CatalogueKind | "";   // "" until somebody chooses: its stock, its unit and the lines that name it follow from it
  hsn_sac: string;
  gstRate: number | null;      // percent, e.g. 18; null where the item has no usual rate, and each line that names it then asks
  rate: string;         // selling price, rupees (free text)
  purchasePrice: string; // rupees (free text), optional
  category: string;
  notes: string;
  /** The sales ledger its sales post to, "" for the client's Sales ledger. */
  incomeAccountId: string;
  /** Goods only — ignored (never sent) when kind is "service". */
  unit: string;           // official CBIC UQC code, e.g. "KGS" — "" = unset
  openingQty: string;     // free text, units (e.g. "100")
  openingCost: string;    // free text, rupees — total cost of the opening qty, not per-unit
  /** The day the opening stock was on hand. Asked for with a quantity and a
   * value: nothing fills it in (POST-A-998). */
  openingBalanceDate: string;
  /** Goods only. "" = no alternate unit, which is the state of every item
   *  before migration 409 and the right answer for most items for ever. */
  alternateUnit: string;
  unitsPerAlternate: string;
  reorderLevel: string;
}

export interface ServiceFormValidation {
  errors: { name?: string; kind?: string; rate?: string; gstRate?: string; purchasePrice?: string; openingQty?: string; openingCost?: string; unitsPerAlternate?: string; reorderLevel?: string; openingBalanceDate?: string };
  ok: boolean;
}

/** A typed rupee field on this form → integer paise, or null. Blank is 0,
 *  which every caller here treats as "not given". */
function fieldPaise(raw: string): number | null {
  return paiseFromRupeeInput(raw.replace(/[\s₹]/g, ""));
}

/** A typed quantity field → the number, or null. Blank is null. */
function fieldQty(raw: string): number | null {
  return parseQuantity(raw.replace(/\s/g, ""));
}

export function validateServiceForm(input: ServiceFormInput): ServiceFormValidation {
  const errors: ServiceFormValidation["errors"] = {};
  if (!input.name.trim()) errors.name = "Name is required.";
  if (!input.kind) errors.kind = "Choose what it is.";
  // Through the one parser. parseFloat read "1,25,000" as 1 and it is FINITE,
  // so the guard passed and the catalogue price — which is copied onto every
  // invoice line the preset drops — was saved as ₹1.
  const ratePaise = fieldPaise(input.rate);
  if (input.rate.trim() !== "" && (ratePaise === null || ratePaise < 0)) {
    errors.rate = "Enter a valid non-negative price.";
  }
  const purchasePaise = fieldPaise(input.purchasePrice);
  if (input.purchasePrice.trim() !== "" && (purchasePaise === null || purchasePaise < 0)) {
    errors.purchasePrice = "Enter a valid non-negative price.";
  }
  if (input.gstRate !== null && (!Number.isFinite(input.gstRate) || input.gstRate < 0 || input.gstRate > 100)) {
    errors.gstRate = "GST rate must be between 0 and 100.";
  }
  if (input.kind === "good") {
    const openingQty = fieldQty(input.openingQty);
    if (input.openingQty.trim() !== "" && (openingQty === null || openingQty < 0)) {
      errors.openingQty = "Enter a valid non-negative quantity.";
    }
    const openingCost = fieldPaise(input.openingCost);
    if (input.openingCost.trim() !== "" && (openingCost === null || openingCost < 0)) {
      errors.openingCost = "Enter a valid non-negative cost.";
    }
    if (openingQty && openingCost !== null && input.openingCost.trim() !== "" && !input.openingBalanceDate.trim()) {
      errors.openingBalanceDate = "Say what date this stock was on hand. Its value is posted on that date.";
    }
    // Keystroke feedback only. The AUTHORITY is
    // domain/inventory/units.problem_with_pair, which the create door asks
    // outright and the PATCH door asks against the merged row — a browser
    // cannot settle the pair on a partial edit, because `unit` may be absent
    // for being unchanged.
    const factor = fieldQty(input.unitsPerAlternate);
    if (input.alternateUnit.trim() && (factor === null || factor <= 0)) {
      errors.unitsPerAlternate = "How many of the item's own unit make one of these?";
    }
    if (!input.alternateUnit.trim() && input.unitsPerAlternate.trim() !== "") {
      errors.unitsPerAlternate = "Pick the alternate unit this converts to, or clear the factor.";
    }
    if (input.alternateUnit.trim() && input.unit.trim()
        && input.alternateUnit.trim().toUpperCase() === input.unit.trim().toUpperCase()) {
      errors.unitsPerAlternate = "The alternate unit is the item's own unit. An item with one unit needs no factor.";
    }
    const reorder = fieldQty(input.reorderLevel);
    if (input.reorderLevel.trim() !== "" && (reorder === null || reorder < 0)) {
      errors.reorderLevel = "Enter a valid non-negative quantity.";
    }
  }
  return { errors, ok: Object.keys(errors).length === 0 };
}

/** What an edit of an item sends. Its client and its kind are the ones it was added with, and the server takes neither. */
export interface ServiceEdit {
  name: string;
  // `null` on the eight optional particulars below is "take away what is on file", and only an EDIT sends it (`serviceFormToEdit`);
  // a create never does.
  description?: string | null;
  hsn_sac?: string | null;
  gst_rate_bps?: number | null;
  default_rate_paise: number;
  purchase_price_paise?: number | null;
  category?: string | null;
  notes?: string | null;
  income_account_id?: string | null;
  unit?: string | null;
  opening_qty_units?: number;
  opening_cost_paise?: number;
  opening_balance_date?: string;
  alternate_unit?: string | null;
  units_per_alternate?: number;
  reorder_level_units?: number | null;
}

/** What a new item sends. */
export interface ServicePayload extends ServiceEdit {
  client_id: string;
  kind: CatalogueKind;
}

/** Map a validated form to the body a new item is made from (rupees → integer paise). */
export function serviceFormToPayload(input: ServiceFormInput, clientId: string): ServicePayload {
  if (!input.kind) throw new Error("Choose what it is.");          // `validateServiceForm` refuses it first
  return { client_id: clientId, kind: input.kind, ...particulars(input, null) };
}

/** Map a validated form to what an edit sends. The boxes are read by the kind the item HAS: it is fixed when the item is added (POST-A-033). */
export function serviceFormToEdit(input: ServiceFormInput, onFile: ServiceCatalogueItem): ServiceEdit {
  return particulars({ ...input, kind: onFile.kind ?? "service" }, onFile);
}

/** What the two have in common.
 * Unit and opening balance are only sent for goods — a service line has no
 * UQC and can't carry stock, so these fields never leak onto a service payload.
 *
 * AN EDIT PASSES THE ITEM AS IT WAS OPENED (`onFile`), AND THAT IS WHAT LETS AN EMPTIED BOX MEAN SOMETHING (POST-A-399).
 * Without it every blank box is `undefined`, which `JSON.stringify` drops, so the description, the item group, the
 * note, the HSN/SAC code, the unit, the purchase price, the reorder level or the alternate unit a person had EMPTIED
 * reached the server as nothing: the stored value stayed and the form said it was saved. With it, a box that is empty
 * over a value that was on file is sent as `null` ("take this away"), and a box that is empty over nothing still sends
 * nothing. A box the form does not SHOW is never sent as null: the unit, the reorder level and the alternate unit are
 * drawn for a product only, so they clear only while the form says product. */
function particulars(input: ServiceFormInput, onFile: ServiceCatalogueItem | null): ServiceEdit {
  const ratePaise = fieldPaise(input.rate);
  const purchasePaise = fieldPaise(input.purchasePrice);
  const isGood = input.kind === "good";
  // A capital good is goods for GST, so it carries a unit (CGST Rule 46(i)), and it is never stocked, so nothing else of a
  // product's stock boxes.
  const takesUnit = isGood || input.kind === "capital_good";
  const openingQty = isGood ? fieldQty(input.openingQty) : null;
  const openingCostPaise = isGood ? fieldPaise(input.openingCost) : null;
  const alternateFactor = isGood ? fieldQty(input.unitsPerAlternate) : null;
  const reorderLevel = isGood ? fieldQty(input.reorderLevel) : null;
  // The rate comes off a fixed slab list rather than a text box, so it is a
  // number already — but it goes through the exact converter anyway, because
  // `Math.round(0.1 * 100)` and `bpsFromPercentInput("0.1")` disagreeing is
  // exactly the class of difference this module exists to remove.
  const gstBps = input.gstRate === null ? (onFile ? null : undefined) : bpsFromPercentInput(String(input.gstRate)) ?? undefined;
  // On an edit, an empty box over a value on file is null; on a create (`onFile` null) it is undefined, as it always was.
  const text = (now: string, was: string | null | undefined) => (onFile ? editedText(now, was) : now.trim() || undefined);
  const purchaseNow = purchasePaise !== null && purchasePaise > 0 ? purchasePaise : undefined;
  const reorderNow = isGood && reorderLevel !== null && reorderLevel >= 0 ? reorderLevel : undefined;
  const alternateNow = isGood && input.alternateUnit.trim() && alternateFactor !== null ? input.alternateUnit.trim() : undefined;
  return {
    name: input.name.trim(),
    description: text(input.description, onFile?.description),
    hsn_sac: text(input.hsn_sac, onFile?.hsn_sac),
    gst_rate_bps: gstBps,
    default_rate_paise: ratePaise !== null && ratePaise > 0 ? ratePaise : 0,
    // The box shows a stored price of 0 as empty (`serviceToForm`), so only a real price on file is something to take away.
    // An empty box and a typed 0 both read 0 here, and both mean "no price".
    purchase_price_paise: purchaseNow ?? (onFile && purchasePaise === 0 && (onFile.purchase_price_paise ?? 0) > 0 ? null : undefined),
    category: text(input.category, onFile?.category),
    notes: text(input.notes, onFile?.notes),
    income_account_id: text(input.incomeAccountId, onFile?.income_account_id),
    unit: takesUnit ? text(input.unit, onFile?.unit) : undefined,
    opening_qty_units: openingQty !== null && openingQty > 0 ? openingQty : undefined,
    opening_cost_paise: openingCostPaise !== null && openingCostPaise >= 0 ? openingCostPaise : undefined,
    opening_balance_date: isGood && input.openingBalanceDate.trim() ? input.openingBalanceDate.trim() : undefined,
    // BOTH OR NEITHER, which the database CHECKs and the create door refuses:
    // a unit with no factor cannot be converted and a factor with no unit
    // converts to nothing, and either alone reads as a whole fact on a screen.
    // An alternate unit that was on file and is now an empty box (its factor emptied with it: the validator refuses a
    // factor with no unit) is sent as null, which the server reads as "clear the pair"; it has always been able to, and
    // no form ever asked.
    alternate_unit: alternateNow
      ?? (onFile && isGood && !input.alternateUnit.trim() && (onFile.alternate_unit ?? "").trim() ? null : undefined),
    units_per_alternate: alternateNow !== undefined && alternateFactor !== null ? alternateFactor : undefined,
    // Sent when it is a number at all, INCLUDING zero — "tell me when it runs
    // out" is a real answer and `> 0` would silently discard it. An emptied box
    // over a level on file (zero included) takes the level away.
    reorder_level_units: reorderNow
      ?? (onFile && isGood && input.reorderLevel.trim() === "" && onFile.reorder_level_units != null ? null : undefined),
  };
}

/** Seed a form from an existing item (for the Edit modal). */
export function serviceToForm(item: ServiceCatalogueItem): ServiceFormInput {
  return {
    name: item.name,
    description: item.description ?? "",
    kind: item.kind ?? "service",
    hsn_sac: item.hsn_sac ?? "",
    gstRate: item.gst_rate_bps == null ? null : item.gst_rate_bps / 100,
    rate: item.default_rate_paise ? String(item.default_rate_paise / 100) : "",
    purchasePrice: item.purchase_price_paise ? String(item.purchase_price_paise / 100) : "",
    category: item.category ?? "",
    notes: item.notes ?? "",
    incomeAccountId: item.income_account_id ?? "",
    unit: item.unit ?? "",
    // Opening balance is a one-time seed (services/inventory_service.seed_opening_balance
    // is idempotent — a second save is a no-op) — once stock exists, editing
    // shows the CURRENT running state instead of re-offering the original
    // opening fields, so re-saving never looks like it silently changed anything.
    openingQty: item.stock_qty_units == null && item.opening_qty_units != null ? String(item.opening_qty_units) : "",
    openingCost: item.stock_qty_units == null && item.opening_cost_paise != null ? String(item.opening_cost_paise / 100) : "",
    openingBalanceDate: item.stock_qty_units == null && item.opening_balance_date ? item.opening_balance_date.slice(0, 10) : "",
    alternateUnit: item.alternate_unit ?? "",
    unitsPerAlternate: item.units_per_alternate == null ? "" : String(item.units_per_alternate),
    // `== null` and not a falsy test: a recorded level of ZERO must come back
    // as "0" and not as an empty box, or reopening the form would silently
    // clear a decision the CA made.
    reorderLevel: item.reorder_level_units == null ? "" : String(item.reorder_level_units),
  };
}
