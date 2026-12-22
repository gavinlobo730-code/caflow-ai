// Run with: node --experimental-strip-types --test lib/gst/cashInLedger.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { NO_CASH_TYPED, cashInLedgerBody } from "./cashInLedger.ts";

test("four blank boxes mean it was not given, which is not the same as nil", () => {
  assert.deepEqual(cashInLedgerBody(NO_CASH_TYPED), { refused: null, body: null });
  assert.deepEqual(cashInLedgerBody({ ...NO_CASH_TYPED, igst: "0" }).body, { igst: 0, cgst: 0, sgst: 0, cess: 0 });
});

test("an amount grouped the Indian way is read to the paisa and an unreadable one stops the request by name", () => {
  assert.deepEqual(cashInLedgerBody({ ...NO_CASH_TYPED, cgst: "1,25,000.50" }).body, { igst: 0, cgst: 12500050, sgst: 0, cess: 0 });
  const bad = cashInLedgerBody({ ...NO_CASH_TYPED, sgst: "12abc" });
  assert.equal(bad.body, null);
  assert.match(bad.refused!, /^SGST \/ UTGST in the cash ledger cannot be read\./);
});
