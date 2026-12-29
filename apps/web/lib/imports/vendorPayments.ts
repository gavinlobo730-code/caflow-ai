/**
 * A file of payments to suppliers, onto the route the payment form uses (POST-B-213). Pure: rows in, what to send and what is wrong out.
 *
 * ROWS OF ONE TRANSFER ARE ONE PAYMENT. A practice settles a month's bills with one bank transfer, and its list has a row a bill. Rows with the same supplier,
 * day, mode and reference are sent as one payment set against each bill, because the bank has one line for it. A row with no reference is a payment of its own.
 *
 * A BILL THAT CANNOT BE FOUND IS NEVER TAKEN AS AN ADVANCE. A blank bill number says an advance; a number nobody recognises is a mistake and is said.
 */
import { PAYMENT_MODES } from "../payments/modes.ts";
import { dayIn, amountIn, words, type Cells } from "./cells.ts";

export interface PayableBill { id: string; bill_no: string | null; our_reference: string | null; vendor_id: string; status: string }
export interface PaymentToSend {
  client_id: string; vendor_id: string; payment_date: string; amount_paise: number; payment_mode: string; reference_no?: string; bank_account_id?: string;
  purchase_bill_id?: string; allocations?: { purchase_bill_id: string; allocated_paise: number }[];
}
/** A payment, with the rows of the file it came from. */
export interface BuiltPayment { payment: PaymentToSend; rows: number[] }

export const PAYMENT_IMPORT_COLUMNS = [
  { key: "vendor", label: "Supplier", required: true, hint: "The supplier's name, as recorded for this client" },
  { key: "payment_date", label: "Payment Date", required: true, hint: "YYYY-MM-DD" },
  { key: "amount", label: "Amount (₹)", required: true, hint: "What was paid against this bill. For an advance: the sum before tax is deducted" },
  { key: "payment_mode", label: "Payment Mode", required: true, hint: "bank / cash / cheque / upi / neft / rtgs" },
  { key: "bill_no", label: "Bill No", required: false, hint: "The supplier's bill number it pays. Leave it blank for an advance" },
  { key: "reference_no", label: "Reference No", required: false, hint: "UTR or cheque number. Rows with the same one are one payment" },
];

const key = (v: string) => v.trim().toLowerCase();

export function buildPayments(rows: Cells[], clientId: string, vendors: { id: string; name: string }[], bills: PayableBill[], bankAccountId: string | null,
  rowNumbers?: number[]): { payments: BuiltPayment[]; errors: string[] } {
  const byName = new Map(vendors.map((v) => [key(v.name), v.id]));
  const errors: string[] = [];
  const made = new Map<string, { built: BuiltPayment; settles: { purchase_bill_id: string; allocated_paise: number }[] }>();

  rows.forEach((r, i) => {
    const row = rowNumbers?.[i] ?? i + 1;
    const wrong = (what: string) => { errors.push(`Row ${row}: ${what}`); };
    const vendorId = byName.get(key(words(r.vendor)));
    const on = dayIn(r.payment_date);
    const paise = amountIn(r.amount);
    const mode = key(words(r.payment_mode));
    const billNo = words(r.bill_no);
    const reference = words(r.reference_no);
    if (!vendorId) return wrong(`no supplier called "${words(r.vendor)}" is recorded for this client. Create the supplier first.`);
    if (!on) return wrong("the payment date must be a day written as YYYY-MM-DD.");
    if (paise === null || paise <= 0) return wrong("the amount must be a sum in rupees, more than nothing.");
    if (!(PAYMENT_MODES as readonly string[]).includes(mode)) return wrong(`the payment mode must be one of ${PAYMENT_MODES.join(", ")}.`);

    let bill: PayableBill | null = null;
    if (billNo) {
      const its = bills.filter((b) => b.vendor_id === vendorId && (key(b.bill_no ?? "") === key(billNo) || key(b.our_reference ?? "") === key(billNo)));
      if (!its.length) return wrong(`this supplier has no bill numbered ${billNo}. Leave the bill blank only for an advance.`);
      if (its.length > 1) return wrong(`this supplier has ${its.length} bills numbered ${billNo}. Record this payment on the form and choose the bill.`);
      bill = its[0];
      if (bill.status === "draft") return wrong(`bill ${billNo} is still a draft, so it cannot be paid yet. Record it as received first.`);
    }

    const together = reference ? [vendorId, on, mode, key(reference)].join("|") : `row ${i}`;
    const at = made.get(together) ?? {
      built: { rows: [], payment: { client_id: clientId, vendor_id: vendorId, payment_date: on, amount_paise: 0, payment_mode: mode,
        ...(reference ? { reference_no: reference } : {}), ...(bankAccountId && mode !== "cash" ? { bank_account_id: bankAccountId } : {}) } },
      settles: [],
    };
    at.built.rows.push(row);
    at.built.payment.amount_paise += paise;
    if (bill) {
      const same = at.settles.find((s) => s.purchase_bill_id === bill.id);
      if (same) same.allocated_paise += paise;
      else at.settles.push({ purchase_bill_id: bill.id, allocated_paise: paise });
    }
    made.set(together, at);
  });

  const payments = [...made.values()].map(({ built, settles }) => {
    const [only] = settles;
    const whole = settles.length === 1 && only.allocated_paise === built.payment.amount_paise;
    return { rows: built.rows, payment: { ...built.payment, ...(whole ? { purchase_bill_id: only.purchase_bill_id } : settles.length ? { allocations: settles } : {}) } };
  });
  return { payments, errors };
}

/** "Row 3" or "Rows 3, 4 and 7". */
export function rowsText(rows: number[]): string {
  return rows.length === 1 ? `Row ${rows[0]}` : `Rows ${rows.slice(0, -1).join(", ")} and ${rows[rows.length - 1]}`;
}
