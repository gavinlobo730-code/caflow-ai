/**
 * A bill that came late (POST-A-964): the day on the supplier's invoice and the day it enters our books.
 *
 * The form's first date is always the supplier's. The second is empty where the two are the same day, which is nearly every bill. The server keeps
 * them the other way round: `bill_date` is the day in the books, and `supplier_invoice_date` is there only where the invoice's day is an earlier one.
 * What is allowed, and what the second date means for the credit, are the server's (`domain/purchases/supplier_date`).
 */

export interface DatedBill {
  bill_date: string;
  supplier_invoice_date?: string | null;
}

/** The day on the supplier's invoice. */
export function invoiceDay(bill: DatedBill): string {
  return bill.supplier_invoice_date || bill.bill_date;
}

/** What the two boxes open with. */
export function datesOnFile(bill: DatedBill | null | undefined, today: string): { billDate: string; bookedOn: string } {
  if (!bill) return { billDate: today, bookedOn: "" };
  return { billDate: invoiceDay(bill), bookedOn: bill.supplier_invoice_date ? bill.bill_date : "" };
}

/** The day the bill is in the books, as the form stands. */
export function booksDay(billDate: string, bookedOn: string): string {
  return bookedOn || billDate;
}

/** The two dates as the server takes them. `isEdit` says that a second date was taken away; on a new bill there is nothing to take away. */
export function datesToSend(billDate: string, bookedOn: string, isEdit: boolean): { bill_date: string; supplier_invoice_date?: string | null } {
  const late = !!bookedOn && bookedOn !== billDate;
  return { bill_date: booksDay(billDate, bookedOn), ...(late ? { supplier_invoice_date: billDate } : isEdit ? { supplier_invoice_date: null } : {}) };
}

/** What the list says after a save: the server's own words about a bill that came late follow it. */
export function savedAsDraft(label: string, lateNote?: string): string {
  return lateNote ? `${label} saved as draft. ${lateNote}` : `${label} saved as draft`;
}
