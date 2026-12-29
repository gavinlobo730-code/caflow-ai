// node --experimental-strip-types --test lib/purchases/billOfEntry.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { blankEntry, entryBoxes, entryOf, entryPayload, itemProblem, newItem } from "./billOfEntry.ts";

const form = () => ({ ...blankEntry("2026-07-01"), be_number: " 55 ", igst: "1,98,000.50" });

test("what is typed is what is sent, and a deferral's answers go only with a deferral", () => {
  const f = { ...form(), deferral_class: "aeo_tier_two", returned_for_payment_on: "2026-07-01", tax_waiting_account_id: "a1" };
  const paid = entryPayload(f, "c1");
  assert.equal(paid.be_number, "55");
  assert.equal(paid.igst_paise, 19800050);
  assert.deepEqual([paid.deferral_class, paid.returned_for_payment_on, paid.tax_waiting_account_id], [null, null, null]);
  const later = entryPayload({ ...f, is_deferred: true }, "c1");
  assert.deepEqual([later.deferral_class, later.returned_for_payment_on, later.tax_waiting_account_id], ["aeo_tier_two", "2026-07-01", "a1"]);
});

test("an item keeps its line of the supplier's bill only while a bill is named", () => {
  const item = { ...newItem(), description: "Seals", quantity: "10.5", itemSerial: "2", billLineId: "l1", basic_customs_duty: "100" };
  const [sent] = entryPayload({ ...form(), purchase_bill_id: "b1", items: [item] }, "c1").lines ?? [];
  assert.deepEqual([sent.purchase_bill_line_id, sent.quantity, sent.item_serial_no, sent.basic_customs_duty_paise], ["l1", 10.5, 2, 10000]);
  assert.equal(entryPayload({ ...form(), items: [item] }, "c1").lines?.[0].purchase_bill_line_id, null);
});

test("a stored document opens as it was typed", () => {
  const row = { ...entryPayload({ ...form(), items: [{ ...newItem(), igst: "19.05" }] }, "c1"), id: "x", status: "draft" };
  const back = entryOf(row as never);
  assert.equal(back.igst, "198000.50");
  assert.equal(back.items[0].igst, "19.05");
  assert.equal(back.assessable_value, "");
});

test("a box that cannot be read is named by its item", () => {
  const f = { ...form(), items: [{ ...newItem(), quantity: "1.2345" }] };
  assert.match(itemProblem(f) ?? "", /Item 1: the quantity/);
  assert.match(itemProblem({ ...f, items: [{ ...newItem(), itemSerial: "2a" }] }) ?? "", /item serial number/);
  assert.equal(itemProblem(form()), null);
  assert.equal(entryBoxes(f).length, 16);
});
