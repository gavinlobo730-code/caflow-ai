/**
 * What a half-typed sales invoice keeps in the tab, and how it comes back (POST-B-290). Pure: `lib/drafts/unsentDraft.ts` stores it and
 * `components/invoices/InvoiceEditor.tsx` offers it. The rules are the purchase bill draft's (`lib/purchases/billDraft.ts`), applied to an invoice.
 *
 * RAW FIELDS ONLY, as typed or picked. Not kept: the totals, the readiness answer, the customer's credit position, the catalogue ROW of a line
 * (its id is kept and the row is looked up again), a price including GST (the rate it was worked back to is kept), and a document link typed and
 * not yet added. **The invoice number is kept only where a person typed it**: a number the series suggested may have gone to another invoice since,
 * and the series is asked again.
 *
 * A charge names the line it goes with by its PLACE here, because the row keys of a restored form are new ones.
 */
import { readField } from "../drafts/unsentDraft.ts";
import { keptDocumentOf, type KeptDocument } from "../documents/keptDocuments.ts";
import { CHARGE_KINDS, type ChargeKind } from "./charges.ts";
import { ECOMMERCE_SUPPLIES, INVOICE_TYPES, SUPPLY_TYPES, type EcommerceSupply, type InvoiceType, type SupplyType } from "./classification.ts";
import type { InvoiceLine } from "./gst.ts";
import { tcsOfADraft, type TcsState } from "./tcs.ts";

type KeyedLine = InvoiceLine & { _k: number };

export interface InvoiceDraftLine {
  description: string;
  hsn_sac: string;
  qty: string;
  rate: string;
  gst_rate: number | null;
  unit: string;
  serviceCatalogueId?: string;
  salesOrderLineId?: string;
  incomeAccountId?: string;
  costCentreId?: string;
  chargeKind?: ChargeKind;
  /** The place, in this draft, of the line the charge goes with. */
  goesWithPlace?: number;
  discountPercent?: string;
  cessPercent?: string;
  cessPerUnit?: string;
}

export interface InvoiceDraftFields {
  customerId: string;
  /** Empty where the number on screen was the series' own suggestion. */
  typedNumber: string;
  invoiceDate: string;
  dueDate: string;
  referenceNo: string;
  creditDays: string;
  termCustom: boolean;
  supplyStateCode: string;
  isInterstate: boolean;
  supplyType: SupplyType;
  invoiceType: InvoiceType;
  isReverseCharge: boolean;
  ecommerceSupply: EcommerceSupply;
  ecommerceGstin: string;
  tcs: TcsState;
  deliveryAddress: string;
  destinationCountry: string;
  shippingBillNo: string;
  shippingBillDate: string;
  portCode: string;
  roundOffEnabled: boolean;
  docDiscount: string;
  docDiscountMode: "percent" | "amount";
  notes: string;
  currency: string;
  exchangeRate: string;
  /** Empty until somebody chose one: the main registration, or what the draft invoice stores. */
  registrationChoice: string;
  kept: KeptDocument[];
  lines: InvoiceDraftLine[];
}

/** An invoice with more lines than this is not one being typed by hand. */
export const MAX_DRAFT_INVOICE_LINES = 200;
const MAX_KEPT = 20;

export function draftLinesOf(lines: readonly KeyedLine[]): InvoiceDraftLine[] {
  return lines.map((l) => {
    const place = l.chargeKind && l.goesWith != null ? lines.findIndex((x) => x._k === l.goesWith) : -1;
    return {
      description: l.description, hsn_sac: l.hsn_sac, qty: l.qty, rate: l.rate, gst_rate: l.gst_rate, unit: l.unit,
      ...(l.serviceCatalogueId ? { serviceCatalogueId: l.serviceCatalogueId } : {}),
      ...(l.salesOrderLineId ? { salesOrderLineId: l.salesOrderLineId } : {}),
      ...(l.incomeAccountId ? { incomeAccountId: l.incomeAccountId } : {}),
      ...(l.costCentreId ? { costCentreId: l.costCentreId } : {}),
      ...(l.chargeKind ? { chargeKind: l.chargeKind } : {}),
      ...(place >= 0 ? { goesWithPlace: place } : {}),
      ...(l.discountPercent ? { discountPercent: l.discountPercent } : {}),
      ...(l.cessPercent ? { cessPercent: l.cessPercent } : {}),
      ...(l.cessPerUnit ? { cessPerUnit: l.cessPerUnit } : {}),
    };
  });
}

