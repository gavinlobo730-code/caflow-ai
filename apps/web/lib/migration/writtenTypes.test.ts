// Run with: node --experimental-strip-types --test lib/migration/writtenTypes.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { WRITTEN_ITEM_TYPES, WRITTEN_IMPORT_TYPES, writtenInWords, kindInWords, migrationSubtitle } from "./writtenTypes.ts";

test("the written types are the parties, what they owed, the other ledgers with theirs, the stock, the vouchers and the year's documents", () => {
  assert.deepEqual([...WRITTEN_ITEM_TYPES], ["customer", "vendor", "party_balance", "unpaid_bill", "ledger", "opening_balance", "stock_item", "journal", "sales_invoice",
    "purchase_bill"]);
  assert.deepEqual([...WRITTEN_IMPORT_TYPES], WRITTEN_ITEM_TYPES.map(t => `${t}s`));
});

test("a kind whose own name would mislead has words of its own, in either spelling", () => {
  for (const t of WRITTEN_ITEM_TYPES) assert.equal(kindInWords(t), t === "customer" || t === "vendor" ? t : kindInWords(`${t}s`));
  assert.equal(kindInWords("opening_balance"), "other ledgers' opening balances");
  assert.equal(kindInWords("journals"), "vouchers");
  assert.equal(kindInWords("some_new_kind"), "some new kind");
});

test("the words name exactly the kinds a new job starts with", () => {
  assert.equal(writtenInWords(), "customers, vendors, customer and vendor opening balances, unpaid bills, other ledgers, other ledgers' opening balances, "
    + "stock items with their opening stock and vouchers");
});

test("the subtitle says what comes in, and that a voucher goes on no return", () => {
  const s = migrationSubtitle();
  assert.match(s, /stock items with their opening stock and vouchers from Tally/);
  assert.match(s, /goes on no return prepared here, unless you bring in the year's sales and purchases as invoices and bills/);
  assert.doesNotMatch(s, /Masters, Ledgers, Journals, Balances|not written/);
});
