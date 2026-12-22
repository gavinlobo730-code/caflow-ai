// Why a purchase line at 0% bears no GST (POST-A-059): who is asked, and what a received bill sends.
//
// Run with:
//   node --experimental-strip-types --test lib/purchases/untaxedKinds.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";

import { asksWhyUntaxed, changedUntaxedKinds } from "./untaxedKinds.ts";
import { buildLinePayload, type PurchaseBillLine } from "./billEditor.ts";

test("only a line that charges no GST and has something on it is asked", () => {
  assert.equal(asksWhyUntaxed({ gst_rate: 0, description: "Rice" }), true);
  assert.equal(asksWhyUntaxed({ gst_rate: 18, description: "Paper" }), false);
  assert.equal(asksWhyUntaxed({ gst_rate: 0, description: "  " }), false);
});

test("a rate the reader could not read is not a 0% line", () => {
  assert.equal(asksWhyUntaxed({ gst_rate: 0, description: "Rice", unread: ["gst_rate"] }), false);
});

test("a received bill sends only the lines whose answer changed, and null where one was taken away", () => {
  const onFile = [{ id: "a", untaxed_kind: null }, { id: "b", untaxed_kind: "exempt" }, { id: "c", untaxed_kind: "non_gst" }];
  assert.deepEqual(changedUntaxedKinds([{ lineId: "a", untaxed_kind: "exempt" }, { lineId: "b", untaxed_kind: "" },
    { lineId: "c", untaxed_kind: "non_gst" }], onFile), { a: "exempt", b: null });
});

test("nothing changed sends nothing, and a line the server does not hold is never named", () => {
  assert.equal(changedUntaxedKinds([{ lineId: "a", untaxed_kind: "" }], [{ id: "a" }]), undefined);
  assert.equal(changedUntaxedKinds([{ untaxed_kind: "exempt" }, { lineId: "new", untaxed_kind: "exempt" }], [{ id: "a" }]), undefined);
});

test("a rate typed after the reason was chosen leaves the reason behind", () => {
  const line = { description: "Rice", qty: "1", rate: "100", unit: "KGS", hsn_sac: "1006", gst_rate: 0, untaxed_kind: "exempt",
    service_catalogue_id: "s", expense_account_id: "" } as unknown as PurchaseBillLine;
  assert.equal(buildLinePayload([line])[0].untaxed_kind, "exempt");
  assert.equal(buildLinePayload([{ ...line, gst_rate: 5 }])[0].untaxed_kind, undefined);
  assert.equal(buildLinePayload([{ ...line, untaxed_kind: "" }])[0].untaxed_kind, undefined);
});