/** The editor's rows a draft's lines become, each with a key from `nextKey`. */
export function editorLinesOf(lines: readonly InvoiceDraftLine[], nextKey: () => number): KeyedLine[] {
  const keys = lines.map(() => nextKey());
  return lines.map(({ goesWithPlace, ...l }, i) => ({
    ...l, _k: keys[i], ...(l.chargeKind ? { goesWith: goesWithPlace === undefined ? null : keys[goesWithPlace] ?? null } : {}),
  }));
}

// ─── reading one back ───────────────────────────────────────────────────────

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function dateOrEmpty(raw: unknown): string | undefined {
  const s = readField.string(raw, 10);
  return s === undefined || (s !== "" && !ISO_DATE.test(s)) ? undefined : s;
}

function oneOf<T extends string>(raw: unknown, values: readonly { value: T }[]): T | undefined {
  return values.find((o) => o.value === raw)?.value;
}

const OPTIONAL_TEXT = ["serviceCatalogueId", "salesOrderLineId", "incomeAccountId", "costCentreId", "discountPercent", "cessPercent", "cessPerUnit"] as const;

function lineOf(raw: unknown, count: number): InvoiceDraftLine | null {
  const r = readField.record(raw);
  if (!r) return null;
  const description = readField.string(r.description, 2_000);
  const hsn_sac = readField.string(r.hsn_sac, 30);
  const qty = readField.string(r.qty, 40);
  const rate = readField.string(r.rate, 40);
  const unit = readField.string(r.unit, 20);
  const gst_rate = r.gst_rate === null ? null : readField.finiteNumber(r.gst_rate);   // null is a rate nobody had chosen
  if (description === undefined || hsn_sac === undefined || qty === undefined || rate === undefined || unit === undefined ||
      gst_rate === undefined || (gst_rate !== null && (gst_rate < 0 || gst_rate > 100))) return null;
  const line: InvoiceDraftLine = { description, hsn_sac, qty, rate, gst_rate, unit };
  for (const key of OPTIONAL_TEXT) {
    if (r[key] === undefined) continue;
    const s = readField.string(r[key], 100);
    if (s === undefined) return null;
    if (s) line[key] = s;
  }
  if (r.chargeKind !== undefined) {
    const kind = oneOf(r.chargeKind, CHARGE_KINDS);
    if (!kind) return null;
    line.chargeKind = kind;
  }
  if (r.goesWithPlace !== undefined) {
    const place = readField.finiteNumber(r.goesWithPlace);
    if (place === undefined || !Number.isInteger(place) || place < 0 || place >= count) return null;
    line.goesWithPlace = place;
  }
  return line;
}

/** Rebuild a draft from whatever JSON came back, or `null`. One bad line discards the whole draft: an invoice restored with a line missing is one
 *  the CA might issue without noticing. */
export function validateInvoiceDraft(raw: unknown): InvoiceDraftFields | null {
  const r = readField.record(raw);
  if (!r) return null;
  const text = {
    customerId: readField.string(r.customerId, 100), typedNumber: readField.string(r.typedNumber, 200),
    invoiceDate: dateOrEmpty(r.invoiceDate), dueDate: dateOrEmpty(r.dueDate), shippingBillDate: dateOrEmpty(r.shippingBillDate),
    referenceNo: readField.string(r.referenceNo, 200), creditDays: readField.string(r.creditDays, 10),
    supplyStateCode: readField.string(r.supplyStateCode, 2), shippingBillNo: readField.string(r.shippingBillNo, 100),
    portCode: readField.string(r.portCode, 20), docDiscount: readField.string(r.docDiscount, 40), notes: readField.string(r.notes, 4_000),
    currency: readField.string(r.currency, 8), exchangeRate: readField.string(r.exchangeRate, 40),
    registrationChoice: readField.string(r.registrationChoice, 20), ecommerceGstin: readField.string(r.ecommerceGstin ?? "", 15),
    // Kept before these two boxes existed: neither was recorded.
    deliveryAddress: readField.string(r.deliveryAddress ?? "", 500), destinationCountry: readField.string(r.destinationCountry ?? "", 2),
  };
  const ticks = {
    termCustom: readField.boolean(r.termCustom), isInterstate: readField.boolean(r.isInterstate),
    isReverseCharge: readField.boolean(r.isReverseCharge), roundOffEnabled: readField.boolean(r.roundOffEnabled),
  };
  const supplyType = oneOf(r.supplyType, SUPPLY_TYPES);
  const invoiceType = oneOf(r.invoiceType, INVOICE_TYPES);
  // A draft kept before the box existed has neither, and that is "no".
  const ecommerceSupply = oneOf(r.ecommerceSupply ?? "", ECOMMERCE_SUPPLIES);
  const tcs = tcsOfADraft(r.tcs);
  const docDiscountMode = r.docDiscountMode === "percent" || r.docDiscountMode === "amount" ? r.docDiscountMode : undefined;
  const rawKept = readField.list(r.kept, MAX_KEPT);
  const rawLines = readField.list(r.lines, MAX_DRAFT_INVOICE_LINES);
  if (Object.values(text).includes(undefined) || Object.values(ticks).includes(undefined) || !supplyType || !invoiceType || ecommerceSupply === undefined ||
      !docDiscountMode || !tcs || !rawKept || !rawLines) return null;
  const kept = rawKept.map(keptDocumentOf);
  const lines = rawLines.map((l) => lineOf(l, rawLines.length));
  if (kept.includes(null) || lines.includes(null)) return null;
  return {
    ...(text as { [K in keyof typeof text]: string }), ...(ticks as { [K in keyof typeof ticks]: boolean }),
    supplyType, invoiceType, ecommerceSupply, tcs, docDiscountMode, kept: kept as KeptDocument[], lines: lines as InvoiceDraftLine[],
  };
}

