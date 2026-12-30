/**
 * The Bill of Entry form (POST-B-197, POST-B-198): what each box is called, which cannot be read, and what is sent. Which figure is credit, which is cost, when a
 * deferred duty is due and whether the items add up are the server's.
 */
import type { BillOfEntry, BillOfEntryLine, BillOfEntryWrite } from "@/lib/api";
import { paiseFromRupeeInput, parseQuantity } from "../money/rupeeInput.ts";

export const FIGURES = [
  ["assessable_value", "Assessable value"], ["basic_customs_duty", "Basic customs duty"], ["social_welfare_surcharge", "Social welfare surcharge"],
  ["other_duty", "Other levies"], ["igst", "IGST"], ["cess", "Compensation cess"], ["ineligible_igst", "Blocked IGST"], ["ineligible_cess", "Blocked cess"],
] as const;
export type FigureKey = (typeof FIGURES)[number][0];
export type Figures = Record<FigureKey, string>;
const NO_FIGURES: Figures = {
  assessable_value: "", basic_customs_duty: "", social_welfare_surcharge: "", other_duty: "", igst: "", cess: "", ineligible_igst: "", ineligible_cess: "",
};

export interface EntryItem extends Figures {
  key: string; invoiceSerial: string; itemSerial: string; description: string; hsn: string; quantity: string; uqc: string; billLineId: string;
}
export interface EntryForm extends Figures {
  be_number: string; be_date: string; port_code: string; is_sez: boolean; purchase_bill_id: string; payment_account_id: string; duty_expense_account_id: string;
  notes: string; is_deferred: boolean; deferral_class: string; returned_for_payment_on: string; duty_due_on: string; tax_waiting_account_id: string; items: EntryItem[];
}

let made = 0;
export function newItem(): EntryItem {
  made += 1;
  return { key: `item-${made}`, invoiceSerial: "", itemSerial: "", description: "", hsn: "", quantity: "", uqc: "", billLineId: "", ...NO_FIGURES };
}

export function blankEntry(today: string): EntryForm {
  return {
    be_number: "", be_date: today, port_code: "", is_sez: false, purchase_bill_id: "", payment_account_id: "", duty_expense_account_id: "", notes: "",
    is_deferred: false, deferral_class: "", returned_for_payment_on: "", duty_due_on: "", tax_waiting_account_id: "", items: [], ...NO_FIGURES,
  };
}

/** Paise as they are typed back into a box: the digits, and paise only where there are any. A nil is an empty box. */
function typed(paise: number | null | undefined): string {
  const p = paise ?? 0;
  if (!p) return "";
  const s = String(p).padStart(3, "0");
  return s.endsWith("00") ? s.slice(0, -2) : `${s.slice(0, -2)}.${s.slice(-2)}`;
}

function figuresOf(row: BillOfEntry | BillOfEntryLine): Figures {
  return Object.fromEntries(FIGURES.map(([k]) => [k, typed(row[`${k}_paise`])])) as Figures;
}

export function entryOf(row: BillOfEntry): EntryForm {
  return {
    be_number: row.be_number, be_date: String(row.be_date).slice(0, 10), port_code: row.port_code ?? "", is_sez: row.is_sez, purchase_bill_id: row.purchase_bill_id ?? "",
    payment_account_id: row.payment_account_id ?? "", duty_expense_account_id: row.duty_expense_account_id ?? "", notes: row.notes ?? "", is_deferred: !!row.is_deferred,
    deferral_class: row.deferral_class ?? "", returned_for_payment_on: row.returned_for_payment_on ?? "", duty_due_on: row.duty_due_on ?? "",
    tax_waiting_account_id: row.tax_waiting_account_id ?? "", ...figuresOf(row),
    items: (row.lines ?? []).map((l) => ({
      ...newItem(), invoiceSerial: l.invoice_serial_no ? String(l.invoice_serial_no) : "", itemSerial: l.item_serial_no ? String(l.item_serial_no) : "",
      description: l.description ?? "", hsn: l.hsn_code ?? "", quantity: l.quantity === null ? "" : String(l.quantity), uqc: l.uqc ?? "", billLineId: l.purchase_bill_line_id ?? "",
      ...figuresOf(l),
    })),
  };
}

/** Every amount box with its name, for the sentence that names the ones that cannot be read. */
export function entryBoxes(form: EntryForm): Array<[string, string]> {
  return [
    ...FIGURES.map(([k, label]): [string, string] => [label, form[k]]),
    ...form.items.flatMap((item, i) => FIGURES.map(([k, label]): [string, string] => [`Item ${i + 1}, ${label.toLowerCase()}`, item[k]])),
  ];
}

/** The first box of an item that is not an amount and cannot be read, in words; null where all can. */
export function itemProblem(form: EntryForm): string | null {
  for (const [i, item] of form.items.entries()) {
    if (item.quantity.trim() && parseQuantity(item.quantity) === null) return `Item ${i + 1}: the quantity is a number with up to three decimals.`;
    for (const [text, name] of [[item.invoiceSerial, "invoice serial number"], [item.itemSerial, "item serial number"]] as const) {
      if (text.trim() && !/^\d{1,5}$/.test(text.trim())) return `Item ${i + 1}: the ${name} is a whole number.`;
    }
  }
  return null;
}

const serial = (text: string): number | null => (text.trim() ? Number(text.trim()) : null);

/** What is sent. A field that does not apply (a deferral's, on a duty already paid) is sent empty, so an answer given before the tick was taken off decides nothing. */
export function entryPayload(form: EntryForm, clientId: string): BillOfEntryWrite {
  const figures = (from: Figures) => ({
    assessable_value_paise: paiseFromRupeeInput(from.assessable_value) ?? 0, basic_customs_duty_paise: paiseFromRupeeInput(from.basic_customs_duty) ?? 0,
    social_welfare_surcharge_paise: paiseFromRupeeInput(from.social_welfare_surcharge) ?? 0, other_duty_paise: paiseFromRupeeInput(from.other_duty) ?? 0,
    igst_paise: paiseFromRupeeInput(from.igst) ?? 0, cess_paise: paiseFromRupeeInput(from.cess) ?? 0,
    ineligible_igst_paise: paiseFromRupeeInput(from.ineligible_igst) ?? 0, ineligible_cess_paise: paiseFromRupeeInput(from.ineligible_cess) ?? 0,
  });
  return {
    client_id: clientId, be_number: form.be_number.trim(), be_date: form.be_date, port_code: form.port_code.trim() || null, is_sez: form.is_sez,
    purchase_bill_id: form.purchase_bill_id || null, payment_account_id: form.payment_account_id || null, duty_expense_account_id: form.duty_expense_account_id || null,
    notes: form.notes.trim() || null, ...figures(form),
    is_deferred: form.is_deferred, deferral_class: ((form.is_deferred && form.deferral_class) || null) as BillOfEntryWrite["deferral_class"],
    returned_for_payment_on: (form.is_deferred && form.returned_for_payment_on) || null, duty_due_on: (form.is_deferred && form.duty_due_on) || null,
    tax_waiting_account_id: (form.is_deferred && form.tax_waiting_account_id) || null,
    lines: form.items.map((item) => ({
      invoice_serial_no: serial(item.invoiceSerial), item_serial_no: serial(item.itemSerial), description: item.description.trim() || null, hsn_code: item.hsn.trim() || null,
      quantity: item.quantity.trim() ? parseQuantity(item.quantity) : null, uqc: item.uqc.trim() || null, ...figures(item),
      purchase_bill_line_id: (form.purchase_bill_id && item.billLineId) || null,
    })),
  };
}
