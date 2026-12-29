// POST-B-210: a supplier's bill entered from a purchase order: the server's answer in the editor's shape, and the link kept only where it should be.
//   node --experimental-strip-types --test lib/purchases/orderBillSeed.test.ts
import assert from "node:assert/strict";
import test from "node:test";
import { draftLineOf, editorLineOf } from "./billDraft.ts";
import { buildLinePayload, type PurchaseBillLine } from "./billEditor.ts";
import { billSeedForStorage } from "./duplicateSeed.ts";
import { billDetailFromOrderSeed } from "./orderBillSeed.ts";

const LINE = {
  description: "Steel rod", hsn_sac: "7214", quantity: "2.5", unit: "KGS", rate_paise: 5000, gst_rate_bps: 1800, is_service: false, service_catalogue_id: "S1", expense_account_id: null,
  itc_eligible: false, blocked_credit_reason: "17_5_b_club_membership", cess_rate_bps: null, cess_specific_paise_per_unit: null, purchase_order_line_id: "L1",
};
const HOME = "INR";
const ANSWER = { order: { id: "O1", document_no: "PO/1", currency: HOME }, seed: { vendor_id: "V1", lines: [LINE] }, notes: [] };
const TYPED: PurchaseBillLine = { description: "Steel rod", hsn_sac: "7214", qty: "2.5", rate: "50", gst_rate: 18, unit: "KGS", expense_account_id: "", service_catalogue_id: "S1", purchaseOrderLineId: "L1" };

test("the answer is a new draft of the order's supplier, each line naming the order line it bills, with what the order decided about its credit", () => {
  const detail = billDetailFromOrderSeed(ANSWER);
  assert.ok(detail);
  assert.deepEqual([detail.vendor_id, detail.status, detail.bill_no, detail.bill_date], ["V1", "draft", "", ""]);
  assert.deepEqual([detail.lines[0].quantity, detail.lines[0].gst_rate_bps, detail.lines[0].purchase_order_line_id, detail.lines[0].itc_eligible], [2.5, 1800, "L1", false]);
  assert.equal("txn_currency" in detail, false);
  assert.equal(billDetailFromOrderSeed({ ...ANSWER, order: { ...ANSWER.order, currency: "USD" } })?.txn_currency, "USD");
});

test("a quantity the one parser cannot read is refused, never guessed", () => {
  assert.equal(billDetailFromOrderSeed({ ...ANSWER, seed: { ...ANSWER.seed, lines: [{ ...LINE, quantity: "two" }] } }), null);
});

test("a bill entered from an order keeps its links, and a copy of a bill drops them", () => {
  const detail = billDetailFromOrderSeed(ANSWER);
  assert.ok(detail);
  assert.equal(billSeedForStorage(detail, true).lines[0].purchase_order_line_id, "L1");
  assert.equal(billSeedForStorage(detail, false).lines[0].purchase_order_line_id, null);
});

test("the line is sent with the order line it bills, and one that bills none sends nothing about it", () => {
  assert.equal(buildLinePayload([TYPED])[0].purchase_order_line_id, "L1");
  assert.equal("purchase_order_line_id" in buildLinePayload([{ ...TYPED, purchaseOrderLineId: undefined }])[0], false);
});

test("a draft kept in the browser keeps the link", () => {
  assert.equal(editorLineOf(draftLineOf(TYPED)).purchaseOrderLineId, "L1");
});
