// The cost centre a document's line belongs to, on its way to the server and back (POST-A-965). Run with:
//   node --experimental-strip-types --test lib/accounting/documentCentre.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { sharedCentre, withCentreOnEvery } from "./documentCentre.ts";
import { toInvoiceLinePayload, toNoteLinePayload } from "../invoices/lineItemPayload.ts";
import { draftLinesOf, editorLinesOf } from "../invoices/invoiceDraft.ts";
import { buildLinePayload, type PurchaseBillLine } from "../purchases/billEditor.ts";
import { draftLineOf, editorLineOf, validateBillDraft } from "../purchases/billDraft.ts";

const BILL_LINE: PurchaseBillLine = {
  description: "Office rent", hsn_sac: "997212", qty: "1", rate: "125000", gst_rate: 18, unit: "NOS", expense_account_id: "acc-rent", service_catalogue_id: "cat-rent",
};
const SALES_LINE = { description: "Repairs", hsn_sac: "998719", qty: "2", rate: "1500", gst_rate: 18, unit: "NOS" };

test("one centre on every line is the document's, none is none, and different ones are neither", () => {
  assert.equal(sharedCentre([{ costCentreId: "works" }, { costCentreId: "works" }]), "works");
  assert.equal(sharedCentre([{}, { costCentreId: null }, { costCentreId: "" }]), "");
  assert.equal(sharedCentre([{ costCentreId: "works" }, { costCentreId: "shop" }]), null);
  assert.equal(sharedCentre([{ costCentreId: "works" }, {}]), null, "a line with none beside a line with one is not one centre");
  assert.equal(sharedCentre([]), "");
});

test("the choice for every line reaches every line, and taking it off leaves nothing to send", () => {
  const lines = [{ n: 1, costCentreId: "shop" }, { n: 2 }];
  assert.deepEqual(withCentreOnEvery(lines, "works").map((l) => l.costCentreId), ["works", "works"]);
  const off = withCentreOnEvery(lines, null);
  assert.equal(sharedCentre(off), "");
  assert.deepEqual(off.map((l) => l.n), [1, 2], "the rest of each line stays");
  assert.equal(lines[0].costCentreId, "shop", "the lines handed in are not changed");
});

test("a line's centre is sent where it names one, and the field is left out where it names none", () => {
  for (const send of [toInvoiceLinePayload, toNoteLinePayload]) {
    assert.equal(send({ ...SALES_LINE, costCentreId: "shop" }).cost_centre_id, "shop");
    assert.equal("cost_centre_id" in send(SALES_LINE), false);
    assert.equal("cost_centre_id" in send({ ...SALES_LINE, costCentreId: "" }), false);
  }
  const [named, none] = buildLinePayload([{ ...BILL_LINE, costCentreId: "works" }, BILL_LINE]);
  assert.equal(named.cost_centre_id, "works");
  assert.equal("cost_centre_id" in none, false);
});

test("a half-typed bill and a half-typed invoice keep each line's centre in the tab", () => {
  const kept = JSON.parse(JSON.stringify(draftLineOf({ ...BILL_LINE, costCentreId: "works" })));
  assert.equal(editorLineOf(kept).costCentreId, "works");
  assert.equal("costCentreId" in draftLineOf(BILL_LINE), false);
  let key = 0;
  const lines = editorLinesOf([{ description: "Repairs", hsn_sac: "998719", qty: "2", rate: "1500", gst_rate: 18, unit: "NOS", serviceCatalogueId: "p-1" }], () => ++key);
  const [back] = editorLinesOf(JSON.parse(JSON.stringify(draftLinesOf([{ ...lines[0], costCentreId: "shop" }]))), () => ++key);
  assert.equal(back.costCentreId, "shop");
});

test("a kept bill whose centre is not text is not offered back", () => {
  const draft = (costCentreId: unknown) => ({
    vendorId: "v", billNo: "RENT/09", ourReference: "", form15caAckNo: "", form15caFiledOn: "", form15cbUdin: "", notes: "", billDate: "2026-09-30", bookedOn: "", dueDate: "",
    isReverseCharge: false, currency: "", exchangeRate: "", documentAttached: false, lines: [{ ...draftLineOf(BILL_LINE), costCentreId }],
  });
  assert.equal(validateBillDraft(draft("works"))?.lines[0].costCentreId, "works");
  assert.equal(validateBillDraft(draft(7)), null);
});
