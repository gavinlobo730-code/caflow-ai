import test from "node:test";
import assert from "node:assert/strict";
import { describeRecord, documentNamed } from "./recordRow.ts";

test("a prepared record sends the CA to the invoice to record the IRN", () => {
  const row = describeRecord({ status: "draft", sales_invoice_id: "inv-1" });
  assert.equal(row.linked, true);
  assert.equal(row.openLabel, "Open invoice to record the IRN");
  assert.match(row.line, /IRP portal/);
});

test("a recorded IRN and a cancelled one each say so and open the invoice", () => {
  const generated = describeRecord({ status: "generated", irn: "x".repeat(64), sales_invoice_id: "inv-1" });
  assert.equal(generated.openLabel, "Open invoice");
  assert.match(generated.line, /recorded against the invoice/);
  const cancelled = describeRecord({ status: "cancelled", sales_invoice_id: "inv-1" });
  assert.equal(cancelled.openLabel, "Open invoice");
  assert.match(cancelled.line, /cancellation recorded/);
});

test("a record that names no invoice says so and offers nothing to open", () => {
  for (const sales_invoice_id of [null, undefined, "", "   "]) {
    const row = describeRecord({ status: "generated", sales_invoice_id });
    assert.equal(row.linked, false, `id ${JSON.stringify(sales_invoice_id)}`);
    assert.equal(row.openLabel, null);
    assert.match(row.line, /no invoice in this product/);
  }
});

test("a cancelled record with no invoice is not described as awaiting an IRN", () => {
  const row = describeRecord({ status: "cancelled", sales_invoice_id: null });
  assert.match(row.line, /^Cancelled/);
  assert.doesNotMatch(row.line, /IRP portal/);
});

test("an unknown status is treated as a prepared record, the state that asks for the next step", () => {
  const row = describeRecord({ status: undefined, sales_invoice_id: "inv-1" });
  assert.equal(row.openLabel, "Open invoice to record the IRN");
});

test("a record that names a note or a self-invoice is linked to it, and is never said to name nothing (POST-A-067)", () => {
  assert.deepEqual(documentNamed({ sales_credit_note_id: "n1" }), { word: "credit note", source: "credit_note", id: "n1" });
  assert.deepEqual(documentNamed({ sales_debit_note_id: "n2" }), { word: "debit note", source: "sales_debit_note", id: "n2" });
  const note = describeRecord({ status: "generated", sales_credit_note_id: "n1" });
  assert.equal(note.linked, true);
  assert.equal(note.line, "IRN recorded against the credit note.");
  assert.equal(note.openLabel, "Open credit note");
  // A self-invoice is opened from its bill, which the record does not name, so the row says where and links to nothing.
  const self = describeRecord({ status: "draft", rcm_document_id: "d1" });
  assert.equal(self.linked, true);
  assert.match(self.line, /record it on the self-invoice, in Purchases/);
  assert.equal(self.openLabel, null);
});