// ─── applying one ───────────────────────────────────────────────────────────

export interface InvoiceDraftContext {
  /** An existing draft invoice is being edited: its currency and rate were fixed when it was made, and a restore does not change them. */
  isEdit: boolean;
  current: { currency: string; exchangeRate: string };
  customerIds: ReadonlySet<string>;
  /** The foreign currencies the picker offers NOW: none while the feature is off for the client or the list has not arrived. */
  currencyCodes: ReadonlySet<string>;
  /** The registrations an invoice may be issued under NOW. */
  registrationGstins: ReadonlySet<string>;
}

export interface AppliedInvoiceDraft {
  fields: InvoiceDraftFields;
  customerDropped: boolean;
  currencyDropped: boolean;
  registrationDropped: boolean;
}

/** What a restore puts into the form, checked against what this client holds now. What can no longer be chosen is emptied and named in the note.
 *  Amounts stay as they were typed, also where the currency is no longer offered: choosing it again is all that is then left to do. */
export function applyInvoiceDraft(draft: InvoiceDraftFields, ctx: InvoiceDraftContext): AppliedInvoiceDraft {
  const customerDropped = !!draft.customerId && !ctx.customerIds.has(draft.customerId);
  const currencyDropped = !ctx.isEdit && !!draft.currency && !ctx.currencyCodes.has(draft.currency);
  const registrationDropped = !!draft.registrationChoice && !ctx.registrationGstins.has(draft.registrationChoice);
  return {
    fields: {
      ...draft,
      customerId: customerDropped ? "" : draft.customerId,
      currency: ctx.isEdit ? ctx.current.currency : currencyDropped ? "" : draft.currency,
      exchangeRate: ctx.isEdit ? ctx.current.exchangeRate : currencyDropped ? "" : draft.exchangeRate,
      registrationChoice: registrationDropped ? "" : draft.registrationChoice,
    },
    customerDropped, currencyDropped, registrationDropped,
  };
}

/** The sentence under the banner after a restore, or null when nothing differs from what was typed. */
export function invoiceRestoreNote(a: AppliedInvoiceDraft, o: { catalogueMissing: number }): string | null {
  const notes: string[] = [];
  if (a.customerDropped) notes.push("The customer in the draft can no longer be used. Pick one again.");
  if (a.currencyDropped) {
    notes.push("The draft was in a foreign currency that is not available on this invoice now, so it is back in rupees with the amounts as you typed them. Choose the currency again, or correct every amount.");
  }
  if (a.registrationDropped) notes.push("The GST registration in the draft can no longer issue an invoice. Check the one shown.");
  if (o.catalogueMissing > 0) {
    const one = o.catalogueMissing === 1;
    notes.push(`${o.catalogueMissing} line${one ? "" : "s"} lost ${one ? "its" : "their"} product or service because it is no longer in the catalogue. Pick ${one ? "it" : "them"} again.`);
  }
  return notes.length ? notes.join(" ") : null;
}

/** After the one catalogue lookup, and only when it succeeded: a line whose row came back gets it, one whose row is gone loses the link. */
export function linkInvoiceCatalogue<P extends { id: string }, L extends InvoiceLine>(
  lines: readonly L[], found: ReadonlyMap<string, P>,
): { lines: (L & { product?: P | null })[]; missing: number } {
  let missing = 0;
  const out = lines.map((l) => {
    if (!l.serviceCatalogueId) return l;
    const hit = found.get(l.serviceCatalogueId);
    if (hit) return { ...l, product: hit };
    missing++;
    return { ...l, serviceCatalogueId: null, product: null };
  });
  return { lines: out, missing };
}
