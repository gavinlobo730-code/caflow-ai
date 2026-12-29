// Payments to suppliers from a file (POST-B-213). Run with: node --experimental-strip-types --test lib/imports/vendorPayments.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { buildPayments, rowsText, type PayableBill } from "./vendorPayments.ts";

const VENDORS = [{ id: "v1", name: "Kaveri Papers" }, { id: "v2", name: "Metro Courier" }];
const bill = (id: string, bill_no: string, over: Partial<PayableBill> = {}): PayableBill => ({ id, bill_no, our_reference: null, vendor_id: "v1", status: "received", ...over });
const BILLS = [bill("b1", "KP/101"), bill("b2", "KP/102", { our_reference: "PB-7" }), bill("b3", "KP/103", { status: "draft" }), bill("b4", "X-1"), bill("b5", "X-1"), bill("b6", "MC-9", { vendor_id: "v2" })];
const row = (over: Record<string, string> = {}) => ({ vendor: "Kaveri Papers", payment_date: "2026-11-05", amount: "1,25,000", payment_mode: "NEFT", bill_no: "", reference_no: "", ...over });
const build = (rows: Record<string, string>[], bank: string | null = null, numbers?: number[]) => buildPayments(rows, "c1", VENDORS, BILLS, bank, numbers);

test("a row with a bill number pays that bill, found by the supplier's number or by ours, whatever its capitals", () => {
  for (const [typed, id] of [["kp/101", "b1"], ["pb-7", "b2"]]) {
    const { payments, errors } = build([row({ bill_no: typed })]);
    assert.deepEqual(errors, []);
    assert.deepEqual(payments, [{ rows: [1], payment: { client_id: "c1", vendor_id: "v1", payment_date: "2026-11-05", amount_paise: 12_500_000, payment_mode: "neft", purchase_bill_id: id } }]);
  }
});

test("rows of one transfer are one payment set against each bill, and the rows are named", () => {
  const { payments } = build([row({ bill_no: "KP/101", amount: "100", reference_no: "UTR1" }), row({ bill_no: "KP/102", amount: "250.50", reference_no: "utr1" })], "bank-1", [4, 9]);
  assert.equal(payments.length, 1);
  assert.deepEqual(payments[0].rows, [4, 9]);
  assert.equal(payments[0].payment.amount_paise, 35_050);
  assert.equal(payments[0].payment.bank_account_id, "bank-1");
  assert.ok(!("purchase_bill_id" in payments[0].payment));
  assert.deepEqual(payments[0].payment.allocations, [{ purchase_bill_id: "b1", allocated_paise: 10_000 }, { purchase_bill_id: "b2", allocated_paise: 25_050 }]);
});

test("a transfer that pays a bill and leaves the rest on account sets only the bill's part against it", () => {
  const [{ payment }] = build([row({ bill_no: "KP/101", amount: "100", reference_no: "U" }), row({ amount: "40", reference_no: "U" })]).payments;
  assert.equal(payment.amount_paise, 14_000);
  assert.deepEqual(payment.allocations, [{ purchase_bill_id: "b1", allocated_paise: 10_000 }]);
});

test("rows with no reference, or another supplier's, day or mode, are payments of their own", () => {
  assert.equal(build([row({ bill_no: "KP/101" }), row({ bill_no: "KP/102" })]).payments.length, 2);
  const same = { reference_no: "U" };
  assert.equal(build([row(same), row({ ...same, vendor: "Metro Courier" }), row({ ...same, payment_date: "2026-11-06" }), row({ ...same, payment_mode: "cheque" })]).payments.length, 4);
});

test("a bill nobody recognises is an error and never an advance, and so is one of two with the same number, another supplier's, or a draft", () => {
  for (const [no, says] of [["KP/999", /no bill numbered KP\/999/], ["X-1", /2 bills numbered X-1/], ["MC-9", /no bill numbered/], ["KP/103", /still a draft/]] as const) {
    const { payments, errors } = build([row({ bill_no: no })]);
    assert.equal(payments.length, 0, no);
    assert.match(errors[0], says);
  }
});

test("a blank bill number is an advance", () => {
  const [{ payment }] = build([row()]).payments;
  assert.ok(!("purchase_bill_id" in payment) && !("allocations" in payment));
});

test("the bank chosen is not put on a cash payment", () => {
  assert.ok(!("bank_account_id" in build([row({ payment_mode: "cash" })], "bank-1").payments[0].payment));
});

test("a row that cannot be read is named by its number in the file and the others go on", () => {
  const { payments, errors } = build([row({ vendor: "Nobody" }), row({ payment_date: "2026-02-30" }), row({ amount: "12abc" }), row({ amount: "0" }), row({ payment_mode: "barter" }), row()], null, [2, 3, 4, 5, 6, 7]);
  assert.equal(payments.length, 1);
  assert.deepEqual(errors.map((e) => e.slice(0, 6)), ["Row 2:", "Row 3:", "Row 4:", "Row 5:", "Row 6:"]);
});

test("the rows are named as a person says them", () => {
  assert.equal(rowsText([3]), "Row 3");
  assert.equal(rowsText([3, 4, 7]), "Rows 3, 4 and 7");
});
