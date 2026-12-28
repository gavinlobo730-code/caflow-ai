import assert from "node:assert/strict";
import { test } from "node:test";

import { draftsInWords, isOne } from "./drafts.ts";
import { CHOSEN_BY_HAND, STARTS_WITH, WRITTEN_IMPORT_TYPES } from "./writtenTypes.ts";

test("the drafts are counted in words, and none is no words", () => {
  assert.equal(draftsInWords({ invoices: 5, bills: 1 }), "5 invoices and 1 bill");
  assert.equal(draftsInWords({ invoices: 1, bills: 0 }), "1 invoice");
  assert.equal(draftsInWords({ invoices: 0, bills: 0 }), "");
  assert.equal(draftsInWords(null), "");
  assert.equal(draftsInWords({ invoices: 5, bills: 1, money: 3 }), "5 invoices, 1 bill and 3 receipts and payments");
  assert.equal(draftsInWords({ invoices: 0, bills: 0, money: 1 }), "1 receipt or payment");
  assert.ok(isOne({ invoices: 0, bills: 0, money: 1 }) && !isOne({ invoices: 1, bills: 1 }) && !isOne(null));
});

test("a new job never starts by turning a year's sales into invoices", () => {
  assert.deepEqual([...CHOSEN_BY_HAND], ["sales_invoices", "purchase_bills"]);
  assert.ok(STARTS_WITH.length === WRITTEN_IMPORT_TYPES.length - 2 && !STARTS_WITH.some((t) => CHOSEN_BY_HAND.includes(t)));
});
