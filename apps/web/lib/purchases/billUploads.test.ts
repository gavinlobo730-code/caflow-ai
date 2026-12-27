import { test } from "node:test";
import assert from "node:assert/strict";
import { uploadedBillWords, waitingWords } from "./billUploads.ts";

test("a draft that has been received since says so, and one still waiting says it is a draft", () => {
  assert.equal(uploadedBillWords({ status: "drafted", bill_status: "draft" }), "Draft bill made");
  assert.equal(uploadedBillWords({ status: "drafted", bill_status: "received" }), "Bill received");
  assert.equal(uploadedBillWords({ status: "drafted", bill_status: "cancelled" }), "Bill cancelled");
  assert.equal(uploadedBillWords({ status: "drafted" }), "Draft bill made");
  assert.equal(uploadedBillWords({ status: "looks_entered" }), "Looks already entered");
});

test("what waits for a person is counted in words, and nothing waiting says nothing", () => {
  assert.deepEqual(waitingWords({ drafts: 3, looks_entered: 1, needs_vendor: 2, failed: 0 }),
    ["3 drafts to check and receive", "1 that looks already entered", "2 that need a supplier"]);
  assert.deepEqual(waitingWords({ drafts: 0, looks_entered: 0, needs_vendor: 0, failed: 0 }), []);
  assert.deepEqual(waitingWords(null), []);
});
